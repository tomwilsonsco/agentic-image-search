"""One search: its measurements, and the agent's judgements of them.

Every number and every cell in an answer comes from here. The agent only says
which cells look clear or bad, and which dates to use.
"""

import io
import math
import threading
from pathlib import Path

import numpy as np
from PIL import Image
from scipy.ndimage import binary_dilation

from image_search.grid import describe_cells, parse_block
from image_search.picker import (
    assemble,
    days_from_midpoint,
    drop_redundant,
    pick_dates,
)
from image_search.preview import STYLES, render
from image_search.reader import ImageReader

MAX_COMPARE = 3
# Cells can only be cleared after a view of a block no bigger than this, as small
# clouds and shadows don't show in a picture of a whole area.
CLOSE_VIEW_CELLS = 20
# Rise in dark blue above the clearest date (reflectance x 1000). On the eval cases, 20
# flags 0-8% of cells on clear dates and most of the known haze, but not all of it. So
# this is evidence, not proof.
HAZE_RISE = 20
# Cells the mask fails within `cloud_ring_m` of cloud the agent marks bad stay failed
# when the agent clears them, unless it names them in blocks of at most NAMED_CELLS x
# NAMED_CELLS. Replaying the eval runs of 22 and 24 December 2026 with this (and with
# check_haze flags held back too) halved the bad cells used, but in a Luna eval on 26
# December 2026 the agent worked round it, so it is off by default.
NAMED_CELLS = 2
# A cell with more than this percentage of snow counts as snowy.
SNOW_PCT = 10
# A date nearer the midpoint must be judged before an answer leaves it out, if the mask
# passes it on at least this share of the cells the answer covers.
NEARER_SHARE = 0.5
_MAX_BLOCKS = 40


