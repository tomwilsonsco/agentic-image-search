"""One agent that checks the images by eye and chooses the mosaic."""

from datetime import date

from pydantic import BaseModel, Field
from pydantic_ai import Agent, ModelRetry
from pydantic_ai.mcp import MCPToolset
from pydantic_ai.models.openrouter import OpenRouterModel, OpenRouterModelSettings
from pydantic_ai.usage import UsageLimits

from agents.session import CLOSE_VIEW_CELLS
from agents.spending import LoggedModel, read_log, total
from agents.tools import build_server
from agents.tracing import search_span

INSTRUCTIONS = """\
You find cloud-free Sentinel-2 coverage of an area in Scotland. The area is divided
into cells. Choose the dates to use, and judge which cells are really clear.

What counts, in order:
1. No visible cloud, haze or cloud shadow in the cells used. Thin haze is not
   acceptable. A gap is better than a bad cell.
2. Cover as much of the area as really is clear.
3. Use as few dates as possible.
4. Prefer dates close to the midpoint of the range. Dates that cover almost the same
   (within 1% of the area) count as equal.

The archive's cloud mask is only a first guess, and it is wrong in both directions:
- It fails clear ground: pale fields, crop covers, buildings, sand, rock, coast, snow.
- It passes thin haze, small clouds and cloud shadow.
So a date with a low pass rate may be completely clear, and a date with a high pass
rate may be hazy.

How to work:
1. Call list_dates. Dates that the mask says are nearly all cloud can be ignored.
2. View the promising dates, starting near the midpoint. Compare dates to tell ground
   from cloud: ground stays the same, cloud and its shadow move.
3. Call check_haze for each date you may use. Look closely at the cells it lists, next
   to another date if there is one. Milky, washed-out or streaked ground is haze.
4. View each date you will use in blocks of at most 20 x 20 cells, all of it. Look for
   small clouds, dark shadow beside them, and haze, in cells without a red outline too.
   Read cell names from the letters above and the numbers on the left.
5. Then judge each date in one call: clear for cells the mask failed wrongly, and bad
   for every cell with cloud, shadow or haze. If in doubt, a cell is bad.
6. Use suggest_mosaic or try_mosaic to see the result. If one date really covers
   everything, use it alone. A date that adds very little is left out for you.
7. Answer with the dates to use, or no dates if nothing useful is clear. Gaps are fine
   where nothing is clear.

You can ask for several pictures at once. Don't repeat a picture. The report is for the
person who asked: say which dates were used, how much is covered, and why any gaps
remain.
"""

# Enough for a careful search, and a bound on what one search can cost.
LIMITS = UsageLimits(
    request_limit=30, tool_calls_limit=60, total_tokens_limit=1_000_000
)


class Answer(BaseModel):
    dates: list[date] = Field(description="Dates to use, or empty if nothing is clear")
    report: str = Field(description="Two to five plain sentences")


def openrouter(name, label=""):
    # Reasoning counts towards max_tokens, and some models use a lot of it.
    settings = OpenRouterModelSettings(
        openrouter_usage={"include": True},
        max_tokens=16_000,
        temperature=0,
        # By default Pydantic AI adds a note to the system prompt after the first
        # picture. Claude ties its reasoning to the prompt, so some hosts then reject
        # the next call. This sends the note from the start.
        framing_announcement="always",
        # Each call repeats the whole conversation. This makes the repeats cheaper on
        # Claude and GPT. Others cache by themselves or not at all.
        openrouter_cache_instructions=True,
        openrouter_cache_messages=True,
    )
    return LoggedModel(OpenRouterModel(name, settings=settings), label)


def build_agent(session, model):
    agent = Agent(
        model,
        name="searcher",
        output_type=Answer,
        instructions=INSTRUCTIONS,
        toolsets=[MCPToolset(build_server(session))],
        retries=3,
    )

    @agent.output_validator
    def dates_were_checked(answer: Answer) -> Answer:
        try:
            pick = session.mosaic(answer.dates)
        except ValueError as e:
            raise ModelRetry(str(e)) from e
        for check in (session.unreviewed, session.nearer_dates):
            if problems := check(answer.dates, pick):
                raise ModelRetry(problems)
        return answer

    return agent


async def search(session, model, name="search", details=None):
    """Returns the `Pick` for the agent's dates, and its report.

    `name` and `details` identify the search in the traces.
    """
    log_from = len(read_log())
    question = f"Find clear coverage from {session.start} to {session.end}."
    with search_span(name, question, details or {}) as set_output:
        answer = await _ask(session, model, question)
        pick = session.mosaic(answer.dates)
        calls = [c for c in read_log()[log_from:] if c["label"] == name]
        # The agent wrote its report before the code left out any date.
        notes = [answer.report, session.left_out(answer.dates, pick)]
        if unseen := session.not_viewed_closely(pick):
            notes.append(
                f"{unseen} of the cells used were only seen in pictures of more than "
                f"{CLOSE_VIEW_CELLS} x {CLOSE_VIEW_CELLS} cells, so small clouds there "
                "may be missed."
            )
        if session.failed:
            notes.append(
                f"{len(session.failed)} images could not be read, so the gaps may "
                "not be real."
            )
        report = "\n\n".join(filter(None, notes))
        lines = [session.describe(pick), report]
        lines.append(f"Cost ${total(calls):.4f} in {len(calls)} LLM calls")
        if session.picture_dir:
            lines.append(f"Pictures it saw: {session.picture_dir}")
        set_output("\n\n".join(lines))
    return pick, report


async def _ask(session, model, question):
    result = await build_agent(session, model).run(
        question,
        usage_limits=LIMITS,
    )
    return result.output
