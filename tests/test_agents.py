import asyncio
import json
import threading
from datetime import date

import httpx
import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic_ai import Agent
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import (
    BinaryContent,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models import override_allow_model_requests
from pydantic_ai.models.function import FunctionModel
from pydantic_ai.models.openrouter import OpenRouterModel
from pydantic_ai.providers.openrouter import OpenRouterProvider
from shapely.geometry import box
from tenacity import wait_none

from agents.searcher import openrouter, search
from agents.session import SearchSession
from agents.spending import LoggedModel, SpendingLimitReached, read_log, total
from image_search.config import SearchSettings
from image_search.grid import Grid
from image_search.stats import survey

AOI = box(300_000, 796_000, 304_000, 800_000)
D1, D2 = date(2023, 5, 16), date(2023, 5, 20)


def flagged(cog, cloud, valid):
    cloud[:200] = 1


@pytest.fixture
def session(make_image):
    """16 May has its top half failed by the mask; 20 May passes everywhere.

    20 May is the midpoint. The grid is 4 x 4, so the ring round cloud is off.
    """
    settings = SearchSettings(cell_size_m=1000)
    grid = Grid(AOI, 1000)
    images = [make_image("a", day=16, edit=flagged), make_image("b", day=20)]
    result = survey(images, grid, settings)
    return SearchSession(result, grid, settings, date(2023, 5, 10), date(2023, 5, 30))


def scripted(*steps):
    """A stand-in model that makes these tool calls in turn, and what it was sent."""
    seen = []

    def reply(messages, info):
        seen.append(messages)
        turn = sum(isinstance(m, ModelResponse) for m in messages)
        name, args = steps[turn]
        name = info.output_tools[0].name if name == "answer" else name
        return ModelResponse(parts=[ToolCallPart(name, args)])

    return FunctionModel(reply), seen


def run(session, model):
    return asyncio.run(search(session, model))


def test_judgements_change_the_result(session):
    assert [d.date for d in session.suggest().dates] == [D2]
    session.view([D1, D2])
    session.judge(D1, ["all"], [], "clear")
    session.judge(D2, [], ["A1"], "cloud")
    pick = session.suggest()
    assert [d.date for d in pick.dates] == [D1] and not pick.gaps.any()

    session.judge(D1, [], ["B1:C2"], "haze")
    assert session.mosaic([D1]).gaps.sum() == 4


def test_cells_must_be_viewed_before_they_are_judged(session):
    session.view([D1], "A1:B2")
    session.judge(D1, ["A1:B2"], [], "clear")
    with pytest.raises(ValueError, match="Not viewed closely"):
        session.judge(D1, ["A1:C2"], [], "clear")


def test_a_judgement_needs_cells(session):
    with pytest.raises(ValueError, match="No cells given"):
        session.judge(D1, [], [], "clear ground")


def test_cells_need_a_close_view_before_they_are_cleared(session, monkeypatch):
    monkeypatch.setattr("agents.session.CLOSE_VIEW_CELLS", 2)
    session.view([D1])
    with pytest.raises(ValueError, match="at most 2 x 2"):
        session.judge(D1, ["A1:B2"], [], "clear")
    session.judge(D1, [], ["A3"], "cloud")
    session.view([D1], "A1:B2")
    session.judge(D1, ["A1:B2"], [], "clear")


def test_clearing_a_block_does_not_bring_back_bad_cells(session):
    session.view([D1])
    session.judge(D1, ["all"], ["B2"], "one cloud")
    assert session.mosaic([D1]).gaps.sum() == 1
    assert "Still bad from an earlier call: B2" in session.judge(D1, ["all"], [], "?")
    assert session.mosaic([D1]).gaps.sum() == 1
    session.judge(D1, ["all"], [], "It was a white roof", reset=["B2"])
    assert not session.mosaic([D1]).gaps.any()


def test_haze_is_measured_against_a_clearer_date(make_image):
    def hazy(cog, cloud, valid):
        cog[:, :200, :200] += 60

    settings, grid = SearchSettings(cell_size_m=1000), Grid(AOI, 1000)
    images = [make_image("a", day=16, edit=hazy)]
    alone = survey(images, grid, settings)
    session = SearchSession(alone, grid, settings, D1, D2)
    assert "nothing clear to compare" in session.check_haze(D1)

    outside = [make_image("ref", day=30)]
    result = survey(images, grid, settings, references=outside)
    session = SearchSession(result, grid, settings, D1, D2)
    assert "4 cells currently pass and need a close look: A1:B2" in session.check_haze(
        D1
    )
    # A reference is only for comparing: it can't be used or viewed.
    assert list(session.by_date) == [D1]
    with pytest.raises(ValueError, match="no image"):
        session.mosaic([date(2023, 5, 30)])


def test_pictures_are_saved(session, tmp_path):
    session.picture_dir = tmp_path / "p"
    caption, data = session.view([D1, D2], "A1:B2")
    assert "2023-05-16, 2023-05-20 (left to right), cells A1:B2" in caption
    (saved,) = session.picture_dir.iterdir()
    assert saved.read_bytes() == data


def test_cells_without_data_never_pass(make_image):
    def half(cog, cloud, valid):
        cog[:, :, :200] = 0
        valid[:, :200] = 0

    settings, grid = SearchSettings(cell_size_m=1000), Grid(AOI, 1000)
    result = survey([make_image("a", day=16, edit=half)], grid, settings)
    session = SearchSession(result, grid, settings, D1, D2)
    session.view([D1])
    session.judge(D1, ["all"], [], "clear")
    assert session.mosaic([D1]).gaps.sum() == 8


def test_agent_sees_pictures_and_its_judgements_decide_the_cells(session):
    model, seen = scripted(
        ("list_dates", {}),
        ("compare_dates", {"days": ["2023-05-16", "2023-05-20"]}),
        ("judge_cells", {"day": "2023-05-16", "clear": ["all"], "reason": "same"}),
        ("judge_cells", {"day": "2023-05-20", "bad": ["A1"], "reason": "cloud"}),
        ("answer", {"dates": ["2023-05-16"], "report": "Clear."}),
    )
    pick, report = run(session, model)
    assert [d.date for d in pick.dates] == [D1] and not pick.gaps.any()
    assert report == "Clear."
    assert session.judgements == [(D1, ["all"], [], "same"), (D2, [], ["A1"], "cloud")]
    assert images_in(seen[2]) == 1


def images_in(messages):
    count = 0
    for message in messages:
        for part in message.parts if isinstance(message, ModelRequest) else ():
            if isinstance(part, ToolReturnPart | UserPromptPart):
                content = part.content
                items = content if isinstance(content, list | tuple) else [content]
                count += sum(isinstance(i, BinaryContent) for i in items)
    return count


def test_each_search_has_its_own_named_trace(session, monkeypatch):
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(trace, "get_tracer", provider.get_tracer)
    model, _ = scripted(
        ("view_date", {"day": "2023-05-20"}),
        ("answer", {"dates": ["2023-05-20"], "report": "Fine."}),
    )
    asyncio.run(search(session, model, "case_a #12ab", {"case": "case_a"}))
    span = next(s for s in exporter.get_finished_spans() if s.name == "case_a #12ab")
    assert span.parent is None
    assert json.loads(span.attributes["metadata"]) == {"case": "case_a"}
    assert "2023-05-20: 16 cells" in span.attributes["output.value"]


def test_agent_can_correct_mistakes(session):
    model, seen = scripted(
        ("view_date", {"day": "2023-05-17"}),
        ("judge_cells", {"day": "2023-05-16", "clear": ["all"], "reason": "x"}),
        ("answer", {"dates": ["2023-05-17"], "report": "Wrong date."}),
        ("answer", {"dates": [], "report": "Nothing."}),
        ("compare_dates", {"days": ["2023-05-16", "2023-05-20"]}),
        ("answer", {"dates": [], "report": "Nothing."}),
    )
    pick, _ = run(session, model)
    assert pick.dates == [] and pick.gaps.all()
    assert "no image on 2023-05-17" in str(seen[1][-1])
    assert "Not viewed closely" in str(seen[2][-1])
    assert "no image on 2023-05-17" in str(seen[3][-1])
    assert "Look at these before answering" in str(seen[4][-1])


def test_every_call_is_logged_and_the_limit_stops_the_run(session, tmp_path):
    model, seen = scripted(
        ("list_dates", {}), ("suggest_mosaic", {}), ("suggest_mosaic", {})
    )
    log = tmp_path / "runs" / "calls.jsonl"
    # The stand-in reports no cost, so each call counts as 5 cents.
    logged = LoggedModel(model, "test", log, limit_usd=0.10)
    with pytest.raises(SpendingLimitReached):
        run(session, logged)
    calls = read_log(log)
    assert len(calls) == len(seen) == 2
    assert calls[0]["label"] == "test" and calls[0]["input_tokens"] > 0
    assert total(calls) == pytest.approx(0.10)


@pytest.mark.parametrize("name", ["anthropic/claude-haiku-5.5", "qwen/qwen4-35b-a3b"])
def test_system_prompt_does_not_change_after_a_picture(
    session, monkeypatch, tmp_path, name
):
    """Claude rejects its earlier reasoning if the prompt changes. Nothing is sent."""
    prompts = []

    def reply(request):
        messages = json.loads(request.content)["messages"]
        prompts.append([m["content"] for m in messages if m["role"] == "system"])
        if len(prompts) <= 2:
            tool, args = "view_date", {"day": str([D1, D2][len(prompts) - 1])}
        else:
            tool, args = "final_result", {"dates": [str(D2)], "report": "ok"}
        call = {"name": tool, "arguments": json.dumps(args)}
        message = {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {"id": f"c{len(prompts)}", "type": "function", "function": call}
            ],
        }
        choice = {
            "index": 0,
            "message": message,
            "finish_reason": "tool_calls",
            "native_finish_reason": "tool_calls",
        }
        body = {
            "id": "1",
            "object": "chat.completion",
            "created": 1,
            "model": name,
            "provider": "test",
            "choices": [choice],
            "usage": {
                "prompt_tokens": 1,
                "completion_tokens": 1,
                "total_tokens": 2,
                "cost": 0.0,
            },
        }
        return httpx.Response(200, json=body)

    client = httpx.AsyncClient(transport=httpx.MockTransport(reply))
    provider = OpenRouterProvider(api_key="unused", http_client=client)
    monkeypatch.setenv("OPENROUTER_API_KEY", "unused")
    model = LoggedModel(
        OpenRouterModel(name, provider=provider, settings=openrouter(name).settings),
        path=tmp_path / "log.jsonl",
    )
    with override_allow_model_requests(True):
        asyncio.run(search(session, model))
    assert len(prompts) == 3
    assert prompts[0] == prompts[1] == prompts[2]


