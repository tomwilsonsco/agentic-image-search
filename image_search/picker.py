"""Choose dates without an LLM: the baseline an agent has to beat."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date

import numpy as np

from image_search.archive import S2Image
from image_search.mosaic import GAP


@dataclass
class DatePick:
    date: date
    cells: int
    days_from_midpoint: float


@dataclass
class Pick:
    """`choice` indexes `images` for each cell, as `write_mosaic` takes it.

    `gaps` is True for cells in the search area that no chosen date covers.
    """

    dates: list[DatePick]
    images: list[S2Image]
    choice: np.ndarray
    gaps: np.ndarray


def days_from_midpoint(day, start, end):
    return abs((day - start).days - (end - start).days / 2)


def pick_dates(stats, grid, settings, start, end, passes_on=None):
    """Greedily add the date that fills the most uncovered cells.

    Dates that fill nearly as many as the best count as tied, and the one
    closest to the midpoint wins. Dates made redundant by later ones are dropped.
    `passes_on(image_stats)` gives the cells that pass, on the whole grid. By
    default those are the ones that pass the mask and brightness checks.
    """
    if passes_on is None:

        def passes_on(s):
            return s.passes_on(grid, settings)

    wanted = grid.in_aoi()
    passes = {}
    for s in stats:
        day = s.image.date
        passes[day] = passes.get(day, False) | (passes_on(s) & wanted)

    def distance(day):
        return days_from_midpoint(day, start, end)

    chosen = []
    left = wanted.copy()
    least = max(1, settings.min_gain_pct / 100 * wanted.sum())
    while left.any():
        gains = {d: int((p & left).sum()) for d, p in passes.items() if d not in chosen}
        best = max(gains.values(), default=0)
        # Any clear cell is worth the first date; a further date must add `least`.
        need = least if chosen else 1
        if best < need:
            break
        # A share of what is left, not of the whole area: otherwise every date
        # would tie once only a few cells remained.
        limit = max(need, best - settings.tie_pct / 100 * left.sum())
        tied = [d for d, gain in gains.items() if gain >= limit]
        day = min(tied, key=lambda d: (distance(d), -gains[d], d))
        chosen.append(day)
        left &= ~passes[day]

    chosen = drop_redundant(chosen, passes, start, end)
    return assemble(chosen, stats, grid, start, end, passes_on)


def drop_redundant(days, passes, start, end):
    """Fewest dates wins, so drop any that the others cover, furthest first.

    `passes` gives the cells that pass on each date, within the search area.
    """
    kept = list(days)
    for day in sorted(kept, key=lambda d: (-days_from_midpoint(d, start, end), d)):
        others = [passes[d] for d in kept if d != day]
        if others and not (passes[day] & ~np.any(others, axis=0)).any():
            kept.remove(day)
    return kept


def assemble(days, stats, grid, start, end, passes_on):
    """Take each cell from one of `days`, using as few images as is simple."""
    wanted = grid.in_aoi()
    by_date = defaultdict(list)
    for s in stats:
        if s.image.date in days:
            by_date[s.image.date].append((s.image, passes_on(s) & wanted))

    def size(day):
        return np.any([ok for _, ok in by_date[day]], axis=0).sum()

    def distance(day):
        return days_from_midpoint(day, start, end)

    images = []
    choice = np.full(grid.shape, GAP, dtype="int32")
    dates = []
    # Fullest date first, so that the others only fill what it leaves.
    for day in sorted(by_date, key=lambda d: (-size(d), distance(d), d)):
        before = (choice != GAP).sum()
        for image, ok in sorted(by_date[day], key=lambda x: (-x[1].sum(), x[0].id)):
            use = ok & (choice == GAP)
            if use.any():
                choice[use] = len(images)
                images.append(image)
        cells = int((choice != GAP).sum() - before)
        if cells:
            dates.append(DatePick(day, cells, distance(day)))
    return Pick(dates, images, choice, wanted & (choice == GAP))
