from datetime import date

import pytest
from shapely.geometry import box

from image_search.archive import find_images
from image_search.config import SearchSettings
from image_search.grid import Grid
from image_search.stats import survey

pytestmark = pytest.mark.integration


def test_known_clear_date_in_the_cairngorms():
    aoi = box(295_000, 785_000, 305_000, 795_000)
    settings = SearchSettings()
    grid = Grid(aoi, settings.cell_size_m)
    images = find_images(aoi, date(2023, 5, 29), date(2023, 6, 1))
    assert [i.date for i in images] == [date(2023, 5, 30), date(2023, 6, 1)]
    result = survey(images, grid, settings)
    assert not result.failed
    clear, cloudy = (s.passes_on(grid, settings).mean() for s in result.stats)
    assert clear > 0.99 > cloudy