def test_a_date_that_adds_a_few_cells_is_left_out(session):
    session.view([D1, D2])
    session.judge(D1, ["all"], ["B2"], "one cloud")
    session.judge(D2, [], ["A1"], "another")
    assert len(session.mosaic([D1, D2]).dates) == 2
    session.settings = session.settings.model_copy(update={"min_gain_pct": 50})
    pick = session.mosaic([D1, D2])
    assert len(pick.dates) == 1 and pick.gaps.any()
    assert "Not used" in session.left_out([D1, D2], pick)


@pytest.mark.parametrize("status, calls", [(502, 3), (429, 3), (400, 1)])
def test_temporary_model_errors_are_retried(tmp_path, monkeypatch, status, calls):
    monkeypatch.setattr(LoggedModel, "wait", wait_none())
    made = []

    def flaky(messages, info):
        made.append(1)
        if len(made) < 3:
            raise ModelHTTPError(status, "some/model")
        return ModelResponse(parts=[TextPart("ok")])

    model = LoggedModel(FunctionModel(flaky), path=tmp_path / "log.jsonl")
    agent = Agent(model)
    if status == 400:
        with pytest.raises(ModelHTTPError):
            asyncio.run(agent.run("hi"))
    else:
        assert asyncio.run(agent.run("hi")).output == "ok"
    assert len(made) == calls


