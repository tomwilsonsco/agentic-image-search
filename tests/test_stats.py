from dataclasses import replace

import numpy as np
import pytest
from shapely.geometry import box

from image_search import archive
from image_search.config import SearchSettings
from image_search.grid import Grid
from image_search.stats import measure, survey

AOI = box(300_000, 796_000, 304_000, 800_000)


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(archive, "wait_random_exponential", lambda **k: lambda s: 0)


def problems(cog, cloud, valid):
    cloud[:100, :100] = 1  # A1: cloud
    cloud[:100, 100:110] = 2  # B1: 10% shadow
    cog[:, :100, 200:300] = 400  # C1: bright in every band, missed by the mask
    cog[:, :100, 399] = 0  # D1: one column missing
    valid[:100, 399] = 0


def test_each_problem_fails_its_own_cell(make_image):
    settings = SearchSettings(cell_size_m=1000)
    stats = measure(make_image(edit=problems), Grid(AOI, 1000), settings)
    assert stats.cloud[0, 0] == 100
    assert stats.shadow[0, 1] == 10
    assert stats.bright[0, 2] == 100
    assert stats.valid[0, 3] == 99
    expected = np.ones((4, 4), dtype=bool)
    expected[0] = False
    assert (stats.passes(settings) == expected).all()


def test_bright_snow_passes_but_cloud_as_bright_does_not(make_image):
    def edit(cog, cloud, valid):
        cog[:8, :100, :200] = 700
        cog[8, :100, :100] = 100  # A1: dark in SWIR, so snow
        cog[8, :100, 100:200] = 500  # B1: bright in SWIR, so cloud

    settings = SearchSettings(cell_size_m=1000)
    stats = measure(make_image(edit=edit), Grid(AOI, 1000), settings)
    assert (stats.snow[0, :2].tolist(), stats.bright[0, :2].tolist()) == (
        [100, 0],
        [0, 100],
    )
    assert stats.passes(settings)[0].tolist() == [True, False, True, True]


def test_smaller_cells_lose_less_clear_ground(make_image):
    image = make_image(edit=problems)
    passed = {}
    for size in (250, 500, 1000):
        settings = SearchSettings(cell_size_m=size)
        stats = measure(image, Grid(AOI, size), settings)
        passed[size] = stats.passes(settings).mean()
    assert passed[250] > passed[500] > passed[1000]


def test_no_data_is_not_clear(make_image):
    """The cloud mask is 0 both for clear and for outside the image."""

    def empty(cog, cloud, valid):
        cog[:] = 0
        valid[:] = 0

    settings = SearchSettings(cell_size_m=1000)
    stats = measure(make_image(edit=empty), Grid(AOI, 1000), settings)
    assert not stats.passes(settings).any()


def test_cells_outside_the_image_fail(make_image):
    settings = SearchSettings(cell_size_m=1000)
    grid = Grid(box(299_000, 796_000, 306_000, 801_000), 1000)
    passed = measure(make_image(), grid, settings).passes_on(grid, settings)
    assert passed.shape == (5, 7)
    assert passed.sum() == 16 and passed[1:, 1:5].all()


def test_unreadable_image_is_reported(make_image):
    good = make_image("good")
    bad = replace(good, id="bad", cloud="/does/not/exist.tif")
    result = survey([good, bad], Grid(AOI, 1000), SearchSettings(cell_size_m=1000))
    assert [s.image.id for s in result.stats] == ["good"]
    assert list(result.failed) == ["bad"]


def test_an_unreadable_reference_is_kept_apart(make_image):
    """It only weakens the haze evidence, so the gaps are still real."""
    good = make_image("good")
    ref = replace(make_image("ref", day=30), cloud="/does/not/exist.tif")
    grid, settings = Grid(AOI, 1000), SearchSettings(cell_size_m=1000)
    result = survey([good], grid, settings, references=[ref])
    assert not result.failed and list(result.failed_references) == ["ref"]
