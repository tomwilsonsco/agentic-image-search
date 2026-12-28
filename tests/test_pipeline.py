import asyncio
from datetime import date

import pytest
from pydantic_ai.messages import (
    BinaryContent,
    ModelResponse,
    ToolCallPart,
)
from pydantic_ai.models.function import FunctionModel
from shapely.geometry import box

from agents import pipeline
from agents.pipeline import search, split_blocks
from agents.session import SearchSession
from image_search.config import SearchSettings
from image_search.grid import Grid
from image_search.stats import survey

AOI = box(300_000, 796_000, 304_000, 800_000)
D1, D2 = date(2023, 5, 16), date(2023, 5, 20)


def flagged(cog, cloud, valid):
    """The mask fails the top two rows of cells, which look like the rest."""
    cloud[:200] = 1


def make_session(images, **settings):
    """The midpoint is 16 May."""
    settings = SearchSettings(cell_size_m=1000, **settings)
    grid = Grid(AOI, 1000)
    result = survey(images, grid, settings)
    return SearchSession(result, grid, settings, date(2023, 5, 6), date(2023, 5, 26))


def reviewer(answers):
    """A stand-in model. `answers` maps a date to (clear, bad), or is a function."""
    asked = []

    def reply(messages, info):
        content = messages[0].parts[-1].content
        day = date.fromisoformat(content[1].split()[-1].rstrip(":"))
        asked.append((day, messages))
        clear, bad = answers(messages) if callable(answers) else answers[day]
        args = {"clear": clear, "bad": bad, "reason": "seen"}
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, args)])

    return FunctionModel(reply), asked


def run(session, model):
    return asyncio.run(search(session, model))


def test_false_alarms_on_the_nearest_date_are_cleared(make_image):
    session = make_session(
        [make_image("a", day=16, edit=flagged), make_image("b", day=20)]
    )
    model, asked = reviewer({D1: (["A1:D4"], [])})
    pick, report = run(session, model)
    # 20 May passes everywhere, but 16 May is the midpoint, so is asked about first.
    assert [d.date for d in pick.dates] == [D1] and not pick.gaps.any()
    assert [day for day, _ in asked] == [D1]
    assert report.startswith("100.0% of the area is covered, from 2023-05-16.")


def test_the_next_date_is_checked_if_the_first_is_bad(make_image):
    session = make_session(
        [make_image("a", day=16, edit=flagged), make_image("b", day=20)]
    )
    model, asked = reviewer({D1: ([], ["A1:D4"]), D2: ([], [])})
    pick, _ = run(session, model)
    assert [d.date for d in pick.dates] == [D2]
    assert [day for day, _ in asked] == [D1, D2]


def test_every_cell_used_was_checked_even_if_the_mask_passes_it(make_image):
    session = make_session([make_image("a", day=16)])
    model, asked = reviewer({D1: ([], ["B2"])})
    pick, _ = run(session, model)
    assert len(asked) == 1 and pick.gaps.sum() == 1 and pick.gaps[1, 1]


def test_dates_that_are_nearly_all_cloud_are_not_asked_about(make_image):
    def cloudy(cog, cloud, valid):
        cloud[:] = 1

    model, asked = reviewer({})
    pick, report = run(make_session([make_image("a", day=16, edit=cloudy)]), model)
    assert not asked and not pick.dates
    assert "from no dates" in report


def test_failed_cells_near_bad_ones_stay_failed(make_image):
    """The model isn't told, so can't work round it. The ring here is one cell."""
    session = make_session([make_image("a", day=16, edit=flagged)])
    model, _ = reviewer({D1: (["A1:D4", "B1"], ["A1"])})
    pick, _ = run(session, model)
    # A1 is bad. B1, A2 and B2 are next to it, and the mask failed them. Naming B1
    # makes no difference.
    assert pick.gaps[:2, :2].all() and pick.gaps.sum() == 4


def test_the_model_sees_the_image_and_a_clearer_date(make_image):
    session = make_session(
        [make_image("a", day=16, edit=flagged), make_image("b", day=20)]
    )
    model, asked = reviewer({D1: (["A1:D4"], [])})
    run(session, model)
    content = asked[0][1][0].parts[-1].content
    text = " ".join(c for c in content if isinstance(c, str))
    assert "The mask failed: A1:D2" in text
    assert "For comparison only, the same cells on 2023-05-20" in text
    assert sum(isinstance(c, BinaryContent) for c in content) == 2


def test_cells_outside_the_block_are_sent_back(make_image):
    def answers(messages):
        return ([], ["A1"]) if len(messages) > 1 else ([], ["Z99"])

    model, asked = reviewer(answers)
    pick, _ = run(make_session([make_image("a", day=16)]), model)
    assert len(asked) == 2 and pick.gaps.sum() == 1


def test_a_block_without_a_usable_answer_keeps_the_masks_result(make_image):
    session = make_session([make_image("a", day=16, edit=flagged)])
    model, _ = reviewer(lambda messages: ([], ["Z99"]))
    pick, report = run(session, model)
    assert pick.gaps.sum() == 8
    assert "1 blocks got no usable answer" in report


def test_the_number_of_checks_is_limited(make_image, monkeypatch):
    monkeypatch.setattr(pipeline, "MAX_REVIEWS", 0)
    session = make_session([make_image("a", day=16, edit=flagged)])
    model, asked = reviewer({})
    pick, report = run(session, model)
    assert not asked and pick.gaps.sum() == 8
    assert "limit of 0 checks" in report
    assert "8 of the cells used were checked only by the mask" in report


def test_a_model_error_ends_the_search(make_image):
    def broken(messages):
        raise RuntimeError("no more money")

    with pytest.raises(RuntimeError, match="no more money"):
        run(make_session([make_image("a", day=16)]), reviewer(broken)[0])


def test_blocks_cover_the_grid_once():
    grid = Grid(box(0, 0, 45_000, 20_000), 1000)
    blocks = split_blocks(grid)
    assert [b.shape for b in blocks] == [(20, 15)] * 3
    assert sum(r * c for r, c in (b.shape for b in blocks)) == 45 * 20


def test_a_snowy_date_is_not_used_to_compare_with(make_image):
    """Its ground can't be seen. 24 May is hazier, but shows it."""

    def snow(cog, cloud, valid):
        cog[:8] = 900
        cog[8] = 10

    images = [make_image("a", day=16), make_image("s", day=20, edit=snow)]
    session = make_session([*images, make_image("c", day=24, value=80)])
    other, _ = session.view_clearest(D1, session.grid.window)
    assert other == date(2023, 5, 24)
