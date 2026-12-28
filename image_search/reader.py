"""Keeps recently read parts of images in memory, for looking at them again."""

import threading
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from rasterio.enums import Resampling
from rasterio.transform import from_origin
from rasterio.warp import reproject

from image_search import archive
from image_search.config import CRS, PIXEL_M

# The size of the blocks inside the files, so that no read fetches part of one.
BLOCK = 512

# Shared by every search in the process, as CEDA limits the request rate.
_POOL = ThreadPoolExecutor(4, thread_name_prefix="ceda")


class ImageReader:
    """`read` works like `archive.read`, but fetches each part of an image once.

    `bands` are the only ones that can be read. They are fetched together, which costs
    nothing extra as the files store all bands of a block together. The least recently
    used parts are dropped beyond `max_mb`.
    """

    def __init__(self, bands, max_mb=400):
        self.bands = tuple(sorted(bands))
        self.max_bytes = max_mb * 1e6
        self._parts = OrderedDict()
        self._bounds = {}
        self._lock = threading.Lock()

    def image_bounds(self, href):
        if href not in self._bounds:
            self._bounds[href] = archive.image_bounds(href)
        return self._bounds[href]

    def read(self, href, bounds, res, bands, resampling=Resampling.average):
        index = [self.bands.index(b) for b in bands]
        if res >= 2 * PIXEL_M:
            # An overview is enough, which is a small read.
            key = href, tuple(bounds), res
            return self._get({key: lambda: self._fetch(href, bounds, res)})[key][index]
        data = self._native(href, bounds)[index]
        if res == PIXEL_M:
            return data
        left, bottom, right, top = bounds
        size = round((top - bottom) / res), round((right - left) / res)
        out = np.zeros((len(bands), *size), dtype=data.dtype)
        reproject(
            data,
            out,
            src_transform=from_origin(left, top, PIXEL_M, PIXEL_M),
            dst_transform=from_origin(left, top, res, res),
            src_crs=CRS,
            dst_crs=CRS,
            src_nodata=0,
            dst_nodata=0,
            resampling=resampling,
        )
        return out

    def _fetch(self, href, bounds, res):
        return archive.read(href, bounds, res, self.bands, Resampling.average)

    def _native(self, href, bounds):
        """All bands at full resolution, put together from blocks."""
        image = self.image_bounds(href)
        height = round((image[3] - image[1]) / PIXEL_M)
        width = round((image[2] - image[0]) / PIXEL_M)
        col0, col1 = (round((x - image[0]) / PIXEL_M) for x in (bounds[0], bounds[2]))
        row0, row1 = (round((image[3] - y) / PIXEL_M) for y in (bounds[3], bounds[1]))

        def block(r, c):
            def fetch():
                top, left = r * BLOCK, c * BLOCK
                bottom, right = min(top + BLOCK, height), min(left + BLOCK, width)
                box = (
                    image[0] + left * PIXEL_M,
                    image[3] - bottom * PIXEL_M,
                    image[0] + right * PIXEL_M,
                    image[3] - top * PIXEL_M,
                )
                return self._fetch(href, box, PIXEL_M)

            return fetch

        wanted = {
            (href, r, c): block(r, c)
            for r in range(row0 // BLOCK, (row1 - 1) // BLOCK + 1)
            for c in range(col0 // BLOCK, (col1 - 1) // BLOCK + 1)
        }
        out = np.zeros((len(self.bands), row1 - row0, col1 - col0), dtype="uint16")
        for (_, r, c), data in self._get(wanted).items():
            top, left = r * BLOCK, c * BLOCK
            r0, r1 = max(row0, top), min(row1, top + data.shape[1])
            c0, c1 = max(col0, left), min(col1, left + data.shape[2])
            out[:, r0 - row0 : r1 - row0, c0 - col0 : c1 - col0] = data[
                :, r0 - top : r1 - top, c0 - left : c1 - left
            ]
        return out

    def _get(self, wanted):
        """Results by key. `wanted` maps each key to a function that fetches it."""
        with self._lock:
            futures = {}
            for key, fetch in wanted.items():
                if key not in self._parts:
                    # Another thread that wants it waits for the same read.
                    self._parts[key] = _POOL.submit(fetch)
                self._parts.move_to_end(key)
                futures[key] = self._parts[key]
        try:
            return {key: future.result() for key, future in futures.items()}
        except Exception:
            # Don't remember a failed read, as it may work next time.
            with self._lock:
                for key, future in futures.items():
                    if future.done() and future.exception():
                        self._parts.pop(key, None)
            raise
        finally:
            self._drop_oldest()

    def _drop_oldest(self):
        with self._lock:
            done = {
                key: future.result().nbytes
                for key, future in self._parts.items()
                if future.done() and not future.exception()
            }
            size = sum(done.values())
            for key, nbytes in done.items():
                if size <= self.max_bytes:
                    break
                del self._parts[key]
                size -= nbytes
