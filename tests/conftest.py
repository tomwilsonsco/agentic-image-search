from datetime import date

import numpy as np
import pytest
import rasterio
from pydantic_ai import models
from rasterio.transform import from_origin

from image_search.archive import S2Image

# Unit tests must never call an LLM.
models.ALLOW_MODEL_REQUESTS = False

LEFT, TOP = 300_000, 800_000


def write_tif(path, data):
    data = np.atleast_3d(data) if data.ndim == 2 else data
    if data.shape[2] == 1:
        data = data.transpose(2, 0, 1)
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        dtype=data.dtype,
        count=data.shape[0],
        height=data.shape[1],
        width=data.shape[2],
        crs="EPSG:27700",
        transform=from_origin(LEFT, TOP, 10, 10),
    ) as dst:
        dst.write(data)
    return str(path)


@pytest.fixture
def make_image(tmp_path):
    """Write a 4 x 4 km image. `value` sets band b to value + b.

    There are 9 bands, the last being SWIR1.
    """

    def make(name="a", value=50, day=1, edit=None):
        cog = np.stack([np.full((400, 400), value + b, "uint16") for b in range(1, 10)])
        cloud = np.zeros((400, 400), "uint8")
        valid = np.ones((400, 400), "uint8")
        if edit:
            edit(cog, cloud, valid)
        return S2Image(
            id=name,
            date=date(2023, 5, day),
            tile="T30VVJ",
            cog=write_tif(tmp_path / f"{name}_cog.tif", cog),
            cloud=write_tif(tmp_path / f"{name}_cloud.tif", cloud),
            valid=write_tif(tmp_path / f"{name}_valid.tif", valid),
        )

    return make
