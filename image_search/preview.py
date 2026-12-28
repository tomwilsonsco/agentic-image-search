"""Pictures of an image or mosaic, with the grid labelled, for visual checks."""

import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from rasterio.enums import Resampling

from image_search import archive
from image_search.config import GREEN_BAND, PIXEL_M, RGB_BANDS, SWIR1_BAND
from image_search.grid import cell_name


@dataclass(frozen=True)
class Style:
    """Bands shown as red, green and blue, and the reflectance shown as full."""

    bands: tuple[int, int, int]
    white: tuple[int, int, int]


STYLES = {
    "colour": Style(RGB_BANDS, (150, 150, 150)),
    # Snow is cyan, and most cloud is white or pink. In true colour both are plain
    # white. Icy high cloud can also look cyan, so check that the shapes follow the
    # ground or are the same on another date.
    "snow": Style((SWIR1_BAND, GREEN_BAND, RGB_BANDS[0]), (500, 900, 900)),
    # A file from `write_mosaic`, which has only red, green and blue.
    "mosaic": Style((1, 2, 3), (150, 150, 150)),
}

_MARGIN = 36
_NO_DATA = (255, 0, 255)
_GRID = (255, 255, 0)
_FAILED = (255, 60, 60)


def to_display(data, white=STYLES["colour"].white):
    """uint16 (3, rows, cols) to uint8 (rows, cols, 3); no data is magenta."""
    full = np.array(white, dtype="f4")[:, None, None]
    scaled = np.clip(data / full, 0, 1) * 255
    rgb = np.moveaxis(scaled.round().astype("uint8"), 0, -1).copy()
    rgb[(data == 0).all(axis=0)] = _NO_DATA
    return rgb


def _read_merged(hrefs, grid, window, cell_px, bands, reader):
    """The window from several files; later ones fill where earlier have no data."""
    rows, cols = window.shape
    out = np.zeros((len(bands), rows * cell_px, cols * cell_px), dtype="uint16")
    for href in hrefs:
        inside = grid.window_inside(reader.image_bounds(href))
        part = inside and inside.overlap(window)
        if not part:
            continue
        data = reader.read(
            href, grid.bounds(part), grid.cell_size / cell_px, bands, Resampling.average
        )
        top = (part.row_start - window.row_start) * cell_px
        left = (part.col_start - window.col_start) * cell_px
        target = out[:, top : top + data.shape[1], left : left + data.shape[2]]
        empty = (target == 0).all(axis=0)
        target[:, empty] = data[:, empty]
    return out


def render(
    hrefs, grid, window=None, style="colour", failed=None, max_px=1000, reader=archive
):
    """Render `window` of the grid, with cell names in the margins.

    `hrefs` is one file, or a list such as the tiles of one date. Cells outside
    them are magenta. `style` is a key of `STYLES`. Cells that are True in `failed`,
    an array for the whole grid, are outlined in red. `reader` can be an `ImageReader`,
    to look at the same images more than once.
    """
    window = window or grid.window
    rows, cols = window.shape
    cell_px = min(max_px // max(rows, cols), grid.cell_size // PIXEL_M)
    if cell_px < 1:
        raise ValueError("Too many cells for one preview; use a smaller window")
    if isinstance(hrefs, str | Path):
        hrefs = [hrefs]
    data = _read_merged(
        [str(h) for h in hrefs], grid, window, cell_px, STYLES[style].bands, reader
    )
    height, width = data.shape[1:]
    img = Image.new("RGB", (width + _MARGIN, height + _MARGIN), "black")
    img.paste(
        Image.fromarray(to_display(data, STYLES[style].white)), (_MARGIN, _MARGIN)
    )
    draw = ImageDraw.Draw(img)
    font = ImageFont.load_default(12)

    # With small cells, label and draw only every few lines.
    step = max(1, math.ceil(24 / cell_px))
    for i in range(0, cols, step):
        x = _MARGIN + i * cell_px
        draw.line([(x, _MARGIN), (x, _MARGIN + height)], fill=_GRID)
        name = cell_name(0, window.col_start + i)[:-1]
        centre = (x + cell_px / 2, _MARGIN / 2)
        draw.text(centre, name, fill="white", font=font, anchor="mm")
    for i in range(0, rows, step):
        y = _MARGIN + i * cell_px
        draw.line([(_MARGIN, y), (_MARGIN + width, y)], fill=_GRID)
        name = str(window.row_start + i + 1)
        centre = (_MARGIN / 2, y + cell_px / 2)
        draw.text(centre, name, fill="white", font=font, anchor="mm")
    if failed is not None:
        for row, col in np.argwhere(failed[window.slices]):
            x, y = _MARGIN + col * cell_px, _MARGIN + row * cell_px
            box = [x + 1, y + 1, x + cell_px - 1, y + cell_px - 1]
            if cell_px > 3:
                draw.rectangle(box, outline=_FAILED, width=max(1, cell_px // 13))
    return img