class SearchSession:
    def __init__(self, survey, grid, settings, start, end, picture_dir=None):
        """Pictures shown to the agent are saved in `picture_dir`, if given."""
        self.grid, self.settings = grid, settings
        self.start, self.end = start, end
        self.stats, self.failed = survey.stats, survey.failed
        self.references = survey.references
        self.failed_references = survey.failed_references
        # Tools can run at the same time, in threads. Changes to the masks below,
        # and anything that reads several of them, hold this.
        self.lock = threading.RLock()
        self.picture_dir = Path(picture_dir) if picture_dir else None
        self.pictures = 0
        self.reader = ImageReader({*STYLES["colour"].bands, *STYLES["snow"].bands})
        self.wanted = grid.in_aoi()
        self.by_date = {}
        for s in self.stats:
            self.by_date.setdefault(s.image.date, []).append(s)
        shape = grid.shape
        self.clear = {d: np.zeros(shape, dtype=bool) for d in self.by_date}
        self.bad = {d: np.zeros(shape, dtype=bool) for d in self.by_date}
        self.viewed = {d: np.zeros(shape, dtype=bool) for d in self.by_date}
        self.viewed_close = {d: np.zeros(shape, dtype=bool) for d in self.by_date}
        # Cells cleared by name, in small blocks.
        self.named = {d: np.zeros(shape, dtype=bool) for d in self.by_date}
        # Whether clearing by name gets a cell past the ring round cloud.
        self.naming_counts = True
        self.judgements = []

    def _check(self, day):
        if day not in self.by_date:
            raise ValueError(f"There is no image on {day}. Use dates from list_dates.")

    def passes_on(self, s):
        """Cells that pass the checks, as changed by the agent's judgements."""
        day = s.image.date
        complete = np.zeros(self.grid.shape, dtype=bool)
        complete[s.window.slices] = s.valid == 100
        checked = s.passes_on(self.grid, self.settings)
        return (checked | self.cleared(day)) & ~self.bad[day] & complete

    def held_back(self, day):
        """Cells where clearing them in a large block isn't enough."""
        if not (size := self.ring_cells):
            return np.zeros(self.grid.shape, dtype=bool)
        near_cloud = binary_dilation(self.bad[day], np.ones((2 * size + 1,) * 2, bool))
        return near_cloud & ~self.named[day]

    @property
    def ring_cells(self):
        return math.ceil(self.settings.cloud_ring_m / self.grid.cell_size)

    def cleared(self, day):
        """The agent's clear judgements that count."""
        return self.clear[day] & ~self.held_back(day)

    def date_passes(self, day):
        tiles = [self.passes_on(s) for s in self.by_date[day]]
        return np.any(tiles, axis=0) & self.wanted

    def _percent(self, mask):
        return 100 * (mask & self.wanted).sum() / self.wanted.sum()

    def list_dates(self):
        with self.lock:
            return self._list_dates()

    def _list_dates(self):
        rows, cols = self.grid.shape
        lines = [
            f"{self.wanted.sum()} cells of {self.grid.cell_size} m in {rows} rows and "
            f"{cols} columns. Dates {self.start} to {self.end}.",
            "date | days from midpoint | % of area imaged | % passing checks | "
            "% cloud by mask | % shadow by mask | % snow",
        ]
        for day in sorted(self.by_date):
            tiles = self.by_date[day]
            imaged = np.zeros(self.grid.shape, dtype=bool)
            totals = np.zeros(3)
            weight = 0
            for s in tiles:
                full = s.valid == 100
                imaged[s.window.slices] |= full
                weight += full.sum()
                totals += [v[full].sum() for v in (s.cloud, s.shadow, s.snow)]
            cloud, shadow, snow = totals / max(weight, 1)
            lines.append(
                f"{day} | {days_from_midpoint(day, self.start, self.end):g} | "
                f"{self._percent(imaged):.0f} | "
                f"{self._percent(self.date_passes(day)):.1f} | "
                f"{cloud:.0f} | {shadow:.0f} | {snow:.0f}"
            )
        if self.failed:
            lines.append(
                f"{len(self.failed)} images in the dates could not be read, so gaps "
                "may not be real: say so in the report."
            )
        if self.failed_references:
            lines.append(
                f"{len(self.failed_references)} images from outside the dates could "
                "not be read, so check_haze has less to compare with."
            )
        return "\n".join(lines)

    def view(self, days, cells="all", style="colour", outlines=True, max_px=900):
        """A caption, and a JPEG of one or more dates side by side for the same cells."""
        if not 1 <= len(days) <= MAX_COMPARE:
            raise ValueError(f"Give 1 to {MAX_COMPARE} dates")
        if style not in ("colour", "snow"):
            raise ValueError("style must be colour or snow")
        window = parse_block(cells, self.grid)
        panels = []
        for day in days:
            self._check(day)
            panels.append(
                render(
                    [s.image.cog for s in self.by_date[day]],
                    self.grid,
                    window,
                    style=style,
                    failed=~self.date_passes(day) if outlines else None,
                    # Side by side, so that each keeps a readable size.
                    max_px=max_px if len(days) == 1 else 700,
                    reader=self.reader,
                )
            )
        with self.lock:
            for day in days:
                self.viewed[day][window.slices] = True
                if max(window.shape) <= CLOSE_VIEW_CELLS:
                    self.viewed_close[day][window.slices] = True
        out = Image.new("RGB", (sum(p.width for p in panels), panels[0].height))
        x = 0
        for panel in panels:
            out.paste(panel, (x, 0))
            x += panel.width
        buffer = io.BytesIO()
        out.save(buffer, format="JPEG", quality=88)
        data = buffer.getvalue()
        self.pictures += 1
        caption = (
            f"Picture {self.pictures}: {', '.join(map(str, days))} (left to right), "
            f"cells {cells}, {style}."
        )
        if self.picture_dir:
            self.picture_dir.mkdir(parents=True, exist_ok=True)
            names = "_".join([*map(str, days), cells.replace(":", "-"), style])
            path = self.picture_dir / f"{self.pictures:02d}_{names}.jpg"
            path.write_bytes(data)
        return caption, data

    def _dark_blue(self, s):
        """Dark blue on the whole grid, NaN where the cell isn't complete."""
        out = np.full(self.grid.shape, np.nan)
        out[s.window.slices] = np.where(s.valid == 100, s.dark_blue, np.nan)
        return out

    def haze_rise(self, day):
        """How far dark blue is above the clearest other date, NaN if unknown.

        Only cells that pass the mask on the other date are compared, as cloud
        shadow would make them too dark. Snow hides haze, so those are unknown.
        """
        self._check(day)
        lowest = np.full(self.grid.shape, np.inf)
        for s in [*self.stats, *self.references]:
            if s.image.date == day:
                continue
            passed = s.passes_on(self.grid, self.settings)
            blue = np.where(passed, self._dark_blue(s), np.nan)
            lowest = np.fmin(lowest, blue)
        here = np.full(self.grid.shape, np.nan)
        for s in self.by_date[day]:
            blue = self._dark_blue(s)
            blue[s.window.slices][s.snow > SNOW_PCT] = np.nan
            here = np.fmin(here, blue)
        return np.where(np.isfinite(lowest), here - lowest, np.nan)

    def cloudiness(self, day):
        """Cells wholly imaged, and the mean % of cloud and shadow there by the mask."""
        self._check(day)
        imaged = np.zeros(self.grid.shape, dtype=bool)
        cloud = np.zeros(self.grid.shape)
        for s in self.by_date[day]:
            full = s.valid == 100
            imaged[s.window.slices] |= full
            part = cloud[s.window.slices]
            part[full] = (s.cloud + s.shadow)[full]
        imaged &= self.wanted
        return imaged, float(cloud[imaged].mean()) if imaged.any() else 100.0

    def snow_pct(self, day):
        out = np.zeros(self.grid.shape)
        for s in self.by_date[day]:
            part = out[s.window.slices]
            np.maximum(part, np.where(s.valid == 100, s.snow, 0), out=part)
        return out

    def view_clearest(self, day, window, max_px=900):
        """The clearest other date for these cells and its picture, or None.

        It can be from outside the dates of the search, as it is only to compare with.
        Cells under snow don't count as clear, as snow hides the ground.
        """
        passes, blue = {}, {}
        for s in [*self.stats, *self.references]:
            other = s.image.date
            if other == day:
                continue
            ok = s.passes_on(self.grid, self.settings)
            ok[s.window.slices] &= s.snow <= SNOW_PCT
            ok = ok[window.slices]
            passes[other] = passes.get(other, False) | ok
            dark = np.where(ok, self._dark_blue(s)[window.slices], np.nan)
            blue[other] = np.fmin(blue.get(other, np.nan), dark)
        shares = {d: p.mean() for d, p in passes.items() if p.any()}
        if not shares:
            return None
        # Of those about as clear as the best, the one with the least haze.
        best = max(shares.values())
        near = [d for d, share in shares.items() if share >= best - 0.1]
        other = min(near, key=lambda d: (float(np.nanmedian(blue[d])), d))
        picture = render(
            [
                s.image.cog
                for s in [*self.stats, *self.references]
                if s.image.date == other
            ],
            self.grid,
            window,
            max_px=max_px,
            reader=self.reader,
        )
        buffer = io.BytesIO()
        picture.save(buffer, format="JPEG", quality=88)
        return other, buffer.getvalue()

    def check_haze(self, day):
        with self.lock:
            return self._check_haze(day)

    def _check_haze(self, day):
        rise = self.haze_rise(day)
        known = np.isfinite(rise) & self.wanted
        if not known.any():
            return f"{day}: there is nothing clear to compare with, so judge by eye."
        high = known & (rise > HAZE_RISE)
        passing = high & self.date_passes(day)
        lines = [
            f"{day}: dark blue is {np.median(rise[known]):.0f} above the clearest other "
            f"date in a typical cell. {self._percent(high):.0f}% of the area is more "
            f"than {HAZE_RISE} above, which suggests cloud or haze.",
            f"Of those, {passing.sum()} cells currently pass and need a close look: "
            + self._blocks(passing),
        ]
        if (unknown := self.wanted & ~known).any():
            lines.append(f"{unknown.sum()} cells couldn't be compared.")
        return "\n".join(lines)

    def _blocks(self, mask):
        blocks = describe_cells(mask)
        text = ", ".join(blocks[:_MAX_BLOCKS]) or "none"
        extra = len(blocks) - _MAX_BLOCKS
        return f"{text} and {extra} more blocks" if extra > 0 else text

    def judge(self, day, clear, bad, reason, reset=()):
        """Overrule the checks, for cells that were viewed.

        Bad wins over clear, in one call and from earlier calls, so clearing a
        large block can't bring back cloud. `reset` first removes judgements.
        """
        with self.lock:
            return self._judge(day, clear, bad, reason, reset)

    def _judge(self, day, clear, bad, reason, reset):
        self._check(day)
        if not (clear or bad or reset):
            raise ValueError("No cells given. List them in clear, bad or reset.")
        masks = []
        for blocks in (clear, bad, reset):
            mask = np.zeros(self.grid.shape, dtype=bool)
            for block in blocks:
                mask[parse_block(block, self.grid).slices] = True
            masks.append(mask)
        is_clear, is_bad, is_reset = masks
        if (unseen := is_bad & ~self.viewed[day]).any():
            raise ValueError(f"View these cells on {day} first: {self._blocks(unseen)}")
        if (unseen := is_clear & ~is_bad & ~self.viewed_close[day]).any():
            raise ValueError(
                f"Before clearing cells on {day}, view them in blocks of at most "
                f"{CLOSE_VIEW_CELLS} x {CLOSE_VIEW_CELLS} cells. Not viewed closely: "
                f"{self._blocks(unseen)}"
            )
        is_named = np.zeros(self.grid.shape, dtype=bool)
        for block in clear:
            window = parse_block(block, self.grid)
            if self.naming_counts and max(window.shape) <= NAMED_CELLS:
                is_named[window.slices] = True
        before = self.date_passes(day)
        self.bad[day] = (self.bad[day] & ~is_reset) | is_bad
        self.clear[day] = ((self.clear[day] & ~is_reset) | is_clear) & ~self.bad[day]
        self.named[day] = ((self.named[day] & ~is_reset) | is_named) & self.clear[day]
        after = self.date_passes(day)
        self.judgements.append((day, list(clear), list(bad), reason))
        text = (
            f"{day}: {(after & ~before).sum()} cells now pass that didn't, "
            f"{(before & ~after).sum()} no longer pass. "
            f"{self._percent(after):.1f}% of the area passes."
        )
        if (kept := is_clear & self.bad[day] & ~is_bad).any():
            text += (
                f" Still bad from an earlier call: {self._blocks(kept)}. "
                "Use reset if that was a mistake."
            )
        if (held := is_clear & self.clear[day] & self.held_back(day) & ~after).any():
            text += (
                f" {held.sum()} cells still fail, as they are within {self.ring_cells} "
                f"cells of cloud you marked bad: {self._blocks(held)}. Shadow and cloud "
                "edges are often there. Clear "
                f"any that really are clear by name, in blocks of at most "
                f"{NAMED_CELLS} x {NAMED_CELLS}."
            )
        return text

    def suggest(self):
        with self.lock:
            return self._suggest()

    def _suggest(self):
        return pick_dates(
            self.stats,
            self.grid,
            self.settings,
            self.start,
            self.end,
            self.passes_on,
        )

    def mosaic(self, days):
        with self.lock:
            return self._mosaic(days)

    def _mosaic(self, days):
        for day in days:
            self._check(day)
        passes = {day: self.date_passes(day) for day in set(days)}
        days = set(drop_redundant(list(passes), passes, self.start, self.end))
        least = self.settings.min_gain_pct / 100 * self.grid.in_aoi().sum()
        while True:
            pick = assemble(
                days, self.stats, self.grid, self.start, self.end, self.passes_on
            )
            # A further date must be worth having. Drop the least useful and repeat, as
            # its cells can go to another date.
            last = min(pick.dates[1:], key=lambda d: d.cells, default=None)
            if last is None or last.cells >= least:
                return pick
            days = {d.date for d in pick.dates} - {last.date}

    def left_out(self, days, pick):
        """Says which of `days` aren't in `pick`, or nothing."""
        unused = sorted(set(days) - {d.date for d in pick.dates})
        if not unused:
            return ""
        return (
            f"Not used: {', '.join(map(str, unused))}. Each would add nothing, or less "
            f"than {self.settings.min_gain_pct:g}% of the area."
        )

    def unreviewed(self, days, pick):
        """What the agent must look at before it can answer with `days`, or nothing.

        Each cell used must have been seen on its date. A date left out must have
        been seen if it could fill a useful part of the gaps.
        """
        with self.lock:
            problems = []
            for index, image in enumerate(pick.images):
                day = image.date
                unseen = (pick.choice == index) & ~self.viewed[day]
                if unseen.any():
                    problems.append(f"{day}: {self._blocks(unseen)}")
            least = max(1, self.settings.min_gain_pct / 100 * self.wanted.sum())
            for day in sorted(set(self.by_date) - set(days)):
                could_fill = self.date_passes(day) & pick.gaps
                if could_fill.sum() >= least and not self.viewed[day].any():
                    problems.append(f"{day}, which passes in {could_fill.sum()} gaps")
        if not problems:
            return ""
        return "Look at these before answering. " + "; ".join(problems)

    def nearer_dates(self, days, pick):
        """Dates nearer the midpoint that must be judged first, or a better answer.

        Says nothing if `days` is the best answer the rules allow, as far as the
        judgements so far go.
        """
        with self.lock:
            covered = (~pick.gaps & self.wanted).sum()
            if not days or not covered:
                return ""

            def distance(day):
                return days_from_midpoint(day, self.start, self.end)

            judged = {j[0] for j in self.judgements}
            furthest = max(map(distance, days))
            unjudged = [
                day
                for day in sorted(set(self.by_date) - set(days) - judged)
                if distance(day) < furthest
                and self.date_passes(day).sum() >= NEARER_SHARE * covered
            ]
            if unjudged:
                return (
                    f"{', '.join(map(str, unjudged))} would be nearer the midpoint, and "
                    "the mask passes much of it. Judge it first: clear what is clear, "
                    "and mark cloud, haze and shadow bad."
                )
            better = self._suggest()
            tie = self.settings.tie_pct / 100 * self.wanted.sum()
            gain = (~better.gaps & self.wanted).sum() - covered
            extra = len(pick.dates) - len(better.dates)
            nearer = sum(d.days_from_midpoint for d in better.dates) < sum(
                d.days_from_midpoint for d in pick.dates
            )
            if gain >= -tie and (extra > 0 or (extra == 0 and nearer and gain <= tie)):
                names = ", ".join(str(d.date) for d in better.dates)
                return (
                    f"By the rules, {names} is better: fewer dates or nearer the "
                    "midpoint, for as much cover. Use it, unless you first mark the "
                    "cloud in it bad."
                )
        return ""

    def not_viewed_closely(self, pick):
        """Cells used that were never seen in a close view, for the report."""
        with self.lock:
            used = np.zeros(self.grid.shape, dtype=bool)
            for index, image in enumerate(pick.images):
                used |= (pick.choice == index) & ~self.viewed_close[image.date]
        return int(used.sum())

    def describe(self, pick):
        lines = [
            f"{d.date}: {d.cells} cells, {d.days_from_midpoint:g} days from midpoint"
            for d in pick.dates
        ]
        lines.append(
            f"Gaps: {pick.gaps.sum()} cells, {self._percent(pick.gaps):.1f}%: "
            + self._blocks(pick.gaps)
        )
        return "\n".join(lines)
