import math
from collections import defaultdict

from v_pohod.osm.schemas import OSMError

SURFACES = {
    value: value.upper()
    for value in (
        "asphalt",
        "concrete",
        "paving_stones",
        "gravel",
        "fine_gravel",
        "compacted",
        "ground",
        "dirt",
        "grass",
        "sand",
        "mud",
    )
}
SAC = {
    value: value.upper()
    for value in (
        "strolling",
        "hiking",
        "mountain_hiking",
        "demanding_mountain_hiking",
        "alpine_hiking",
        "demanding_alpine_hiking",
        "difficult_alpine_hiking",
    )
}
VISIBILITY = {
    value: value.upper() for value in ("excellent", "good", "intermediate", "bad", "horrible", "no")
}


def normalize_tags(tags):
    return {
        "pathType": tags.get("highway", "").upper() or None,
        "surface": SURFACES.get(tags.get("surface"), "UNKNOWN"),
        "rawSurface": tags.get("surface"),
        "trackType": tags.get("tracktype"),
        "smoothness": tags.get("smoothness"),
        "sacScale": SAC.get(tags.get("sac_scale")),
        "trailVisibility": VISIBILITY.get(tags.get("trail_visibility")),
        "trailMarking": tags.get("trailblazed"),
        "footAccess": tags.get("foot", "").upper() or None,
        "accessRestrictions": tags.get("access"),
    }


def distribution(segments, attribute, total):
    lengths = defaultdict(list)
    lengths["UNKNOWN"] = []
    for segment in segments:
        value = getattr(segment, attribute) or "UNKNOWN"
        lengths[value].append(segment.distance_m)
    result = [
        {"type": key, "distanceM": math.fsum(values), "percentage": math.fsum(values) / total * 100}
        for key, values in sorted(lengths.items())
    ]
    if not math.isclose(math.fsum(row["distanceM"] for row in result), total, abs_tol=1e-5):
        raise OSMError("SURFACE_BALANCE_FAILED", "Нарушен баланс покрытия маршрута.")
    known = math.fsum(row["distanceM"] for row in result if row["type"] != "UNKNOWN")
    return {"coverage": max(0, min(1, known / total)), "distribution": result}


class SurfaceAnalyzer:
    def analyze(self, segments, objects, total):
        ways = {obj.osm_id: obj for obj in objects if obj.osm_type == "way"}
        for obj in objects:
            obj.normalized = normalize_tags(obj.tags)
        for segment in segments:
            obj = ways.get(segment.osm_way_id)
            if obj is None:
                continue
            segment.osm_tags = dict(obj.tags)
            segment.raw_surface = obj.tags.get("surface")
            if segment.match_status != "MATCHED":
                continue
            for key, value in normalize_tags(obj.tags).items():
                field = {
                    "pathType": "path_type",
                    "rawSurface": "raw_surface",
                    "trackType": "track_type",
                    "sacScale": "sac_scale",
                    "trailVisibility": "trail_visibility",
                    "trailMarking": "trail_marking",
                    "footAccess": "foot_access",
                    "accessRestrictions": "access_restrictions",
                }.get(key, key)
                setattr(segment, field, value)
        return {
            "surfaces": distribution(segments, "surface", total),
            "sacScale": distribution(segments, "sac_scale", total),
            "trailVisibility": distribution(segments, "trail_visibility", total),
        }
