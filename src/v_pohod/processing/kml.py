from __future__ import annotations

import math
from dataclasses import dataclass
from xml.etree.ElementTree import ParseError

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException

from v_pohod.processing.config import ProcessingSettings
from v_pohod.processing.errors import ProcessingError
from v_pohod.processing.schemas import Point

NS = "{http://www.opengis.net/kml/2.2}"


@dataclass
class ParsedKML:
    name: str
    points: list[Point]
    altitude_mode: str


def parse_kml(content: bytes, config: ProcessingSettings) -> ParsedKML:
    if not content or len(content) > config.max_file_bytes:
        raise ProcessingError("INVALID_KML", "Пустой KML или превышен размер файла.")
    try:
        root = ElementTree.fromstring(
            content, forbid_dtd=True, forbid_entities=True, forbid_external=True
        )
    except (ParseError, DefusedXmlException, ValueError) as exc:
        raise ProcessingError("INVALID_KML", "Некорректный или небезопасный XML.") from exc
    if root.tag != NS + "kml":
        raise ProcessingError("INVALID_KML", "Ожидается KML 2.2 с namespace OGC.")
    lines = list(root.iter(NS + "LineString"))
    if len(lines) != 1:
        raise ProcessingError("UNSUPPORTED_GEOMETRY", "Нужен ровно один LineString.")
    line = lines[0]
    coordinates = line.find(NS + "coordinates")
    if coordinates is None or not coordinates.text or not coordinates.text.strip():
        raise ProcessingError("INSUFFICIENT_POINTS", "Геометрия маршрута пуста.")
    tokens = coordinates.text.split()
    if len(tokens) > config.max_geometry_points:
        raise ProcessingError("INVALID_COORDINATES", "Превышено допустимое число точек.")
    points = []
    for token in tokens:
        try:
            values = [float(value) for value in token.split(",")]
            if len(values) not in (2, 3) or not all(math.isfinite(v) for v in values):
                raise ValueError
            lon, lat = values[:2]
            if not -180 <= lon <= 180 or not -90 <= lat <= 90:
                raise ValueError
        except ValueError as exc:
            raise ProcessingError("INVALID_COORDINATES", "Некорректные координаты KML.") from exc
        points.append(Point(lon=lon, lat=lat, altitude=values[2] if len(values) == 3 else None))
    if len({(p.lon, p.lat) for p in points}) < 2:
        raise ProcessingError("INSUFFICIENT_POINTS", "Нужны минимум две различные точки.")
    name = root.find(".//" + NS + "Document/" + NS + "name")
    mode = line.find(NS + "altitudeMode")
    return ParsedKML(
        name=(name.text or "").strip() if name is not None else "",
        points=points,
        altitude_mode=(mode.text or "clampToGround").strip()
        if mode is not None
        else "clampToGround",
    )
