"""Find images in the CEDA archive and read windows of them."""

import logging
from dataclasses import dataclass
from datetime import date, timedelta

import geopandas as gpd
import rasterio
from ceda_stac.client import (
    S2_ARD_COLLECTION,
    S2_CLOUD_ASSET,
    S2_COG_ASSET,
    S2_VALID_PIXELS_ASSET,
    extract_date_from_item,
    extract_tile_from_item_id,
    format_datetime_range,
    get_stac_client,
    is_gb_osgb_item,
)
from pystac_client.exceptions import APIError
from rasterio.enums import Resampling
from rasterio.errors import RasterioError
from rasterio.windows import from_bounds
from shapely.geometry import shape
from tenacity import (
    Retrying,
    before_sleep_log,
    retry_if_exception,
    stop_after_attempt,
    wait_random_exponential,
)

from image_search.config import CRS

logger = logging.getLogger(__name__)

_GDAL_ENV = {
    "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
    "GDAL_HTTP_MERGE_CONSECUTIVE_RANGES": "YES",
    "GDAL_HTTP_CONNECTTIMEOUT": "10",
    "GDAL_HTTP_TIMEOUT": "60",
    # CEDA limits the request rate (HTTP 429). GDAL waits and repeats the request.
    "GDAL_HTTP_MAX_RETRY": "4",
    "GDAL_HTTP_RETRY_DELAY": "1",
}


@dataclass(frozen=True)
class S2Image:
    id: str
    date: date
    tile: str | None
    cog: str
    cloud: str
    valid: str
    # Percentage for the whole tile, from its metadata.
    tile_cloud: float | None = None


def find_images(aoi, start, end, client=None, skipped=None):
    """Images whose footprint overlaps `aoi` (EPSG:27700), oldest first.

    Nothing is filtered on cloud, as a cloudy image can have clear cells. Images
    that can't be used are added to the dict `skipped`, if given, with the reason.
    """
    if end < start:
        raise ValueError("The end date is before the start date")
    client = client or get_stac_client()
    bbox = gpd.GeoSeries([aoi], crs=CRS).to_crs(4326).total_bounds
    search = client.search(
        collections=[S2_ARD_COLLECTION],
        bbox=[float(v) for v in bbox],
        datetime=format_datetime_range(start.isoformat(), end.isoformat()),
    )
    items = _retrying(_is_temporary)(lambda: list(search.items()))

    images = []
    for item in items:
        if not is_gb_osgb_item(item):
            # South-west Scotland has a second copy of each image in the Irish grid.
            logger.debug("Skipped %s: not in British National Grid", item.id)
            continue
        footprint = gpd.GeoSeries([shape(item.geometry)], crs=4326).to_crs(CRS).iloc[0]
        if not footprint.intersects(aoi):
            continue
        needed = (S2_COG_ASSET, S2_CLOUD_ASSET, S2_VALID_PIXELS_ASSET)
        missing = [key for key in needed if key not in item.assets]
        if missing:
            logger.warning("Skipped %s: no %s", item.id, ", ".join(missing))
            if skipped is not None:
                skipped[item.id] = f"no {', '.join(missing)}"
            continue
        images.append(
            S2Image(
                id=item.id,
                date=date.fromisoformat(extract_date_from_item(item)),
                tile=extract_tile_from_item_id(item.id),
                cog=item.assets[S2_COG_ASSET].href,
                cloud=item.assets[S2_CLOUD_ASSET].href,
                valid=item.assets[S2_VALID_PIXELS_ASSET].href,
                tile_cloud=item.properties.get("eo:cloud_cover"),
            )
        )
    return sorted(images, key=lambda i: (i.date, i.id))


def find_references(aoi, start, end, client=None, days=60, per_tile=3, max_cloud=40):
    """Clearer images from just outside the dates, to compare haze with.

    They must never be used in a result, as the user didn't ask for those dates.
    """
    client = client or get_stac_client()
    margin = timedelta(days=days)
    around = [
        *find_images(aoi, start - margin, start - timedelta(days=1), client),
        *find_images(aoi, end + timedelta(days=1), end + margin, client),
    ]
    middle = start + (end - start) / 2
    around.sort(key=lambda i: (abs(i.date - middle), i.id))
    kept = {}
    for image in around:
        if image.tile_cloud is not None and image.tile_cloud <= max_cloud:
            kept.setdefault(image.tile, []).append(image)
    return [image for tile in kept.values() for image in tile[:per_tile]]


def _is_temporary(error):
    """A dropped connection (no status), too many requests, or a server error."""
    if not isinstance(error, APIError):
        return False
    # A dropped connection has no status_code attribute at all.
    status = getattr(error, "status_code", None)
    return status is None or status == 429 or status >= 500


def _retrying(should_retry):
    return Retrying(
        retry=retry_if_exception(should_retry),
        stop=stop_after_attempt(4),
        wait=wait_random_exponential(multiplier=1, max=10),
        before_sleep=before_sleep_log(logger, logging.WARNING),
        reraise=True,
    )


def _with_retries(href, action):
    """Open `href` and return `action(src)`, repeating both if a read fails.

    After the last attempt the error reaches the caller, which must report it
    and not count the image as having no coverage.
    """
    for attempt in _retrying(lambda e: isinstance(e, RasterioError)):
        with attempt:
            env = dict(_GDAL_ENV)
            if attempt.retry_state.attempt_number > 1:
                # GDAL can remember a failed open, so don't reuse what it cached.
                env["CPL_VSIL_CURL_NON_CACHED"] = f"/vsicurl/{href}"
            with rasterio.Env(**env), rasterio.open(href) as src:
                return action(src)


def image_bounds(href):
    return _with_retries(href, lambda src: tuple(src.bounds))


def read(href, bounds, res, bands=1, resampling=Resampling.nearest):
    """Read `bounds` at `res` metres. `bounds` must be inside the image."""
    left, bottom, right, top = bounds
    size = round((top - bottom) / res), round((right - left) / res)
    out_shape = size if isinstance(bands, int) else (len(bands), *size)
    return _with_retries(
        href,
        lambda src: src.read(
            bands,
            window=from_bounds(*bounds, src.transform),
            out_shape=out_shape,
            resampling=resampling,
        ),
    )
