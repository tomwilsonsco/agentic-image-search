from datetime import date

import numpy as np
import pytest
from shapely.geometry import Polygon, box

from image_search.archive import S2Image
from image_search.config import SearchSettings
from image_search.grid import Grid
from image_search.mosaic import GAP
from image_search.picker import pick_dates
from image_search.stats import ImageStats

START, END = date(2023, 5, 1), date(2023, 5, 31)  # Midpoint 16 May
GRID = Grid(box(0, 0, 10_000, 10_000), 500)  # 20 x 20 cells


def stats(day, clear, name="a", grid=GRID):
    """An image that passes in cells numbered in `clear`, counted along rows."""
    flat = np.full(grid.shape, 100, "f4")
    flat.flat[list(clear)] = 0
    image = S2Image(f"{day}{name}", date(2023, 5, day), None, "", "", "")
    zero = np.zeros(grid.shape, "f4")
    return ImageStats(image, grid.window, zero + 100, flat, zero, zero, zero, zero)


def pick(*images, grid=GRID, **settings):
    return pick_dates(images, grid, SearchSettings(**settings), START, END)


def days(result):
    return [d.date.day for d in result.dates]


def test_near_tie_goes_to_the_date_closest_to_the_midpoint():
    far, near = stats(1, range(398)), stats(15, range(396))
    assert days(pick(far, near, min_gain_pct=1)) == [15]
    assert days(pick(far, near, min_gain_pct=1, tie_pct=0)) == [1]


def test_a_clearly_better_date_beats_a_closer_one():
    assert days(pick(stats(1, range(400)), stats(16, range(390)))) == [1]


def test_a_date_made_redundant_is_dropped():
    """16 May ties and is picked first, but 1 May covers everything alone."""
    result = pick(stats(1, range(400)), stats(16, range(398)), min_gain_pct=0)
    assert days(result) == [1]
    assert not result.gaps.any()


def test_few_cells_left_does_not_make_every_date_tie():
    """Two cells are left: 1 May fills both, 17 May only one."""
    result = pick(
        stats(16, range(398)),
        stats(17, [398]),
        stats(1, [398, 399]),
        tie_pct=1,
        min_gain_pct=0,
    )
    assert days(result) == [16, 1]


def test_an_extra_date_for_a_few_cells_needs_the_minimum_set_to_zero():
    images = stats(16, range(399)), stats(1, [399])
    assert days(pick(*images, min_gain_pct=0)) == [16, 1]
    result = pick(*images)
    assert days(result) == [16]
    assert result.gaps.sum() == 1 and result.gaps[19, 19]


def test_tiles_from_one_day_count_as_one_date():
    west, east = stats(10, range(200), "w"), stats(10, range(200, 400), "e")
    result = pick(west, east, stats(16, range(300)))
    assert days(result) == [10]
    assert len(result.images) == 2
    assert result.images[result.choice[0, 0]].id == "10w"
    assert result.images[result.choice[19, 19]].id == "10e"


def test_nothing_clear():
    for result in (pick(), pick(stats(16, []))):
        assert result.dates == [] and result.images == []
        assert result.gaps.all() and (result.choice == GAP).all()


def test_cells_outside_the_search_area_are_ignored():
    grid = Grid(Polygon([(0, 0), (0, 10_000), (10_000, 0)]), 500)
    result = pick(stats(16, range(400), grid=grid), grid=grid)
    assert not result.gaps.any()
    assert ((result.choice != GAP) == grid.in_aoi()).all()


def test_equal_dates_do_not_depend_on_input_order():
    a, b = stats(15, range(400)), stats(17, range(400))
    assert days(pick(a, b)) == days(pick(b, a)) == [15]


@pytest.mark.parametrize("seed", range(5))
def test_covers_all_that_any_image_covers(seed):
    rng = np.random.default_rng(seed)
    images = [stats(d, np.flatnonzero(rng.random(400) < 0.3)) for d in range(1, 9)]
    result = pick(*images, min_gain_pct=0)
    possible = np.any([s.passes_on(GRID, SearchSettings()) for s in images], axis=0)
    assert ((result.choice != GAP) == possible).all()
    assert sum(d.cells for d in result.dates) == possible.sum()


def test_a_few_clear_cells_are_used_when_nothing_else_is_clear():
    """The minimum gain is for a further date, not the first."""
    assert days(pick(stats(10, range(3)), min_gain_pct=1)) == [10]


def test_a_further_date_must_add_the_minimum():
    result = pick(stats(16, range(397)), stats(10, range(397, 400)), min_gain_pct=1)
    assert days(result) == [16] and result.gaps.sum() == 3
