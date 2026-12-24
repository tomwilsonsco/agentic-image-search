from dataclasses import replace

import numpy as np
import pytest
import rasterio
from shapely.geometry import box

from image_search import archive, mosaic
from image_search.grid import CellWindow, Grid
from image_search.preview import render

AOI = box(300_000, 796_000, 304_000, 799_950)


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(archive, "wait_random_exponential", lambda **k: lambda s: 0)


@pytest.mark.parametrize("block_m", [1000, 3000, 10_000])
def test_mosaic_takes_each_cell_from_its_image(
    make_image, tmp_path, monkeypatch, block_m
):
    monkeypatch.setattr(mosaic, "_BLOCK_M", block_m)
    images = [make_image("a", 50), make_image("b", 90)]
    choice = np.zeros((4, 4), dtype=int)
    choice[2, 1] = 1
    choice[3, 3] = mosaic.GAP
    path = mosaic.write_mosaic(tmp_path / "m.tif", Grid(AOI, 1000), images, choice)
    with rasterio.open(path) as src:
        data = src.read()
        assert src.tags(ns="IMAGE_STRUCTURE")["LAYOUT"] == "COG"
        assert src.crs.to_epsg() == 27700
        assert src.bounds[:2] == (300_000, 796_000)
    # Red, green and blue are file bands 3, 2 and 1.
    assert data[:, 150, 50].tolist() == [53, 52, 51]
    assert (data[:, 200:300, 100:200] == np.array([93, 92, 91])[:, None, None]).all()
    assert (data[:, 300:, 300:] == 0).all()
    # The search area starts 50 m below the top of the grid.
    assert (data[:, :5] == 0).all() and (data[:, 5] != 0).all()


def test_mosaic_raises_when_an_image_cannot_be_read(make_image, tmp_path):
    bad = replace(make_image(), cog="/does/not/exist.tif")
    with pytest.raises(rasterio.errors.RasterioError):
        mosaic.write_mosaic(
            tmp_path / "m.tif", Grid(AOI, 1000), [bad], np.zeros((4, 4), dtype=int)
        )
    assert not (tmp_path / "m.tif").exists()


def test_preview_merges_tiles_and_marks_what_none_covers(make_image):
    """The second tile fills the left half; the grid's last column is outside both."""

    def left_missing(cog, cloud, valid):
        cog[:, :, :200] = 0

    tiles = [make_image("a", 50, edit=left_missing).cog, make_image("b", 100).cog]
    grid = Grid(box(300_000, 796_000, 305_000, 800_000), 1000)
    img = render(tiles, grid, window=CellWindow(1, 3, 0, 5), max_px=250)
    middle = [img.getpixel((36 + 50 * c + 25, 36 + 25)) for c in range(5)]
    assert middle[0] == middle[1] == (175, 173, 172)
    assert middle[2] == middle[3] == (90, 88, 87)
    assert middle[4] == (255, 0, 255)


def test_snow_style_shows_snow_as_cyan_and_cloud_as_white(make_image):
    def edit(cog, cloud, valid):
        cog[:] = 900
        cog[8, :, :200] = 0

    grid = Grid(AOI, 1000)
    img = render(make_image(edit=edit).cog, grid, style="snow", max_px=200)
    assert img.getpixel((36 + 25, 36 + 25)) == (0, 255, 255)
    assert img.getpixel((36 + 125, 36 + 25)) == (255, 255, 255)


def test_preview_size_and_colours(make_image):
    failed = np.zeros((4, 4), dtype=bool)
    img = render(make_image().cog, Grid(AOI, 1000), failed=failed, max_px=200)
    assert img.size == (236, 236)
    # Middle of a cell: 53, 52, 51 stretched from 0-150 to 0-255.
    assert img.getpixel((36 + 25, 36 + 25)) == (90, 88, 87)
