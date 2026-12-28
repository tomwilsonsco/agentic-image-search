"""Build an RGB mosaic from a choice of image for each grid cell."""

import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import rasterio
import rasterio.shutil
from rasterio.features import geometry_mask
from rasterio.transform import from_origin
from rasterio.windows import Window

from image_search import archive
from image_search.config import CRS, PIXEL_M, RGB_BANDS
from image_search.grid import CellWindow

GAP = -1
_BLOCK_M = 10_000


def _read_block(block, grid, images, choice):
    """RGB for `block`, with 0 in gaps and outside the search area."""
    n = grid.cell_size // PIXEL_M
    rows, cols = block.shape
    out = np.zeros((3, rows * n, cols * n), dtype="uint16")
    chosen = choice[block.slices]
    for index in np.unique(chosen[chosen != GAP]):
        # Read only the part of the block that uses this image.
        used = chosen == index
        r = np.flatnonzero(used.any(axis=1))
        c = np.flatnonzero(used.any(axis=0))
        r0, r1, c0, c1 = r[0], r[-1] + 1, c[0], c[-1] + 1
        part = CellWindow(
            *(int(block.row_start + v) for v in (r0, r1)),
            *(int(block.col_start + v) for v in (c0, c1)),
        )
        data = archive.read(images[index].cog, grid.bounds(part), PIXEL_M, RGB_BANDS)
        pixels = np.kron(used[r0:r1, c0:c1], np.ones((n, n), dtype=bool))
        target = out[:, r0 * n : r1 * n, c0 * n : c1 * n]
        target[:, pixels] = data[:, pixels]
    left, _, _, top = grid.bounds(block)
    outside = geometry_mask(
        [grid.aoi], out.shape[1:], from_origin(left, top, PIXEL_M, PIXEL_M)
    )
    out[:, outside] = 0
    return out


def write_mosaic(path, grid, images, choice, workers=4):
    """Write a Cloud Optimised GeoTIFF of original values, clipped to the area.

    `choice` has the index into `images` for each cell, or GAP. Works block by
    block, so memory use doesn't grow with the area. A read that still fails
    after its retries raises, as a gap would look like missing coverage.
    """
    choice = np.asarray(choice)
    if choice.shape != grid.shape:
        raise ValueError(f"choice is {choice.shape} but the grid is {grid.shape}")
    if choice.max() >= len(images) or choice.min() < GAP:
        raise ValueError("choice refers to an image that isn't in images")
    n = grid.cell_size // PIXEL_M
    rows, cols = grid.shape
    profile = {
        "driver": "GTiff",
        "dtype": "uint16",
        "count": 3,
        "height": rows * n,
        "width": cols * n,
        "crs": CRS,
        "transform": from_origin(grid.left, grid.top, PIXEL_M, PIXEL_M),
        "nodata": 0,
        "tiled": True,
        "compress": "deflate",
        "BIGTIFF": "IF_SAFER",
    }
    path = Path(path)
    blocks = list(grid.window.blocks(max(1, _BLOCK_M // grid.cell_size)))
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        draft = Path(tmp) / "draft.tif"
        with (
            rasterio.open(draft, "w", **profile) as dst,
            ThreadPoolExecutor(workers) as pool,
        ):
            # A few blocks at a time, so finished ones don't pile up in memory.
            for i in range(0, len(blocks), workers):
                batch = blocks[i : i + workers]
                read = pool.map(lambda b: _read_block(b, grid, images, choice), batch)
                for block, data in zip(batch, read, strict=True):
                    window = Window(
                        block.col_start * n,
                        block.row_start * n,
                        data.shape[2],
                        data.shape[1],
                    )
                    dst.write(data, window=window)
            dst.colorinterp = [
                rasterio.enums.ColorInterp.red,
                rasterio.enums.ColorInterp.green,
                rasterio.enums.ColorInterp.blue,
            ]
        rasterio.shutil.copy(draft, path, driver="COG", compress="deflate")
    return path
