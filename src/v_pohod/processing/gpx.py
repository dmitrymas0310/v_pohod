from __future__ import annotations

import math
from xml.etree.ElementTree import ParseError, tostring

import gpxpy
from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException
from gpxpy.gpx import GPXException

from v_pohod.processing.errors import ProcessingError
from v_pohod.processing.kml import ParsedKML
from v_pohod.processing.schemas import Point

GPX_NAMESPACES = {"http://www.topografix.com/GPX/1/0", "http://www.topografix.com/GPX/1/1"}


def parse_gpx(content, config):
    if not content or len(content) > config.max_file_bytes:
        raise ProcessingError("INVALID_GPX", "Пустой GPX или превышен размер файла.")
    try:
        root = ElementTree.fromstring(
            content, forbid_dtd=True, forbid_entities=True, forbid_external=True
        )
    except (ParseError, DefusedXmlException, ValueError) as exc:
        raise ProcessingError("INVALID_GPX", "Некорректный или небезопасный XML GPX.") from exc
    namespace = root.tag[1:].split("}")[0] if root.tag.startswith("{") else ""
    if root.tag not in {"gpx", *("{" + ns + "}gpx" for ns in GPX_NAMESPACES)} or root.get(
        "version"
    ) not in ("1.0", "1.1"):
        raise ProcessingError("INVALID_GPX", "Ожидается GPX версии 1.0 или 1.1.")
    # Feed only the safely parsed tree to gpxpy, normalizing core namespaces.
    for element in root.iter():
        if namespace and element.tag.startswith("{" + namespace + "}"):
            element.tag = element.tag[len(namespace) + 2 :]
    if sum(e.tag in ("trkpt", "rtept", "wpt") for e in root.iter()) > config.max_geometry_points:
        raise ProcessingError("INVALID_COORDINATES", "Превышено допустимое число точек GPX.")
    try:
        gpx = gpxpy.parse(tostring(root, encoding="unicode"))
    except (GPXException, ValueError, TypeError, OverflowError) as exc:
        raise ProcessingError("INVALID_GPX", "Не удалось прочитать данные GPX.") from exc
    if len(gpx.tracks) == 1 and not gpx.routes and len(gpx.tracks[0].segments) == 1:
        points = gpx.tracks[0].segments[0].points
        name = gpx.tracks[0].name or gpx.name or ""
    elif len(gpx.routes) == 1 and not gpx.tracks:
        points = gpx.routes[0].points
        name = gpx.routes[0].name or gpx.name or ""
    else:
        raise ProcessingError(
            "UNSUPPORTED_GEOMETRY",
            "В GPX нужен один трек с одним сегментом или один маршрут. Раздельные сегменты не соединяются автоматически.",
        )
    output = []
    for point in points:
        lat, lon, altitude = point.latitude, point.longitude, point.elevation
        if (
            lat is None
            or lon is None
            or not math.isfinite(lat)
            or not math.isfinite(lon)
            or not -90 <= lat <= 90
            or not -180 <= lon <= 180
            or (altitude is not None and not math.isfinite(altitude))
        ):
            raise ProcessingError("INVALID_COORDINATES", "Некорректные координаты или высота GPX.")
        output.append(Point(lat=lat, lon=lon, altitude=altitude))
    if len({(p.lat, p.lon) for p in output}) < 2:
        raise ProcessingError("INSUFFICIENT_POINTS", "Нужны минимум две различные точки GPX.")
    return ParsedKML(name=name.strip(), points=output, altitude_mode="absolute")