def test_judgements_made_at_once_are_all_kept(make_image):
    """Tools run in threads: four rejections of different columns at the same time."""
    settings = SearchSettings(cell_size_m=100)
    grid = Grid(AOI, 100)
    session = SearchSession(
        survey([make_image("b", day=20)], grid, settings), grid, settings, D1, D2
    )
    session.viewed[D2][:] = True
    for _ in range(5):
        session.judge(D2, [], [], "start again", reset=["all"])
        go = threading.Barrier(4)

        def reject(cols, go=go):
            go.wait()
            session.judge(D2, [], [cols], "cloud")

        strips = ["A1:J40", "K1:T40", "U1:AD40", "AE1:AN40"]
        threads = [threading.Thread(target=reject, args=(c,)) for c in strips]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert session.mosaic([D2]).gaps.all()


def test_a_date_that_others_cover_is_dropped(make_image):
    """A covers the left half, B the right, C half of each: C adds nothing."""

    def cloudy(*halves):
        def edit(cog, cloud, valid):
            cloud[:] = 1
            for rows, cols in halves:
                cloud[rows, cols] = 0

        return edit

    left, right = (slice(None), slice(0, 200)), (slice(None), slice(200, 400))
    top_left, top_right = (slice(0, 200), slice(0, 200)), (
        slice(0, 200),
        slice(200, 400),
    )
    images = [
        make_image("a", day=3, edit=cloudy(left)),
        make_image("b", day=28, edit=cloudy(right)),
        make_image("c", day=16, edit=cloudy(top_left, top_right)),
    ]
    settings, grid = SearchSettings(cell_size_m=1000), Grid(AOI, 1000)
    session = SearchSession(
        survey(images, grid, settings),
        grid,
        settings,
        date(2023, 5, 1),
        date(2023, 5, 31),
    )
    days = [date(2023, 5, d) for d in (3, 16, 28)]
    for order in (days, days[::-1], [days[1], days[0], days[2]]):
        pick = session.mosaic(order)
        assert sorted(d.date.day for d in pick.dates) == [3, 28]
        assert not pick.gaps.any()


