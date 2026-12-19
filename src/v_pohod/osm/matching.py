from __future__ import annotations

import math
from typing import Protocol
from uuid import UUID, uuid5

import polyline
from shapely.geometry import LineString
from shapely.geometry import Point as XYPoint
from shapely.ops import substring
from shapely.strtree import STRtree

from v_pohod.osm.config import OSMSettings
from v_pohod.osm.http import ExternalJSONClient
from v_pohod.osm.schemas import OSMError, OSMObject, RouteSegment
from v_pohod.osm.spatial import LocalSpace
from v_pohod.processing.config import ProcessingSettings
from v_pohod.processing.geometry import ProcessedGeometry, sample_geometry
from v_pohod.processing.schemas import Point


class MapMatchingProvider(Protocol):
    def match(self, points: list) -> dict: ...


class ValhallaProvider:
    def __init__(self, config: OSMSettings, transport=None, heartbeat=None):
        self.config = config
        self.client = ExternalJSONClient(config, transport, heartbeat)

    def match(self, points):
        data = self.client.post(
            self.config.valhalla_url.rstrip("/") + "/trace_attributes",
            json_body={
                "shape": [{"lat": p.lat, "lon": p.lon} for p in points],
                "costing": "pedestrian",
                "shape_match": "map_snap",
                "units": "kilometers",
                "trace_options": {"search_radius": self.config.max_deviation_m, "gps_accuracy": 5},
                "filters": {
                    "action": "include",
                    "attributes": [
                        "shape",
                        "osm_changeset",
                        "edge.way_id",
                        "edge.forward",
                        "edge.length",
                        "edge.begin_shape_index",
                        "edge.end_shape_index",
                        "edge.travel_mode",
                        "matched.point",
                        "matched.type",
                        "matched.edge_index",
                        "matched.distance_from_trace_point",
                        "matched.distance_along_edge",
                        "matched.begin_route_discontinuity",
                        "matched.end_route_discontinuity",
                    ],
                },
            },
            error_prefix="MAP_MATCHING",
        )
        if (
            data.get("error")
            or not isinstance(data.get("edges"), list)
            or not isinstance(data.get("matched_points"), list)
        ):
            raise OSMError("MAP_MATCHING_FAILED", "Valhalla не смогла сопоставить трек.")
        if len(data["matched_points"]) != len(points):
            raise OSMError(
                "MAP_MATCHING_INVALID_RESPONSE", "Нарушено соответствие точек ответа Valhalla."
            )
        return data


def matching_samples(geometry: ProcessedGeometry, config: OSMSettings):
    return sample_geometry(
        geometry,
        ProcessingSettings(
            _env_file=None,
            sampling_step_m=config.matching_step_m,
            max_sample_points=config.max_trace_points,
        ),
    )


def unmatched_segments(route_id, samples):
    result = []
    for sequence, (a, b) in enumerate(zip(samples, samples[1:]), 1):
        result.append(
            RouteSegment(
                segment_id=str(
                    uuid5(
                        UUID(route_id), f"segment:{sequence}:{a.distance_m:.6f}:{b.distance_m:.6f}"
                    )
                ),
                route_id=route_id,
                sequence=sequence,
                start_distance_m=a.distance_m,
                end_distance_m=b.distance_m,
                distance_m=b.distance_m - a.distance_m,
                match_status="UNMATCHED",
                geometry={"type": "LineString", "coordinates": [[a.lon, a.lat], [b.lon, b.lat]]},
            )
        )
    return result


