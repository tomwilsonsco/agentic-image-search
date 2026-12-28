import http.server
import threading
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
import rasterio
from pystac import Asset, Item
from pystac_client.exceptions import APIError
from shapely.geometry import box, mapping

from image_search import archive


class Client:
    def __init__(self, items):
        self._items = items

    def search(self, **kwargs):
        return self

    def items(self):
        return self._items


def item(day, footprint, assets=("cog", "cloud", "valid_pixels")):
    name = f"S2A_202305{day:02d}_latn572lonw0037_T30VVJ_ORB123"
    out = Item(name, mapping(footprint), footprint.bounds, date_time(day), {})
    for key in assets:
        out.add_asset(key, Asset(f"https://example.org/{name}_osgb_{key}.tif"))
    out.properties["datetime"] = f"2023-05-{day:02d}T11:00:00Z"
    return out


def date_time(day):
    return datetime(2023, 5, day, 11, tzinfo=UTC)


def test_find_images_sorts_and_drops_footprints_outside_the_area():
    near, far = box(-5, 56, -3, 58), box(-5, 50, -3, 51)
    items = [item(9, near), item(2, near), item(3, far), item(4, near, ("cog",))]
    aoi = box(285_000, 775_000, 315_000, 805_000)
    found = archive.find_images(aoi, date(2023, 5, 1), date(2023, 5, 31), Client(items))
    assert [i.date.day for i in found] == [2, 9]
    assert found[0].tile == "T30VVJ"


def test_references_are_outside_the_dates_and_not_cloudy():
    footprint = box(-5, 56, -3, 58)
    items = {day: item(day, footprint) for day in (2, 5, 10, 20)}
    for day, cloud in {2: 10, 5: 90, 10: 0, 20: 30}.items():
        items[day].properties["eo:cloud_cover"] = cloud

    class Dated(Client):
        def search(self, **kwargs):
            first, last = (d[:10] for d in kwargs["datetime"].split("/"))
            return Client(
                [i for i in self._items if first <= str(i.datetime.date()) <= last]
            )

    found = archive.find_references(
        box(285_000, 775_000, 315_000, 805_000),
        date(2023, 5, 8),
        date(2023, 5, 12),
        Dated(list(items.values())),
    )
    assert [i.date.day for i in found] == [2, 20]


def test_find_images_rejects_reversed_dates():
    with pytest.raises(ValueError):
        archive.find_images(
            box(0, 0, 1, 1), date(2023, 6, 1), date(2023, 5, 1), Client([])
        )


@pytest.fixture
def flaky_server(make_image):
    """Serve an image, answering the first `state["fail"]` requests with 404."""
    body = Path(make_image().cog).read_bytes()
    state = {"fail": 0, "requests": 0}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_HEAD(self):
            self.reply(send=False)

        def do_GET(self):
            self.reply(send=True)

        def reply(self, send):
            state["requests"] += 1
            if state["fail"] > 0:
                state["fail"] -= 1
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            start, stop = 0, len(body)
            if span := self.headers.get("Range"):
                first, last = span.removeprefix("bytes=").split("-")
                start, stop = int(first), min(int(last) + 1, len(body))
                self.send_response(206)
                self.send_header(
                    "Content-Range", f"bytes {start}-{stop - 1}/{len(body)}"
                )
            else:
                self.send_response(200)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(stop - start))
            self.end_headers()
            if send:
                self.wfile.write(body[start:stop])

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/image.tif", state
    server.shutdown()
    server.server_close()


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(archive, "wait_random_exponential", lambda **k: lambda s: 0)


def test_a_failed_open_is_retried_and_not_remembered(flaky_server):
    url, state = flaky_server
    state["fail"] = 1
    data = archive.read(url, (300_000, 799_000, 301_000, 800_000), 10)
    assert (data == 51).all()


def test_a_read_that_keeps_failing_raises(flaky_server):
    url, state = flaky_server
    state["fail"] = 10_000
    with pytest.raises(rasterio.errors.RasterioError):
        archive.image_bounds(url)


@pytest.mark.parametrize("status, attempts", [(None, 3), (503, 3), (400, 1)])
def test_search_is_repeated_after_a_temporary_error(monkeypatch, status, attempts):
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda seconds: None)
    calls = []

    class Flaky(Client):
        def items(self):
            calls.append(1)
            if len(calls) < 3:
                error = APIError("Connection aborted.")
                if status:
                    error.status_code = status
                raise error
            return super().items()

    client = Flaky([item(2, box(-5, 56, -3, 58))])
    args = box(285_000, 775_000, 315_000, 805_000), date(2023, 5, 1), date(2023, 5, 9)
    if status == 400:
        with pytest.raises(APIError):
            archive.find_images(*args, client)
    else:
        assert len(archive.find_images(*args, client)) == 1
    assert len(calls) == attempts
