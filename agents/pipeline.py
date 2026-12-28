"""A fixed search: Python chooses what to check, and a vision model checks it.

1. Pick a mosaic as if every cell nobody has checked yet were clear, on dates that
   could be. The picker's rules (fewest dates, nearest the midpoint) apply.
2. Ask the model about every block that mosaic takes cells from.
3. Apply its answers and pick again, until the mosaic relies on nothing unchecked.

The model has no tools and never chooses what to look at.
"""

import asyncio
import math
from dataclasses import dataclass, field
from datetime import date

import numpy as np
from pydantic import BaseModel, Field
from pydantic_ai import Agent, BinaryContent, ModelRetry
from pydantic_ai.exceptions import UnexpectedModelBehavior
from pydantic_ai.usage import UsageLimits

from agents.session import CLOSE_VIEW_CELLS, HAZE_RISE, SNOW_PCT
from agents.spending import read_log, total
from agents.tracing import search_span
from image_search.grid import CellWindow, block_name, describe_cells, parse_block
from image_search.picker import pick_dates

INSTRUCTIONS = """\
You check one block of a Sentinel-2 image of Scotland for cloud, haze and cloud shadow.
The block is divided into cells, named by the letters above and the numbers on the left,
such as C7. The cells you pass go into a mosaic. A gap is better than a bad cell.

You get the image to check, then usually the same ground on another date. Compare them:
ground looks the same on each, though crops, snow and light change. Cloud, haze and
shadow don't. The other date may have cloud of its own: judge only the image to check.

An automatic mask has checked the image already. Cells it failed have a red outline in
the first picture. It is wrong in both directions:
- It fails clear ground: pale fields, crop covers, buildings, sand, rock, coast, snow.
- It passes thin haze, small clouds and cloud shadow.

Answer with two lists of cells or blocks of cells, such as "C7" or "A1:D6":
- clear: cells with a red outline that are really clear. For a large clear area, give
  one large block. Bad cells inside it can be listed in bad, which wins.
- bad: every cell with cloud, haze or cloud shadow, with or without a red outline.
  Haze is milky, washed-out or streaked ground. Shadow is dark ground beside cloud,
  usually to the north of it. If in doubt, a cell is bad.
Cells in neither list keep the mask's result. If the whole block is clear, give all of it
as clear and nothing as bad.
"""

# Blocks asked about at once.
AT_ONCE = 4
# A bound on what one search can cost. A block is asked about once for each date.
MAX_REVIEWS = 60
# Used as `cloud_ring_m`, with no exception for cells cleared by name, as the model often
# lists single cells. It isn't told of the rule.
RING_M = 500
# Cells the mask failed are only hopeful on dates with no more cloud and shadow than
# this, by the mask. The eval cases' right dates have up to 36%.
MAX_DATE_CLOUD_PCT = 50
# One answer, and a retry for each time it can't be used.
LIMITS = UsageLimits(request_limit=3)


class BlockReview(BaseModel):
    clear: list[str] = Field(description="Cells the mask failed that are really clear")
    bad: list[str] = Field(description="Cells with cloud, haze or cloud shadow")
    reason: str = Field(description="One short sentence on what is visible")


@dataclass
class Progress:
    """What has been asked. `asked` is per date, on the whole grid."""

    asked: dict[date, np.ndarray]
    reviews: list[tuple[date, str, BlockReview]] = field(default_factory=list)
    # Blocks that got no usable answer. They keep the mask's result.
    unanswered: list[tuple[date, str]] = field(default_factory=list)
    out_of_reviews: bool = False


def split_blocks(grid, size=CLOSE_VIEW_CELLS):
    """Blocks of similar size that cover the grid, none more than `size` across."""

    def edges(length):
        return np.linspace(0, length, math.ceil(length / size) + 1).round().astype(int)

    rows, cols = map(edges, grid.shape)
    return [
        CellWindow(int(r0), int(r1), int(c0), int(c1))
        for r0, r1 in zip(rows, rows[1:], strict=False)
        for c0, c1 in zip(cols, cols[1:], strict=False)
    ]