class MapMatchingProcessor:
    def __init__(self, config: OSMSettings):
        self.config = config

    def process(self, route_id, samples, objects: list[OSMObject], response: dict):
        segments = unmatched_segments(route_id, samples)
        matched = response.get("matched_points", [])
        edges = response.get("edges", [])
        if len(matched) != len(samples):
            raise OSMError("MAP_MATCHING_INVALID_RESPONSE", "Неверное число сопоставленных точек.")
        try:
            shape_points = polyline.decode(response["shape"], precision=6)
            points = [Point(lat=lat, lon=lon) for lat, lon in shape_points]
            if len(points) < 2 or any(
                not -90 <= p.lat <= 90 or not -180 <= p.lon <= 180 for p in points
            ):
                raise ValueError
            space = LocalSpace([Point(lat=samples[0].lat, lon=samples[0].lon)])
            edge_lines, edge_offsets = [], []
            offset = 0.0
            for edge in edges:
                start, end = edge["begin_shape_index"], edge["end_shape_index"]
                if (
                    not isinstance(start, int)
                    or not isinstance(end, int)
                    or not 0 <= start < end < len(points)
                ):
                    raise ValueError
                if edge.get("travel_mode") not in (None, "pedestrian"):
                    raise ValueError
                line = space.line(points[start : end + 1])
                edge_lines.append(line)
                edge_offsets.append(offset)
                offset += line.length
            positions = []
            for point in matched:
                if point.get("type") == "unmatched":
                    positions.append(None)
                    continue
                edge_index = point["edge_index"]
                if not isinstance(edge_index, int) or not 0 <= edge_index < len(edges):
                    raise ValueError
                xy = space.point(Point(lat=point["lat"], lon=point["lon"]))
                positions.append(
                    (edge_index, edge_offsets[edge_index] + edge_lines[edge_index].project(xy), xy)
                )
        except (ValueError, KeyError, TypeError, IndexError, OverflowError) as exc:
            raise OSMError(
                "MAP_MATCHING_INVALID_RESPONSE", "Некорректная геометрия ответа Valhalla."
            ) from exc

        ways = {
            obj.osm_id: obj
            for obj in objects
            if obj.osm_type == "way"
            and obj.tags.get("highway")
            and obj.geometry["type"] == "LineString"
        }
        way_ids = list(ways)
        way_lines = [space.geometry(ways[key].geometry) for key in way_ids]
        tree = STRtree(way_lines)
        for index, segment in enumerate(segments):
            a, b = positions[index : index + 2]
            if a is None or b is None:
                continue
            if any(
                p.get(flag)
                for p in matched[index : index + 2]
                for flag in ("begin_route_discontinuity", "end_route_discontinuity")
            ):
                segment.warnings.append("ROUTE_DISCONTINUITY")
                continue
            if b[0] < a[0] or b[1] + 0.01 < a[1]:
                segment.warnings.append("MATCH_ORDER_INVALID")
                continue
            raw_line = space.geometry(segment.geometry)
            snippets, intervals = [], []
            disconnected = False
            for edge_index in range(a[0], b[0] + 1):
                line = edge_lines[edge_index]
                lo = max(0, a[1] - edge_offsets[edge_index]) if edge_index == a[0] else 0
                hi = (
                    min(line.length, b[1] - edge_offsets[edge_index])
                    if edge_index == b[0]
                    else line.length
                )
                if hi - lo > 0.01:
                    part = substring(line, lo, hi)
                    if snippets and XYPoint(snippets[-1]).distance(XYPoint(part.coords[0])) > 1:
                        disconnected = True
                    snippets.extend(list(part.coords) if not snippets else list(part.coords)[1:])
                    intervals.append((edge_index, hi - lo))
            if disconnected:
                segment.warnings.append("ROUTE_DISCONTINUITY")
                continue
            if len(snippets) < 2 or not intervals:
                continue
            path = LineString(snippets)
            deviation = max(
                raw_line.hausdorff_distance(path), raw_line.distance(a[2]), raw_line.distance(b[2])
            )
            segment.match_deviation_m = deviation
            if deviation > self.config.max_deviation_m:
                segment.warnings.append("MATCH_DEVIATION_EXCEEDED")
                continue
            if (
                path.length > segment.distance_m * self.config.max_path_length_ratio + 2
                or path.length < segment.distance_m / self.config.max_path_length_ratio - 2
            ):
                segment.match_status = "AMBIGUOUS"
                segment.warnings.append("MATCH_LENGTH_INCONSISTENT")
                continue
            ids = {edges[i].get("way_id") for i, _ in intervals}
            directions = {edges[i].get("forward") for i, _ in intervals}
            if len(ids) != 1 or len(directions) != 1:
                # A sampled interval crossing a way boundary cannot be attributed reliably.
                segment.match_status = "AMBIGUOUS"
                segment.warnings.append("WAY_BOUNDARY_AMBIGUOUS")
                continue
            way_id = next(iter(ids))
            segment.osm_way_id = way_id
            forward = next(iter(directions))
            segment.direction = (
                "FORWARD" if forward is True else "BACKWARD" if forward is False else None
            )
            if way_id not in ways:
                segment.match_status = "AMBIGUOUS"
                segment.warnings.append("OSM_WAY_NOT_FOUND")
                continue
            source_line = space.geometry(ways[way_id].geometry)
            if (
                max(source_line.distance(a[2]), source_line.distance(b[2]))
                > self.config.max_deviation_m
            ):
                segment.warnings.append("OSM_VERSION_GEOMETRY_MISMATCH")
                continue
            access = ways[way_id].tags
            if access.get("foot") in ("no", "private") or (
                access.get("foot") not in ("yes", "designated", "permissive")
                and access.get("access") in ("no", "private")
            ):
                segment.match_status = "AMBIGUOUS"
                segment.warnings.append("FOOT_ACCESS_RESTRICTED")
                continue
            segment.match_status = "MATCHED"
            midpoint = raw_line.interpolate(0.5, normalized=True)
            selected_distance = source_line.distance(midpoint)
            for candidate in tree.query(raw_line.buffer(self.config.max_deviation_m)):
                if way_ids[candidate] == way_id:
                    continue
                alternative = way_lines[candidate]
                endpoints = [XYPoint(raw_line.coords[0]), XYPoint(raw_line.coords[-1])]
                projections = [alternative.project(p) for p in endpoints]
                if (
                    all(alternative.distance(p) <= self.config.max_deviation_m for p in endpoints)
                    and abs(projections[1] - projections[0]) >= raw_line.length * 0.8
                    and alternative.distance(midpoint)
                    <= selected_distance + self.config.ambiguity_margin_m
                ):
                    segment.match_status = "AMBIGUOUS"
                    segment.warnings.append("PARALLEL_WAYS_AMBIGUOUS")
                    break
        if not math.isclose(
            sum(s.distance_m for s in segments),
            samples[-1].distance_m - samples[0].distance_m,
            abs_tol=1e-5,
        ):
            raise OSMError("MAP_MATCHING_FAILED", "Нарушен баланс исходной дистанции.")
        return segments


def match_in_batches(route_id, samples, objects, provider, config):
    result, responses, warnings = [], [], []
    size = config.trace_batch_size
    for start in range(0, len(samples) - 1, size - 1):
        batch = samples[start : start + size]
        try:
            response = provider.match(batch)
            parts = MapMatchingProcessor(config).process(route_id, batch, objects, response)
            responses.append({"startPointIndex": start, "response": response})
        except OSMError as exc:
            warnings.append(exc.code)
            parts = unmatched_segments(route_id, batch)
            responses.append({"startPointIndex": start, "errorCode": exc.code})
        for part in parts:
            part.sequence = len(result) + 1
            part.segment_id = str(
                uuid5(
                    UUID(route_id),
                    f"segment:{part.sequence}:{part.start_distance_m:.6f}:{part.end_distance_m:.6f}",
                )
            )
            result.append(part)
    if not result or not math.isclose(
        math.fsum(s.distance_m for s in result), samples[-1].distance_m, abs_tol=1e-5
    ):
        raise OSMError(
            "MAP_MATCHING_FAILED", "Нарушен баланс дистанции при пакетном сопоставлении."
        )
    return result, {"batches": responses}, sorted(set(warnings))
