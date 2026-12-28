"""The square cells a search area is judged on."""

import math
import threading
from dataclasses import dataclass

import numpy as np
import shapely
from shapely.geometry.base import BaseGeometry

# One for all grids, as two can share a shape.
_AOI_LOCK = threading.Lock()


@dataclass(frozen=True)
class CellWindow:
    """A rectangle of cells. Stops are exclusive; row 0 is the northernmost."""

    row_start: int
    row_stop: int
    col_start: int
    col_stop: int

    @property
    def shape(self):
        return self.row_stop - self.row_start, self.col_stop - self.col_start

    @property
    def slices(self):
        return (
            slice(self.row_start, self.row_stop),
            slice(self.col_start, self.col_stop),
        )

    def overlap(self, other):
        """The cells in both windows, or None if there are none."""
        w = CellWindow(
            max(self.row_start, other.row_start),
            min(self.row_stop, other.row_stop),
            max(self.col_start, other.col_start),
            min(self.col_stop, other.col_stop),
        )
        return w if min(w.shape) > 0 else None

    def blocks(self, size):
        """Split into windows of at most `size` x `size` cells."""
        for row in range(self.row_start, self.row_stop, size):
            for col in range(self.col_start, self.col_stop, size):
                yield CellWindow(
                    row,
                    min(row + size, self.row_stop),
                    col,
                    min(col + size, self.col_stop),
                )


@dataclass(frozen=True)
class Grid:
    """Cells covering an area in EPSG:27700.

    Edges are multiples of the cell size, so overlapping searches at the same
    cell size share cells.
    """

    aoi: BaseGeometry
    cell_size: int

    def __post_init__(self):
        if self.aoi.is_empty or self.aoi.area == 0:
            raise ValueError("The search area is empty")

    @property
    def left(self):
        return math.floor(self.aoi.bounds[0] / self.cell_size) * self.cell_size

    @property
    def top(self):
        return math.ceil(self.aoi.bounds[3] / self.cell_size) * self.cell_size

    @property
    def shape(self):
        _, miny, maxx, _ = self.aoi.bounds
        return (
            math.ceil((self.top - miny) / self.cell_size),
            math.ceil((maxx - self.left) / self.cell_size),
        )

    @property
    def window(self):
        rows, cols = self.shape
        return CellWindow(0, rows, 0, cols)

    def bounds(self, window=None):
        """(left, bottom, right, top) of a window, or of the whole grid."""
        w = window or self.window
        return (
            self.left + w.col_start * self.cell_size,
            self.top - w.row_stop * self.cell_size,
            self.left + w.col_stop * self.cell_size,
            self.top - w.row_start * self.cell_size,
        )

    def window_inside(self, bounds):
        """The cells wholly inside `bounds`, or None if there are none."""
        left, bottom, right, top = bounds
        rows, cols = self.shape
        w = CellWindow(
            max(0, math.ceil((self.top - top) / self.cell_size)),
            min(rows, math.floor((self.top - bottom) / self.cell_size)),
            max(0, math.ceil((left - self.left) / self.cell_size)),
            min(cols, math.floor((right - self.left) / self.cell_size)),
        )
        return w if min(w.shape) > 0 else None

    def in_aoi(self):
        """True for each cell that overlaps the area by more than an edge.

        Worked out once and read-only. Shapes from `shapely` can't be prepared in
        several threads at once, which an agent's tools use: Python itself crashes.
        """
        with _AOI_LOCK:
            cached = self.__dict__.get("_in_aoi")
            if cached is None:
                cached = self._work_out_in_aoi()
                cached.flags.writeable = False
                # Set this way in case the class is frozen.
                object.__setattr__(self, "_in_aoi", cached)
        return cached

    def _work_out_in_aoi(self):
        rows, cols = self.shape
        x = self.left + np.arange(cols) * self.cell_size
        y = self.top - np.arange(1, rows + 1) * self.cell_size
        xx, yy = np.meshgrid(x, y)
        cells = shapely.box(xx, yy, xx + self.cell_size, yy + self.cell_size)
        shapely.prepare(self.aoi)
        return shapely.intersects(self.aoi, cells) & ~shapely.touches(self.aoi, cells)


def cell_name(row, col):
    """Spreadsheet-style name, such as C7: column letters, then row from 1."""
    letters = ""
    col += 1
    while col:
        col, rest = divmod(col - 1, 26)
        letters = chr(ord("A") + rest) + letters
    return f"{letters}{row + 1}"


def block_name(window):
    """The name of a `CellWindow`, such as "A1:C4", as `parse_block` takes it."""
    first = cell_name(window.row_start, window.col_start)
    last = cell_name(window.row_stop - 1, window.col_stop - 1)
    return first if first == last else f"{first}:{last}"


def parse_cell(name):
    """(row, col) of a name from `cell_name`."""
    name = name.strip().upper()
    letters = name.rstrip("0123456789")
    digits = name[len(letters) :]
    if not digits or int(digits) < 1 or not letters:
        raise ValueError(f"Not a cell name: {name!r}")
    col = 0
    for letter in letters:
        if not "A" <= letter <= "Z":
            raise ValueError(f"Not a cell name: {name!r}")
        col = col * 26 + ord(letter) - ord("A") + 1
    return int(digits) - 1, col - 1


def expand_cells(blocks, grid):
    """Cell names in `blocks`: "all", single cells, or corners like "A1:C4"."""
    out = set()
    for block in blocks:
        w = parse_block(block, grid)
        out |= {
            cell_name(r, c)
            for r in range(w.row_start, w.row_stop)
            for c in range(w.col_start, w.col_stop)
        }
    return out


def parse_block(block, grid):
    """The `CellWindow` for "all", a single cell, or corners like "A1:C4"."""
    if block.strip().lower() == "all":
        return grid.window
    first, _, last = block.partition(":")
    (r0, c0), (r1, c1) = parse_cell(first), parse_cell(last or first)
    rows, cols = grid.shape
    if not (0 <= r0 <= r1 < rows and 0 <= c0 <= c1 < cols):
        end = cell_name(rows - 1, cols - 1)
        raise ValueError(
            f"{block} is not a block inside the grid A1:{end}. Give the top left "
            "cell, then the bottom right."
        )
    return CellWindow(r0, r1 + 1, c0, c1 + 1)


def describe_cells(mask):
    """Blocks such as "A1:C4" that cover the True cells of `mask` exactly."""
    left = mask.copy()
    blocks = []
    for row, col in np.argwhere(mask):
        if not left[row, col]:
            continue
        stop = col
        while stop < mask.shape[1] and left[row, stop]:
            stop += 1
        end = row
        while end < mask.shape[0] and left[end, col:stop].all():
            end += 1
        left[row:end, col:stop] = False
        first, last = cell_name(row, col), cell_name(end - 1, stop - 1)
        blocks.append(first if first == last else f"{first}:{last}")
    return blocks