@pytest.mark.parametrize("dates", [[], ["2023-05-20"]])
def test_an_answer_needs_the_dates_to_be_seen(session, dates):
    """Whole cover, or none, straight away: both are sent back until it looks."""
    model, seen = scripted(
        ("answer", {"dates": dates, "report": "Done."}),
        ("view_date", {"day": "2023-05-20"}),
        ("answer", {"dates": dates, "report": "Done."}),
        ("view_date", {"day": "2023-05-16"}),
        ("answer", {"dates": dates, "report": "Done."}),
    )
    pick, report = run(session, model)
    assert "Look at these before answering" in str(seen[1][-1])
    assert [d.date for d in pick.dates] == [date.fromisoformat(d) for d in dates]
    # The first view was of the whole area, which is 4 x 4 cells, so close enough.
    assert "were only seen" not in report


def test_cells_near_marked_cloud_need_clearing_by_name(make_image):
    """The mask fails the top half. Clearing it all brings back none of the cells
    within 200 m (2 cells) of the cloud the agent marked, until they are named."""
    settings = SearchSettings(cell_size_m=100, cloud_ring_m=200)
    grid = Grid(AOI, 100)
    session = SearchSession(
        survey([make_image("a", day=16, edit=flagged)], grid, settings),
        grid,
        settings,
        D1,
        D2,
    )
    session.viewed[D1][:] = session.viewed_close[D1][:] = True
    text = session.judge(D1, ["all"], ["A1:J5"], "cloud in the corner")
    # Rows 6-7 of columns A-L, and columns K-L of rows 1-5.
    assert "34 cells still fail" in text and "by name" in text
    assert (~session.date_passes(D1)).sum() == 50 + 34
    session.judge(D1, ["K1:L2", "A6"], [], "fields, seen close up")
    assert (~session.date_passes(D1)).sum() == 50 + 34 - 5
    # Cells that the mask passed are not affected.
    assert session.date_passes(D1)[20:].all()


@pytest.fixture
def near_and_far(make_image):
    """4 May is next to the midpoint, but the mask fails its top row of cells, as in
    Fife. 20 May is far from the midpoint and passes everywhere."""

    def top_row(cog, cloud, valid):
        cloud[:100] = 1

    settings = SearchSettings(cell_size_m=1000)
    grid = Grid(AOI, 1000)
    images = [make_image("a", day=4, edit=top_row), make_image("b", day=20)]
    result = survey(images, grid, settings)
    return SearchSession(result, grid, settings, date(2023, 5, 1), date(2023, 5, 9))


def test_a_nearer_date_must_be_judged_and_then_used(near_and_far):
    model, seen = scripted(
        ("compare_dates", {"days": ["2023-05-04", "2023-05-20"]}),
        ("answer", {"dates": ["2023-05-20"], "report": "Far."}),
        ("judge_cells", {"day": "2023-05-04", "clear": ["all"], "reason": "fields"}),
        ("answer", {"dates": ["2023-05-20"], "report": "Far."}),
        ("answer", {"dates": ["2023-05-04"], "report": "Near."}),
    )
    pick, _ = run(near_and_far, model)
    assert "2023-05-04 would be nearer the midpoint" in str(seen[2][-1])
    assert "By the rules, 2023-05-04 is better" in str(seen[4][-1])
    assert [d.date for d in pick.dates] == [date(2023, 5, 4)]


def test_a_nearer_date_with_cloud_can_be_left_out(near_and_far):
    model, _ = scripted(
        ("compare_dates", {"days": ["2023-05-04", "2023-05-20"]}),
        ("judge_cells", {"day": "2023-05-04", "bad": ["A1:D1"], "reason": "cloud"}),
        ("answer", {"dates": ["2023-05-20"], "report": "Far, but clear."}),
    )
    pick, _ = run(near_and_far, model)
    assert [d.date for d in pick.dates] == [date(2023, 5, 20)]
