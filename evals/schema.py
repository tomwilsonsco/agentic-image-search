"""What an eval case holds, and how an answer is scored."""

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, model_validator
from pydantic_evals import Dataset
from pydantic_evals.evaluators import Evaluator, EvaluatorContext
from shapely.geometry import box

from image_search.config import SearchSettings
from image_search.grid import Grid, expand_cells

CASES = Path(__file__).with_name("cases.yaml")

# Gaps up to this count as complete, and coverage up to it as impossible.
NEARLY_PCT = 2.0


class SearchInputs(BaseModel):
    """A search: EPSG:27700 bounds and inclusive dates."""

    bounds: tuple[float, float, float, float]
    start: date
    end: date
    cell_size_m: int = 500

    @property
    def aoi(self):
        return box(*self.bounds)

    @property
    def grid(self):
        return Grid(self.aoi, self.cell_size_m)

    @property
    def settings(self):
        return SearchSettings(cell_size_m=self.cell_size_m)


class SearchOutput(BaseModel):
    """An answer: the cells taken from each date. Cells not listed are gaps."""

    cells: dict[date, list[str]]
    total_cells: int
    failed_images: int = 0
    report: str = ""

    @property
    def gap_pct(self):
        return 100 - 100 * sum(map(len, self.cells.values())) / self.total_cells

    @property
    def verdict(self):
        if self.gap_pct <= NEARLY_PCT:
            return "complete"
        if self.failed_images:
            # The gaps may be where an image couldn't be read.
            return "unknown"
        return "impossible" if self.gap_pct >= 100 - NEARLY_PCT else "partial"


class Truth(BaseModel):
    """The right answer, judged by eye rather than by the cloud mask."""

    kind: Literal["easy", "tiles", "mosaic", "partial", "impossible", "haze", "snow"]
    why: str
    # Set to true once the user has checked the pictures.
    agreed: bool = False
    verdict: Literal["complete", "partial", "impossible"]
    # Each entry is a set of dates that would be right.
    dates: list[list[date]] = []
    # Lowest and highest percentage of cells that should be gaps.
    gap_pct: tuple[float, float] = (0, NEARLY_PCT)
    # Cells with cloud, haze or shadow: "all", or blocks such as "A1:C4".
    bad_cells: dict[date, list[str]] = {}
    # Dates to show in the review pictures.
    review: list[date]

    @model_validator(mode="after")
    def _dates_fit_verdict(self):
        if (self.verdict == "impossible") != (not self.dates):
            raise ValueError("Give dates unless the verdict is impossible")
        return self


def score_output(out, inputs, truth):
    """The scores described in `MatchesTruth`."""
    used = {day for day, cells in out.cells.items() if cells}
    right = [set(option) for option in truth.dates] or [set()]
    low, high = truth.gap_pct
    gap = out.gap_pct
    bad = sum(
        len(set(out.cells.get(day, [])) & expand_cells(blocks, inputs.grid))
        for day, blocks in truth.bad_cells.items()
    )
    scores = {
        "right_verdict": out.verdict == truth.verdict,
        "right_dates": used in right,
        "extra_dates": len(used) - min(map(len, right)),
        "clear_lost": round(max(gap - high, 0), 2),
        "gaps_missed": round(max(low - gap, 0), 2),
        "bad_cells_used": round(100 * bad / out.total_cells, 2),
        # Dates with no known bad cells and in no right answer: nobody has checked
        # them, so bad_cells_used can't see what they bring.
        "unchecked_dates": len(used - set().union(*right) - set(truth.bad_cells)),
    }
    scores["all_right"] = (
        scores["right_verdict"]
        and scores["right_dates"]
        and not scores["clear_lost"]
        and not scores["gaps_missed"]
        and bad == 0
    )
    return scores


@dataclass
class MatchesTruth(Evaluator[SearchInputs, SearchOutput, Truth]):
    """Score an answer against what is visible in the images.

    `extra_dates` compares with the shortest right answer. `clear_lost`,
    `gaps_missed` and `bad_cells_used` are percentages of the search area, and 0 is
    best: gaps beyond the right range, cover beyond what is possible, and cells known
    to have cloud, haze or shadow. `all_right` needs the right verdict and dates,
    gaps in range and no known bad cell. `unchecked_dates` counts dates used that
    the case says nothing about.
    """

    def evaluate(self, ctx: EvaluatorContext[SearchInputs, SearchOutput, Truth]):
        return score_output(ctx.output, ctx.inputs, ctx.metadata)


SearchDataset = Dataset[SearchInputs, SearchOutput, Truth]


def load_cases(names=()):
    """The dataset, or only the cases in `names`."""
    dataset = SearchDataset.from_file(CASES, custom_evaluator_types=[MatchesTruth])
    if unknown := set(names) - {c.name for c in dataset.cases}:
        raise ValueError(f"No such case: {', '.join(sorted(unknown))}")
    if names:
        dataset.cases = [c for c in dataset.cases if c.name in names]
    return dataset
