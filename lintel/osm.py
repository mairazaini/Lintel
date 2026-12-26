"""Building footprints from OpenStreetMap (Overpass API)."""
from . import cache, net
from .geo import centroid

OVERPASS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
]

KEEP_TAGS = (
    "name", "name:en", "name:fi", "name:sv", "name:ms", "name:zh", "name:ta",
    "old_name", "alt_name", "official_name", "loc_name",
    "addr:street", "addr:housenumber", "addr:city",
    "building", "building:levels", "height", "start_date", "construction_date",
    "architect", "architect:wikidata", "building:architecture", "heritage",
    "heritage:operator", "historic", "wikidata", "wikipedia", "amenity", "tourism",
)

CELL = 0.002          # ~220 m grid; each cell queried once
CELL_RADIUS = 330     # metres around cell centre, covers neighbours


def _query(q):
    last = None
    for url in OVERPASS:
        try:
            return net.post_form_json(url, {"data": q}, timeout=40)
        except Exception as e:      # try the next mirror
            last = e
    raise RuntimeError(f"All Overpass mirrors failed: {last}")


def _element_to_building(el):
    rings = []
    if el["type"] == "way" and el.get("geometry"):
        rings.append([[p["lon"], p["lat"]] for p in el["geometry"]])
    elif el["type"] == "relation":
        for m in el.get("members", []):
            if m.get("role") == "outer" and m.get("geometry"):
                rings.append([[p["lon"], p["lat"]] for p in m["geometry"]])
    if not rings:
        return None
    rings.sort(key=len, reverse=True)
    tags = {k: v for k, v in el.get("tags", {}).items() if k in KEEP_TAGS}
    lat, lon = centroid(rings[0])
    return {
        "id": f'{el["type"]}/{el["id"]}',
        "name": tags.get("name") or tags.get("name:en"),
        "tags": tags,
        "rings": rings,
        "center": [lon, lat],
    }


def buildings_near(lat, lon):
    clat = round(round(lat / CELL) * CELL, 4)
    clon = round(round(lon / CELL) * CELL, 4)

    def fetch():
        q = (f"[out:json][timeout:30];"
             f'(way["building"](around:{CELL_RADIUS},{clat},{clon});'
             f'relation["building"](around:{CELL_RADIUS},{clat},{clon}););'
             f"out tags geom;")
        data = _query(q)
        out = [_element_to_building(el) for el in data.get("elements", [])]
        return [b for b in out if b]

    return {"cell": [clat, clon], "buildings": cache.cached(f"cell:{clat},{clon}", 7 * cache.DAY, fetch)}


def building_by_id(osm_id):
    kind, num = osm_id.split("/")
    if kind not in ("way", "relation") or not num.isdigit():
        raise ValueError("id must look like way/123 or relation/123")

    def fetch():
        data = _query(f"[out:json][timeout:25];{kind}({num});out tags geom;")
        els = data.get("elements", [])
        return _element_to_building(els[0]) if els else None

    return cache.cached(f"osm:{osm_id}", 7 * cache.DAY, fetch)
