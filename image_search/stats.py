"""Measure cloud, shadow, brightness, snow and coverage in each grid cell."""

import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import numpy as np
from rasterio.enums import Resampling

from image_search import archive
from image_search.archive import S2Image
from image_search.config import BLUE_BAND, GREEN_BAND, PIXEL_M, SWIR1_BAND
from image_search.grid import CellWindow

logger = logging.getLogger(__name__)

# Values in the archive's cloud mask. 0 is clear or outside the image, so the
# mask can't be used without valid_pixels.
CLOUD = 1
SHADOW = 2

# Bigger blocks mean fewer requests, which CEDA limits. A 50 km block of a mask
# is 25 MB.
_BLOCK_M = 50_000


@dataclass
class ImageStats:
    """Percentages for the cells of `window`, the part of the grid in the image.

    `valid` is a percentage of the cell. The rest are percentages of its valid
    pixels, and are 100 where there are none. `snow` is bright pixels that SWIR
    shows to be snow, and `bright` is the other bright pixels.

    `dark_blue` is not a percentage: it is the reflectance of the darker blue pixels
    (10th percentile). Haze scatters blue light, so it is higher than on a clear date.
    """

    image: S2Image
    window: CellWindow
    valid: np.ndarray
    cloud: np.ndarray
    shadow: np.ndarray
    bright: np.ndarray
    snow: np.ndarray
    dark_blue: np.ndarray

    def passes(self, settings):
        """True for each cell of `window` that is complete and clear."""
        return (
            (self.valid == 100)
            & (self.cloud + self.shadow <= settings.max_cloud_pct)
            & (self.bright <= settings.max_bright_pct)
        )

    def passes_on(self, grid, settings):
        """`passes` on the whole grid, False outside the image."""
        out = np.zeros(grid.shape, dtype=bool)
        out[self.window.slices] = self.passes(settings)
        return out


@dataclass
class Survey:
    """Every image measured, and those that couldn't be read."""

    stats: list[ImageStats] = field(default_factory=list)
    # Images in the dates that couldn't be read, or were skipped: the gaps where
    # they are may not be real.
    failed: dict[str, str] = field(default_factory=dict)
    # Images from outside the dates, only for comparing haze.
    references: list[ImageStats] = field(default_factory=list)
    # These only weaken the haze evidence.
    failed_references: dict[str, str] = field(default_factory=dict)


def _per_cell(flags, factor):
    """Count True values in each `factor` x `factor` square."""
    rows, cols = flags.shape
    return flags.reshape(rows // factor, factor, cols // factor, factor).sum((1, 3))


def _percentile_per_cell(data, factor, q):
    rows, cols = data.shape[0] // factor, data.shape[1] // factor
    cells = data.reshape(rows, factor, cols, factor).swapaxes(1, 2)
    return np.percentile(cells.reshape(rows, cols, factor**2), q, axis=2)


def _percent(count, total):
    return np.where(total > 0, 100 * count / np.maximum(total, 1), 100).astype("f4")


def measure(image, grid, settings):
    """`ImageStats` for one image, or None if no whole cell is inside it."""
    window = grid.window_inside(archive.image_bounds(image.cog))
    if window is None:
        return None
    result = ImageStats(
        image, window, *(np.empty(window.shape, dtype="f4") for _ in range(6))
    )
    for block in window.blocks(max(1, _BLOCK_M // grid.cell_size)):
        bounds = grid.bounds(block)
        valid = archive.read(image.valid, bounds, PIXEL_M) == 1
        mask = archive.read(image.cloud, bounds, PIXEL_M)
        # The file stores all bands together, so extra ones add no requests.
        blue, green, swir = archive.read(
            image.cog,
            bounds,
            settings.bright_res_m,
            (BLUE_BAND, GREEN_BAND, SWIR1_BAND),
            Resampling.average,
        ).astype("f4")
        bright = blue >= settings.bright_blue_min
        snow = bright & (green - swir > settings.snow_ndsi_min * (green + swir))
        n = grid.cell_size // PIXEL_M
        n_valid = _per_cell(valid, n)
        n_blue = grid.cell_size // settings.bright_res_m
        out = (
            slice(
                block.row_start - window.row_start, block.row_stop - window.row_start
            ),
            slice(
                block.col_start - window.col_start, block.col_stop - window.col_start
            ),
        )
        result.valid[out] = 100 * n_valid / n**2
        result.cloud[out] = _percent(_per_cell(valid & (mask == CLOUD), n), n_valid)
        result.shadow[out] = _percent(_per_cell(valid & (mask == SHADOW), n), n_valid)
        n_coarse = _per_cell(blue > 0, n_blue)
        result.bright[out] = _percent(_per_cell(bright & ~snow, n_blue), n_coarse)
        result.dark_blue[out] = _percentile_per_cell(blue, n_blue, 10)
        result.snow[out] = _percent(_per_cell(snow, n_blue), n_coarse)
    return result


def survey(images, grid, settings, workers=4, references=()):
    """Measure every image. Failed reads are listed, never dropped quietly."""
    if grid.cell_size != settings.cell_size_m:
        raise ValueError("The grid and the settings have different cell sizes")
    result = Survey()
    with ThreadPoolExecutor(workers) as pool:
        futures = [
            (i, pool.submit(measure, i, grid, settings), result.stats, result.failed)
            for i in images
        ] + [
            (
                i,
                pool.submit(measure, i, grid, settings),
                result.references,
                result.failed_references,
            )
            for i in references
        ]
        for image, future, kept, failed in futures:
            try:
                stats = future.result()
            except Exception as e:
                logger.error("Could not read %s: %s", image.id, e)
                failed[image.id] = repr(e)
            else:
                if stats is not None:
                    kept.append(stats)
    return result
