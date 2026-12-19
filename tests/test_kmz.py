import stat
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import pytest

from v_pohod.processing.archive import parse_track
from v_pohod.processing.errors import ProcessingError

pytest_plugins = ("test_processing_api",)


def kmz(entries):
    stream = BytesIO()
    with ZipFile(stream, "w", compression=ZIP_DEFLATED) as archive:
        for name, data in entries:
            archive.writestr(name, data)
    return stream.getvalue()


def test_kmz_api_roundtrip(client, kml_bytes):
    content = kmz([("doc.kml", kml_bytes), ("images/icon.png", b"image")])
    response = client.post("/api/v1/routes/import", files={"file": ("track.kmz", content)})
    assert response.status_code == 202
    prefix = "/api/v1/routes/" + response.json()["routeId"]
    profile = client.get(prefix + "/profile").json()
    assert profile["source"]["format"] == "KMZ"
    assert profile["source"]["archiveEntry"] == "doc.kml"
    assert profile["processing"]["status"] == "READY"
    source = client.get(prefix + "/source")
    assert source.content == content
    assert source.headers["content-type"] == "application/vnd.google-earth.kmz"
    assert source.headers["content-disposition"].endswith('.kmz"')
    assert client.post(prefix + "/reprocess").status_code == 202
    assert client.get(prefix + "/source").content == content
    assert ".kml,.kmz" in client.get("/tracks").text


def test_real_kmz(client):
    content = Path(__file__).with_name("fixtures").joinpath("abramovshchina.kmz").read_bytes()
    response = client.post("/api/v1/routes/import", files={"file": ("abramovshchina.kmz", content)})
    assert response.status_code == 202
    prefix = "/api/v1/routes/" + response.json()["routeId"]
    profile = client.get(prefix + "/profile").json()
    assert profile["geometry"]["originalPointCount"] == 63
    assert profile["metrics"]["distance2dM"] > 0
    assert profile["processing"]["status"] == "READY"
    assert client.get(prefix + "/source").content == content


@pytest.mark.parametrize(
    "entries",
    [
        [],
        [("a.kml", b"x"), ("b.kml", b"x")],
        [("../doc.kml", b"x")],
        [("/doc.kml", b"x")],
        [("a\\doc.kml", b"x")],
    ],
)
def test_invalid_archives(config, entries):
    with pytest.raises(ProcessingError) as error:
        parse_track(kmz(entries), config)
    assert error.value.code == "INVALID_KMZ"


def test_size_and_symlink(config, kml_bytes):
    config.max_file_bytes = 1024
    with pytest.raises(ProcessingError):
        parse_track(kmz([("doc.kml", b"a" * 1025)]), config)
    entry = ZipInfo("doc.kml")
    entry.create_system = 3
    entry.external_attr = (stat.S_IFLNK | 0o777) << 16
    with pytest.raises(ProcessingError):
        parse_track(kmz([(entry, b"target")]), config)


def test_selection_and_corrupt_kmz(config, kml_bytes):
    parsed, kind, entry = parse_track(kmz([("folder/track.kml", kml_bytes)]), config)
    assert kind == "KMZ" and entry == "folder/track.kml"
    assert parsed.points
    parsed, _, entry = parse_track(kmz([("doc.kml", kml_bytes), ("other.kml", b"bad")]), config)
    assert entry == "doc.kml"
    with pytest.raises(ProcessingError) as error:
        parse_track(b"broken", config, "broken.kmz")
    assert error.value.code == "INVALID_KMZ"


