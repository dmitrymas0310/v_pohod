from collections import defaultdict
from math import fsum

REASONS = {
    "UNMATCHED": ("Не сопоставлен с тропой", "#c02d3a", "8 6"),
    "AMBIGUOUS": ("Неоднозначная привязка", "#b86b00", "3 6"),
    "NO_SURFACE_TAG": ("В OSM не указана поверхность", "#1976a3", None),
    "UNSUPPORTED_SURFACE": ("Нераспознанное значение поверхности", "#934f91", "10 4"),
    "NO_OSM_OBJECT": ("Нет данных сопоставленного OSM-объекта", "#59636b", "5 5"),
}


def surface_diagnostics(segments, objects):
    way_ids = {o["osmId"] for o in objects if o["osmType"] == "way"}
    groups = []
    lengths = defaultdict(list)
    for segment in segments:
        status = segment["matchStatus"]
        reason = (
            status
            if status in ("UNMATCHED", "AMBIGUOUS")
            else "NO_OSM_OBJECT"
            if segment.get("osmWayId") not in way_ids
            else "UNSUPPORTED_SURFACE"
            if segment.get("surface", "UNKNOWN") == "UNKNOWN" and segment.get("rawSurface")
            else "NO_SURFACE_TAG"
            if segment.get("surface", "UNKNOWN") == "UNKNOWN"
            else None
        )
        if reason is None:
            continue
        lengths[reason].append(segment["distanceM"])
        coordinates = segment["geometry"]["coordinates"]
        previous = groups[-1] if groups else None
        if (
            previous
            and previous["reason"] == reason
            and abs(previous["endDistanceM"] - segment["startDistanceM"]) < 1e-5
            and previous["geometry"]["coordinates"][-1] == coordinates[0]
        ):
            group = previous
            group["geometry"]["coordinates"].extend(coordinates[1:])
            group["endDistanceM"] = segment["endDistanceM"]
            group["distanceM"] += segment["distanceM"]
        else:
            group = {
                "reason": reason,
                "startDistanceM": segment["startDistanceM"],
                "endDistanceM": segment["endDistanceM"],
                "distanceM": segment["distanceM"],
                "geometry": {"type": "LineString", "coordinates": [list(c) for c in coordinates]},
                "segmentIds": [],
                "osmWayIds": [],
                "rawSurfaces": [],
            }
            groups.append(group)
        group["segmentIds"].append(segment["segmentId"])
        if segment.get("osmWayId") is not None and segment["osmWayId"] not in group["osmWayIds"]:
            group["osmWayIds"].append(segment["osmWayId"])
        if segment.get("rawSurface") and segment["rawSurface"] not in group["rawSurfaces"]:
            group["rawSurfaces"].append(segment["rawSurface"])
    total = fsum(s["distanceM"] for s in segments)
    return {
        "groups": groups,
        "totalDistanceM": total,
        "reasons": [
            {
                "key": key,
                "label": label,
                "color": color,
                "dashArray": dash,
                "distanceM": fsum(lengths[key]),
                "percentage": fsum(lengths[key]) / total * 100 if total else 0,
            }
            for key, (label, color, dash) in REASONS.items()
            if lengths[key]
        ],
    }
