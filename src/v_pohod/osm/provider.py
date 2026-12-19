from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime, timezone
from typing import Protocol

from shapely.geometry import LineString, Polygon, mapping
from shapely.ops import polygonize, unary_union

from v_pohod.models.osm import OSMQueryCache
from v_pohod.osm.config import OSMSettings
from v_pohod.osm.http import ExternalJSONClient
from v_pohod.osm.schemas import OSMError, OSMObject
from v_pohod.osm.spatial import search_boxes
from v_pohod.processing.schemas import Point
from v_pohod.repositories.processed_routes import utcnow


class OSMDataProvider(Protocol):
    def get_objects(self, points: list[Point]) -> tuple[list[OSMObject], list[str]]: ...


def build_query(bbox, config: OSMSettings) -> str:
    bounds = ",".join(f"{value:.7f}" for value in bbox)
    selectors = [
        'way["highway"]',
        'way["waterway"]',
        'nwr["ford"]',
        'nwr["barrier"]',
        'nwr["natural"~"^(water|wetland|scree|bare_rock)$"]',
    ]
    return (
        f"[out:json][timeout:{config.query_timeout_s}][maxsize:67108864];("
        + "".join(f"{selector}({bounds});" for selector in selectors)
        + ");out meta geom;"
    )


def normalize_objects(payload: dict, retrieved: datetime, config: OSMSettings):
    if "remark" in payload or not isinstance(payload.get("elements"), list):
        raise OSMError("OSM_INVALID_RESPONSE", "Источник вернул неполные или некорректные данные.")
    if len(payload["elements"]) > config.max_objects:
        raise OSMError("OSM_INVALID_RESPONSE", "Превышен лимит OSM-объектов.")
    objects, warnings = [], []
    for item in payload["elements"]:
        try:
            kind, osm_id = item["type"], item["id"]
            if (
                kind not in ("node", "way", "relation")
                or not isinstance(osm_id, int)
                or osm_id <= 0
            ):
                raise ValueError
            tags = item.get("tags", {})
            if not isinstance(tags, dict) or any(
                not isinstance(k, str) or not isinstance(v, str) for k, v in tags.items()
            ):
                raise ValueError

            def coordinates(geometry):
                if len(geometry) > config.max_object_points:
                    raise ValueError
                result = []
                for point in geometry:
                    lon, lat = point["lon"], point["lat"]
                    if (
                        not math.isfinite(lon)
                        or not math.isfinite(lat)
                        or not -180 <= lon <= 180
                        or not -90 <= lat <= 90
                    ):
                        raise ValueError
                    result.append((lon, lat))
                return result

            if kind == "node":
                xy = coordinates([item])[0]
                geometry = {"type": "Point", "coordinates": list(xy)}
            elif kind == "way":
                xy = coordinates(item["geometry"])
                if len(xy) < 2:
                    raise ValueError
                is_area = tags.get("area") == "yes" or tags.get("natural") in (
                    "water",
                    "wetland",
                    "scree",
                    "bare_rock",
                )
                if is_area and len(xy) >= 4 and xy[0] == xy[-1]:
                    polygon = Polygon(xy)
                    if not polygon.is_valid:
                        raise ValueError
                    geometry = mapping(polygon)
                else:
                    geometry = {"type": "LineString", "coordinates": xy}
            else:
                outer, inner = [], []
                member_points = 0
                for member in item.get("members", []):
                    if member.get("type") != "way" or not member.get("geometry"):
                        continue
                    xy = coordinates(member["geometry"])
                    member_points += len(xy)
                    if member_points > config.max_object_points:
                        raise ValueError
                    (inner if member.get("role") == "inner" else outer).append(LineString(xy))
                polygons = list(polygonize(unary_union(outer)))
                if not polygons:
                    warnings.append("UNSUPPORTED_OSM_RELATION")
                    continue
                area = unary_union(polygons)
                holes = list(polygonize(unary_union(inner))) if inner else []
                if holes:
                    area = area.difference(unary_union(holes))
                if (
                    area.is_empty
                    or not area.is_valid
                    or area.geom_type not in ("Polygon", "MultiPolygon")
                ):
                    raise ValueError
                geometry = mapping(area)
            version = item.get("timestamp") or payload.get("osm3s", {}).get("timestamp_osm_base")
            if item.get("version") is not None:
                version = f"{version or 'unknown'}:v{item['version']}"
            objects.append(
                OSMObject(
                    osm_id=osm_id,
                    osm_type=kind,
                    geometry=geometry,
                    tags=tags,
                    node_ids=item.get("nodes", []),
                    retrieved_at=retrieved,
                    data_version=version,
                )
            )
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise OSMError("OSM_INVALID_RESPONSE", "Некорректная структура OSM-объекта.") from exc
    return objects, warnings


class OverpassProvider:
    def __init__(self, config: OSMSettings, session_factory=None, transport=None, heartbeat=None):
        self.config, self.sessions = config, session_factory
        self.client = ExternalJSONClient(config, transport, heartbeat)

    def get_objects(self, points):
        merged, warnings = {}, []
        for bbox in search_boxes(points, self.config):
            query = build_query(bbox, self.config)
            key = hashlib.sha256(json.dumps([self.config.overpass_url, query]).encode()).hexdigest()
            payload, retrieved = None, None
            if self.sessions and self.config.cache_ttl_s:
                with self.sessions() as db:
                    cache = db.get(OSMQueryCache, key)
                    if (
                        cache
                        and (utcnow() - cache.retrieved_at).total_seconds()
                        < self.config.cache_ttl_s
                    ):
                        payload, retrieved = (
                            cache.payload,
                            cache.retrieved_at.replace(tzinfo=timezone.utc),
                        )
            if payload is None:
                payload = self.client.post(self.config.overpass_url, form={"data": query})
                retrieved = datetime.now(timezone.utc)
            objects, notices = normalize_objects(payload, retrieved, self.config)
            if self.sessions:
                with self.sessions() as db:
                    db.merge(
                        OSMQueryCache(
                            key=key, payload=payload, retrieved_at=retrieved.replace(tzinfo=None)
                        )
                    )
                    db.commit()
            warnings.extend(notices)
            for obj in objects:
                merged[(obj.osm_type, obj.osm_id)] = obj
            if len(merged) > self.config.max_objects:
                raise OSMError("OSM_INVALID_RESPONSE", "Превышен лимит OSM-объектов.")
        return list(merged.values()), sorted(set(warnings))