class Pipeline:
    def __init__(self, session, model):
        self.session = session
        session.settings = session.settings.model_copy(update={"cloud_ring_m": RING_M})
        session.naming_counts = False
        self.reviewer = build_reviewer(model)
        shape = session.grid.shape
        self.progress = Progress({d: np.zeros(shape, bool) for d in session.by_date})
        self.blocks = split_blocks(session.grid)
        self.at_once = asyncio.Semaphore(AT_ONCE)
        self.hazy, self.failed, self.maybe = {}, {}, {}
        for day in session.by_date:
            imaged, cloud_pct = session.cloudiness(day)
            self.hazy[day] = np.nan_to_num(session.haze_rise(day)) > HAZE_RISE
            self.failed[day] = imaged & ~session.date_passes(day)
            # Cells the mask may have failed wrongly.
            hopeful = cloud_pct <= MAX_DATE_CLOUD_PCT
            self.maybe[day] = self.failed[day] & ~self.hazy[day] & hopeful

    async def run(self):
        """The dates to use, once everything they rely on has been checked."""
        while True:
            pick = self._hopeful_pick()
            todo = self._to_review(pick)
            if not todo:
                return [d.date for d in pick.dates]
            left = MAX_REVIEWS - len(self.progress.reviews)
            left -= len(self.progress.unanswered)
            if len(todo) > left:
                # Use only what has been checked, or what the mask passes.
                self.progress.out_of_reviews = True
                return [d.date for d in self.session.suggest().dates]
            try:
                async with asyncio.TaskGroup() as group:
                    for day, block in todo:
                        group.create_task(self._review(day, block))
            except ExceptionGroup as e:
                raise e.exceptions[0] from e

    def _hopeful_pick(self):
        """The best mosaic, if every cell that may be clear and isn't checked is."""
        s = self.session

        def passes_on(stats):
            day = stats.image.date
            complete = np.zeros(s.grid.shape, bool)
            complete[stats.window.slices] = stats.valid == 100
            maybe = self.maybe[day] & ~self.progress.asked[day] & complete
            return s.passes_on(stats) | maybe

        return pick_dates(s.stats, s.grid, s.settings, s.start, s.end, passes_on)

    def _to_review(self, pick):
        todo = []
        for day in sorted({image.date for image in pick.images}):
            of_day = [i for i, image in enumerate(pick.images) if image.date == day]
            check = np.isin(pick.choice, of_day) & ~self.progress.asked[day]
            todo += [(day, b) for b in self.blocks if check[b.slices].any()]
        return todo

    async def _review(self, day, window):
        session = self.session
        cells = block_name(window)
        async with self.at_once:
            prompt = await asyncio.to_thread(self._prompt, day, window, cells)
            try:
                result = await self.reviewer.run(
                    prompt, deps=(session.grid, window), usage_limits=LIMITS
                )
            except UnexpectedModelBehavior:
                self.progress.unanswered.append((day, cells))
            else:
                answer = result.output
                if answer.clear or answer.bad:
                    session.judge(day, answer.clear, answer.bad, answer.reason)
                self.progress.reviews.append((day, cells, answer))
        self.progress.asked[day][window.slices] = True

    def _prompt(self, day, window, cells):
        """The question for one block, with its pictures."""
        session = self.session

        def part_of(mask):
            inside = np.zeros_like(mask)
            inside[window.slices] = mask[window.slices]
            return ", ".join(describe_cells(inside)) or "none"

        _, data = session.view([day], cells)
        prompt = [
            # The cells check_haze flags aren't listed: Luna called most of them bad
            # without looking, snow included.
            f"Check cells {cells} on {day}. The mask failed: "
            f"{part_of(self.failed[day])}.",
            f"The image to check, {day}:",
            BinaryContent(data, media_type="image/jpeg"),
        ]
        if (session.snow_pct(day)[window.slices] > SNOW_PCT).any():
            _, data = session.view([day], cells, "snow", outlines=False)
            prompt += [
                f"{day} again in infrared. Snow is cyan, most cloud is white or pink:",
                BinaryContent(data, media_type="image/jpeg"),
            ]
        if other := session.view_clearest(day, window):
            other_day, data = other
            prompt += [
                f"For comparison only, the same cells on {other_day}:",
                BinaryContent(data, media_type="image/jpeg"),
            ]
        return prompt


def build_reviewer(model):
    reviewer = Agent(
        model,
        name="reviewer",
        deps_type=tuple,
        output_type=BlockReview,
        instructions=INSTRUCTIONS,
        retries=2,
    )

    @reviewer.output_validator
    def cells_are_in_the_block(ctx, answer: BlockReview) -> BlockReview:
        grid, window = ctx.deps
        for name in [*answer.clear, *answer.bad]:
            try:
                given = parse_block(name, grid)
            except ValueError as e:
                raise ModelRetry(str(e)) from e
            if given.overlap(window) != given:
                raise ModelRetry(f"{name} is not inside the block you were shown.")
        return answer

    return reviewer


async def search(session, model, name="search", details=None):
    """Returns the `Pick` and a report, like `agents.searcher.search`."""
    log_from = len(read_log())
    question = f"Find clear coverage from {session.start} to {session.end}."
    with search_span(name, question, details or {}) as set_output:
        pipeline = Pipeline(session, model)
        pick = session.mosaic(await pipeline.run())
        report = write_report(session, pipeline, pick)
        calls = [c for c in read_log()[log_from:] if c["label"] == name]
        set_output(
            f"{session.describe(pick)}\n\n{report}\n\n"
            f"Cost ${total(calls):.4f} in {len(calls)} LLM calls"
        )
    return pick, report


def write_report(session, pipeline, pick):
    """Plain sentences, written by code so that they can't claim too much."""
    progress = pipeline.progress
    covered = 100 - 100 * pick.gaps.sum() / session.wanted.sum()
    days = ", ".join(str(d.date) for d in pick.dates)
    lines = [f"{covered:.1f}% of the area is covered, from {days or 'no dates'}."]
    lines.append(f"{len(progress.reviews)} blocks were checked by eye.")
    unchecked = sum(
        int(((pick.choice == i) & ~progress.asked[image.date]).sum())
        for i, image in enumerate(pick.images)
    )
    if unchecked:
        lines.append(f"{unchecked} of the cells used were checked only by the mask.")
    if progress.unanswered:
        lines.append(
            f"{len(progress.unanswered)} blocks got no usable answer, so they keep "
            "the mask's result."
        )
    if progress.out_of_reviews:
        lines.append(f"The limit of {MAX_REVIEWS} checks was reached.")
    if session.failed:
        lines.append(
            f"{len(session.failed)} images could not be read, so the gaps may not "
            "be real."
        )
    return " ".join(lines)
