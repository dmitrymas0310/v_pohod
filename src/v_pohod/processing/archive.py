from __future__ import annotations

import stat
from io import BytesIO
from pathlib import PurePosixPath
from xml.etree.ElementTree import ParseError
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile
from zlib import error as ZlibError

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException

from v_pohod.processing.errors import ProcessingError
from v_pohod.processing.gpx import parse_gpx
from v_pohod.processing.kml import parse_kml


def parse_track(content, config, filename=None):
    is_kmz = content.startswith(b"PK") or bool(filename and filename.lower().endswith(".kmz"))
    if not is_kmz:
        if filename and filename.lower().endswith(".gpx"):
            return parse_gpx(content, config), "GPX", None
        if content and len(content) <= config.max_file_bytes:
            try:
                root = ElementTree.fromstring(
                    content, forbid_dtd=True, forbid_entities=True, forbid_external=True
                )
                if root.tag == "gpx" or root.tag.endswith("}gpx"):
                    return parse_gpx(content, config), "GPX", None
            except (ParseError, DefusedXmlException, ValueError):
                pass
        return parse_kml(content, config), "KML", None
    if not content or len(content) > config.max_file_bytes:
        raise ProcessingError("INVALID_KMZ", "Пустой KMZ или превышен размер файла.")
    try:
        with ZipFile(BytesIO(content)) as archive:
            entries = archive.infolist()
            if len(entries) > 256 or sum(e.file_size for e in entries) > 20 * 1024 * 1024:
                raise ProcessingError("INVALID_KMZ", "Превышены ограничения размера KMZ.")
            names = set()
            for entry in entries:
                path = PurePosixPath(entry.filename)
                if (
                    path.is_absolute()
                    or ".." in path.parts
                    or "\\" in entry.filename
                    or ":" in entry.filename
                    or entry.filename in names
                    or stat.S_ISLNK(entry.external_attr >> 16)
                    or entry.flag_bits & 1
                    or entry.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
                ):
                    raise ProcessingError(
                        "INVALID_KMZ", "Небезопасная или неподдерживаемая структура KMZ."
                    )
                names.add(entry.filename)
            candidates = [
                e for e in entries if not e.is_dir() and e.filename.lower().endswith(".kml")
            ]
            primary = [e for e in candidates if e.filename.lower() == "doc.kml"]
            if len(primary) == 1:
                selected = primary[0]
            elif len(candidates) == 1:
                selected = candidates[0]
            else:
                raise ProcessingError(
                    "INVALID_KMZ", "В KMZ нужен doc.kml или единственный KML-файл."
                )
            if selected.file_size > config.max_file_bytes:
                raise ProcessingError("INVALID_KMZ", "Распакованный KML превышает лимит размера.")
            # Never extract archive paths to disk or load referenced images/links.
            with archive.open(selected) as stream:
                kml = stream.read(config.max_file_bytes + 1)
            if len(kml) > config.max_file_bytes:
                raise ProcessingError("INVALID_KMZ", "Распакованный KML превышает лимит размера.")
            return parse_kml(kml, config), "KMZ", selected.filename
    except (
        BadZipFile,
        RuntimeError,
        NotImplementedError,
        OSError,
        EOFError,
        ValueError,
        ZlibError,
    ) as exc:
        raise ProcessingError(
            "INVALID_KMZ", "Повреждённый или неподдерживаемый KMZ-архив."
        ) from exc
