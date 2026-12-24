"""The search tools, as an MCP server for one search."""

from datetime import date
from typing import Annotated, Literal

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.utilities.types import Image
from pydantic import Field

Cells = Annotated[
    str,
    Field(description='Cells to show: "all", or a block from top left to bottom right'),
]
Blocks = Annotated[
    list[str], Field(description='Cells or blocks, such as ["C7", "A1:D4"], or ["all"]')
]


def build_server(session):
    mcp = FastMCP("image-search")

    def checked(action, *args, **kwargs):
        try:
            return action(*args, **kwargs)
        except ValueError as e:
            # The message tells the model how to correct the call.
            raise ToolError(str(e)) from e

    def picture(*args):
        caption, data = checked(session.view, *args)
        return [caption, Image(data=data, format="jpeg")]

    @mcp.tool
    def list_dates() -> str:
        """List every date with images, with coverage and mask statistics.

        "Passing checks" uses the archive's cloud mask, which is often wrong, and
        reflects your judgements so far.
        """
        return session.list_dates()

    @mcp.tool
    def view_date(
        day: date,
        cells: Cells = "all",
        style: Literal["colour", "snow"] = "colour",
        outlines: bool = True,
    ):
        """Look at one date. Columns are letters and rows are numbers.

        Red outlines are cells that currently fail; magenta has no image. Use
        blocks of at most 20 x 20 cells to see small clouds, shadow and haze. Style "snow" uses shortwave
        infrared: snow is cyan and most cloud is white or pink. Icy high cloud can
        also be cyan. Use it when something is plain white in colour.
        """
        return picture([day], cells, style, outlines)

    @mcp.tool
    def compare_dates(
        days: Annotated[list[date], Field(min_length=2, max_length=3)],
        cells: Cells = "all",
        style: Literal["colour", "snow"] = "colour",
    ):
        """Look at the same cells on 2 or 3 dates, side by side in the order given.

        The best way to tell ground from cloud: ground, buildings and dark lochs look
        the same on each date, while cloud, haze and shadow don't.
        """
        return picture(days, cells, style)

    @mcp.tool
    def check_haze(day: date) -> str:
        """Measure haze on this date by comparing it with clearer dates.

        Haze brightens the darkest ground in blue light. This finds haze that is hard
        to see in a picture. It is evidence, not proof: compare those cells by eye.
        """
        return checked(session.check_haze, day)

    @mcp.tool
    def judge_cells(
        day: date,
        reason: Annotated[str, Field(description="What you saw, in one sentence")],
        clear: Blocks = [],  # noqa: B006
        bad: Blocks = [],  # noqa: B006
        reset: Blocks = [],  # noqa: B006
    ) -> str:
        """Overrule the checks for cells you have viewed on this date.

        `clear` cells pass even if the mask failed them. `bad` cells fail even if
        the mask passed them. Other cells keep their result. Bad wins, so you can give
        a large clear block and list the bad cells inside it in the same call. Cells
        must have been viewed in blocks of at most 20 x 20 before they are cleared.
        `reset` removes your earlier judgements of cells.
        """
        return checked(session.judge, day, clear, bad, reason, reset)

    @mcp.tool
    def suggest_mosaic() -> str:
        """The dates a simple rule would pick, given your judgements so far.

        It uses few dates, then prefers the midpoint. Shows the gaps that are left.
        """
        return session.describe(session.suggest())

    @mcp.tool
    def try_mosaic(days: list[date]) -> str:
        """The result of using only these dates: cells from each, and the gaps.

        A date that would add very few cells is left out.
        """
        pick = checked(session.mosaic, days)
        return "\n".join(
            filter(None, [session.describe(pick), session.left_out(days, pick)])
        )

    return mcp
