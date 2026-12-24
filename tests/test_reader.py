import numpy as np
import pytest
from rasterio.enums import Resampling

from image_search import archive, reader
from image_search.reader import ImageReader

BANDS = (3, 2, 1, 9)


@pytest.fixture
def image(make_image, monkeypatch):
    """An image with a different value everywhere, and a list of the reads of it."""

    def edit(cog, cloud, valid):
        noise = np.random.default_rng(0).integers(1, 1000, cog.shape)
        cog[:] = noise
        cog[:, :30, :30] = 0

    href, reads = make_image(edit=edit).cog, []
    original = archive.read

    def counted(*args):
        reads.append(args)
        return original(*args)

    monkeypatch.setattr(reader.archive, "read", counted)
    monkeypatch.setattr(reader, "BLOCK", 64)
    return href, reads, original


@pytest.mark.parametrize("res", [10, 12.5, 15, 25, 50])
def test_same_pixels_as_reading_the_file(image, res):
    href, _, original = image
    left, _, _, top = archive.image_bounds(href)
    bounds = left + 500, top - 2000, left + 2000, top - 500
    got = ImageReader(BANDS).read(href, bounds, res, (3, 2, 1))
    want = original(href, bounds, res, (3, 2, 1), Resampling.average)
    assert got.shape == want.shape
    assert np.abs(got.astype(int) - want.astype(int)).max() <= 1


def test_blocks_at_the_edge_of_an_image(image):
    href, _, original = image
    bounds = archive.image_bounds(href)
    got = ImageReader(BANDS).read(href, bounds, 10, (1,))
    np.testing.assert_array_equal(got, original(href, bounds, 10, (1,)))


def test_an_area_is_only_read_once(image):
    href, reads, _ = image
    left, _, _, top = archive.image_bounds(href)
    bounds = left, top - 1000, left + 1000, top
    cached = ImageReader(BANDS)
    cached.read(href, bounds, 10, (3, 2, 1))
    count = len(reads)
    assert count == 4
    # Part of it, at another scale, and other bands.
    cached.read(href, (left + 100, top - 900, left + 900, top - 100), 16, (9, 2, 1))
    assert len(reads) == count


def test_a_failed_read_is_not_remembered(image, monkeypatch):
    href, _, _ = image
    left, _, _, top = archive.image_bounds(href)
    bounds = left, top - 500, left + 500, top
    cached, good = ImageReader(BANDS), reader.archive.read

    def broken(*args):
        raise OSError("CEDA is down")

    monkeypatch.setattr(reader.archive, "read", broken)
    with pytest.raises(OSError):
        cached.read(href, bounds, 10, (1,))
    monkeypatch.setattr(reader.archive, "read", good)
    assert cached.read(href, bounds, 10, (1,)).any()


def test_old_blocks_are_dropped(image):
    href, _, _ = image
    cached = ImageReader(BANDS, max_mb=0.1)
    assert cached.read(href, archive.image_bounds(href), 10, (1,)).any()
    assert sum(f.result().nbytes for f in cached._parts.values()) <= 100_000
