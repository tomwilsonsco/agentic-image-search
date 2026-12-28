import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest
from shapely.geometry import Polygon, box

from image_search.config import SearchSettings
from image_search.grid import (
    CellWindow,
    Grid,
    cell_name,
    describe_cells,
    expand_cells,
    parse_cell,
)


@pytest.mark.parametrize("size,shape", [(1000, (4, 2)), (500, (6, 3)), (250, (10, 5))])
def test_grid_snaps_outwards_to_the_cell_size(size, shape):
    grid = Grid(box(300_100, 797_900, 301_200, 800_050), size)
    assert grid.left % size == 0 and grid.top % size == 0
    assert grid.shape == shape
    left, bottom, right, top = grid.bounds()
    assert left <= 300_100 and bottom <= 797_900
    assert right >= 301_200 and top >= 800_050


def test_in_aoi_leaves_out_cells_the_shape_misses_or_only_touches():
    triangle = Polygon([(0, 0), (0, 2000), (2000, 0)])
    assert Grid(triangle, 1000).in_aoi().tolist() == [[True, False], [True, True]]


def test_window_inside_has_whole_cells_only():
    grid = Grid(box(0, 0, 4000, 4000), 1000)
    assert grid.window_inside((500, 0, 4000, 3999)) == CellWindow(1, 4, 1, 4)
    assert grid.window_inside((500, 500, 1400, 1400)) is None
    assert grid.window_inside((9000, 9000, 9999, 9999)) is None


def test_blocks_cover_the_window_once():
    window = CellWindow(1, 6, 2, 5)
    cells = [
        (r, c)
        for b in window.blocks(2)
        for r in range(b.row_start, b.row_stop)
        for c in range(b.col_start, b.col_stop)
    ]
    assert len(cells) == len(set(cells)) == 15


def test_cell_names_round_trip():
    assert cell_name(0, 0) == "A1"
    assert cell_name(6, 2) == "C7"
    assert cell_name(0, 26) == "AA1"
    for col in (0, 25, 26, 701, 702):
        assert parse_cell(cell_name(11, col)) == (11, col)
    for bad in ("", "7", "C", "C0", "C-1"):
        with pytest.raises(ValueError):
            parse_cell(bad)


@pytest.mark.parametrize("size", [0, 75, 1010])
def test_settings_reject_sizes_that_do_not_fit_the_pixels(size):
    with pytest.raises(ValueError):
        SearchSettings(cell_size_m=size)


@pytest.mark.parametrize("seed", range(5))
def test_described_cells_expand_to_the_same_cells(seed):
    grid = Grid(box(0, 0, 15_000, 8000), 500)
    mask = np.random.default_rng(seed).random(grid.shape) < 0.6
    names = {cell_name(r, c) for r, c in np.argwhere(mask)}
    assert expand_cells(describe_cells(mask), grid) == names
    assert describe_cells(np.ones(grid.shape, dtype=bool)) == ["A1:AD16"]


def test_cells_in_the_area_are_worked_out_once_from_many_threads(monkeypatch):
    """Doing it in two threads at once crashed Python. This only counts, so that a
    mistake fails one test and not the whole run."""
    grid, calls = Grid(box(0, 0, 10_000, 10_000), 500), []
    work_out = Grid._work_out_in_aoi

    def counted(self):
        calls.append(1)
        time.sleep(0.05)
        return work_out(self)

    monkeypatch.setattr(Grid, "_work_out_in_aoi", counted)
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda _: grid.in_aoi(), range(8)))
    assert len(calls) == 1
    assert all(r.all() and not r.flags.writeable for r in results)
