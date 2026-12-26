"""Pure geometry + parsing helpers (unit-tested)."""
import math
import re

HELSINKI_BBOX = (60.10, 24.78, 60.30, 25.27)   # south, west, north, east
KL_BBOX = (2.95, 101.55, 3.30, 101.80)


def in_bbox(lat, lon, bbox):
    s, w, n, e = bbox
    return s <= lat <= n and w <= lon <= e


def city_of(lat, lon):
    if in_bbox(lat, lon, HELSINKI_BBOX):
        return "helsinki"
    if in_bbox(lat, lon, KL_BBOX):
        return "kuala_lumpur"
    return None


def haversine_m(lat1, lon1, lat2, lon2):
    r = 6371000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def point_in_ring(lon, lat, ring):
    """Ray casting; ring is [[lon, lat], ...]."""
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / ((yj - yi) or 1e-12) + xi:
            inside = not inside
        j = i
    return inside


def centroid(ring):
    xs = [p[0] for p in ring]
    ys = [p[1] for p in ring]
    return sum(ys) / len(ys), sum(xs) / len(xs)   # lat, lon


_YEAR = re.compile(r"(?<!\d)(1[0-9]{3}|20[0-9]{2})(?!\d)")


def parse_year(value):
    """'1887', '~1900', '1880..1890', '+1887-00-00T00:00:00Z', 'C19' -> int or None."""
    if value is None:
        return None
    s = str(value).strip()
    m = _YEAR.search(s)
    if m:
        return int(m.group(1))
    m = re.match(r"^[Cc](\d{2})$", s)          # OSM century notation
    if m:
        return (int(m.group(1)) - 1) * 100 + 50
    return None


def rarity(year, heritage=False):
    """Older = rarer. Returns (tier 1..5, label, xp)."""
    if year is None:
        tier = 1
    elif year < 1850:
        tier = 5
    elif year < 1900:
        tier = 4
    elif year < 1940:
        tier = 3
    elif year < 1975:
        tier = 2
    else:
        tier = 1
    if heritage:
        tier = min(5, tier + 1)
    labels = ["Common", "Uncommon", "Rare", "Epic", "Legendary"]
    xp = [10, 25, 50, 100, 200]
    return tier, labels[tier - 1], xp[tier - 1]
