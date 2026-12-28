"""Pictures for judging the cases: `python -m evals.review [case ...]`.

Writes one PNG per case to `evals/review/`, with a panel for each date to look
at. Cells that fail the mask or brightness checks are outlined in red. Where a case
lists bad cells for a date, a second panel outlines those instead. Snow cases also
get a SWIR view of each date.
"""

import argparse
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from evals.schema import load_cases
from evals.surveys import cached_survey
from image_search.config import GREEN_BAND, RGB_BANDS, SWIR1_BAND
from image_search.grid import parse_block
from image_search.preview import render
from image_search.reader import ImageReader

OUT = Path(__file__).with_name("review")
_TITLE = 24


def _views(case, day, failed):
    """The style, outlined cells and extra title of each panel for `day`."""
    checks = "outlined: fails the mask or brightness check"
    yield "colour", failed, checks
    if blocks := case.metadata.bad_cells.get(day):
        marked = np.zeros(case.inputs.grid.shape, dtype=bool)
        for block in blocks:
            marked[parse_block(block, case.inputs.grid).slices] = True
        yield "colour", marked, f"outlined: marked bad by eye ({marked.mean():.0%})"
    # Snow and cloud look the same in true colour, so show SWIR as well.
    if case.metadata.kind == "snow":
        yield "snow", failed, "SWIR: snow is cyan, most cloud is white or pink"


def picture(case, max_px=800):
    inputs, grid = case.inputs, case.inputs.grid
    stats = cached_survey(inputs).stats
    reader = ImageReader({*RGB_BANDS, GREEN_BAND, SWIR1_BAND})
    font = ImageFont.load_default(15)
    panels = []
    for day in case.metadata.review:
        tiles = [s for s in stats if s.image.date == day]
        failed = ~np.any([s.passes_on(grid, inputs.settings) for s in tiles], axis=0)
        for style, outlined, note in _views(case, day, failed):
            view = render(
                [s.image.cog for s in tiles],
                grid,
                style=style,
                failed=outlined,
                max_px=max_px,
                reader=reader,
            )
            panel = Image.new("RGB", (view.width + 10, view.height + _TITLE))
            panel.paste(view, (0, _TITLE))
            title = f"{case.name}  {day}  {note}"
            ImageDraw.Draw(panel).text((4, 4), title, font=font)
            panels.append(panel)
    out = Image.new("RGB", (sum(p.width for p in panels), panels[0].height))
    x = 0
    for panel in panels:
        out.paste(panel, (x, 0))
        x += panel.width
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cases", nargs="*")
    OUT.mkdir(exist_ok=True)
    for case in load_cases(parser.parse_args().cases).cases:
        path = OUT / f"{case.name}.png"
        picture(case).save(path)
        print(f"Wrote {path}", flush=True)


if __name__ == "__main__":
    main()
