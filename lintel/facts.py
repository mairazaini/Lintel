"""Merge facts from OSM, Wikidata, Wikipedia and (in Helsinki) the city register."""
import sys
from concurrent.futures import ThreadPoolExecutor

from . import cache, images, net
from .geo import city_of, haversine_m, parse_year, point_in_ring, rarity

WD_API = "https://www.wikidata.org/w/api.php"
WD_SPARQL = "https://query.wikidata.org/sparql"
HKI_WFS = "https://kartta.hel.fi/ws/geoserver/avoindata/wfs"

LANGS = {"helsinki": ["en", "fi", "sv"], "kuala_lumpur": ["en", "ms", "zh"], None: ["en"]}

# Wikidata properties we show
P_INCEPTION, P_ARCHITECT, P_STYLE = "P571", "P84", "P149"
P_FLOORS, P_HEIGHT, P_IMAGE, P_HERITAGE, P_COORD, P_INSTANCE = "P1101", "P2048", "P18", "P1435", "P625", "P31"
P_DEMOLISHED, P_OCCUPANT, P_EVENT = "P576", "P466", "P793"


GENERIC_TYPES = {"built structure", "building", "structure", "architectural structure"}

# ---------- Wikidata ----------

def _claims(entity, prop):
    return entity.get("claims", {}).get(prop, [])


def _value(claim):
    snak = claim.get("mainsnak", {})
    return snak.get("datavalue", {}).get("value") if snak.get("snaktype") == "value" else None


def _entities(ids, props="labels|claims|sitelinks"):
    ids = [i for i in dict.fromkeys(ids) if i]
    out = {}
    for i in range(0, len(ids), 50):
        chunk = ids[i:i + 50]
        key = f"wd:{props}:{'|'.join(chunk)}"
        data = cache.cached(key, 14 * cache.DAY, lambda: net.get_json(WD_API, {
            "action": "wbgetentities", "ids": "|".join(chunk), "props": props,
            "languages": "en|fi|sv|ms|zh", "format": "json"}))
        out.update(data.get("entities", {}))
    return out


def _label(entity, langs):
    labels = entity.get("labels", {})
    for lang in langs + ["en", "fi", "sv", "ms"]:
        if lang in labels:
            return labels[lang]["value"]
    return None


def wikidata_near(lat, lon, rings, radius_km=0.08):
    """Find a Wikidata item whose coordinate falls inside this footprint (or very near it)."""
    q = f"""SELECT DISTINCT ?item ?loc WHERE {{
      SERVICE wikibase:around {{ ?item wdt:P625 ?loc .
        bd:serviceParam wikibase:center "Point({lon} {lat})"^^geo:wktLiteral .
        bd:serviceParam wikibase:radius "{radius_km}" . }}
      ?item (wdt:P84|wdt:P149|wdt:P1435|wdt:P571|wdt:P1101) ?x .
    }} LIMIT 40"""
    data = cache.cached(f"wdnear:{lat:.5f},{lon:.5f}", 14 * cache.DAY, lambda: net.get_json(
        WD_SPARQL, {"query": q, "format": "json"}, timeout=10, retries=0,
        headers={"Accept": "application/sparql-results+json"}))
    best, best_d = None, 1e9
    for row in data.get("results", {}).get("bindings", []):
        qid = row["item"]["value"].rsplit("/", 1)[-1]
        wkt = row["loc"]["value"]                       # Point(lon lat)
        try:
            ilon, ilat = map(float, wkt[wkt.index("(") + 1:wkt.index(")")].split())
        except ValueError:
            continue
        if any(point_in_ring(ilon, ilat, r) for r in rings):
            return qid
        d = haversine_m(lat, lon, ilat, ilon)
        if d < best_d:
            best, best_d = qid, d
    return best if best_d < 12 else None


def dedupe(items):
    seen, out = set(), []
    for x in items:
        key = str(x).strip().lower()
        if key and key not in seen:
            seen.add(key)
            out.append(str(x).strip())
    return out


def wikidata_facts(qid, langs):
    ent = _entities([qid]).get(qid)
    if not ent:
        return {}
    ref_ids = []
    for p in (P_ARCHITECT, P_STYLE, P_HERITAGE, P_INSTANCE, P_OCCUPANT, P_EVENT):
        ref_ids += [(_value(c) or {}).get("id") for c in _claims(ent, p)]
    refs = _entities(ref_ids, props="labels")

    def labels(prop):
        # Wikidata often repeats a value (e.g. one "protected by city plan" statement per plan): show it once
        found = [l for l in (_label(refs.get((_value(c) or {}).get("id"), {}), langs) for c in _claims(ent, prop)) if l]
        return dedupe(found)

    def first_amount(prop):
        for c in _claims(ent, prop):
            v = _value(c)
            if v and "amount" in v:
                return float(v["amount"])
        return None

    inception = next((parse_year((_value(c) or {}).get("time")) for c in _claims(ent, P_INCEPTION)), None)
    demolished = next((parse_year((_value(c) or {}).get("time")) for c in _claims(ent, P_DEMOLISHED)), None)
    image = next((_value(c) for c in _claims(ent, P_IMAGE)), None)
    return {
        "qid": qid,
        "label": _label(ent, langs),
        "built": inception,
        "demolished": demolished,
        "architects": labels(P_ARCHITECT),
        "styles": labels(P_STYLE),
        "heritage": labels(P_HERITAGE),
        "types": [t for t in labels(P_INSTANCE) if t.lower() not in GENERIC_TYPES],
        "occupants": labels(P_OCCUPANT)[:5],
        "floors": first_amount(P_FLOORS),
        "height_m": first_amount(P_HEIGHT),
        "image": f"https://commons.wikimedia.org/wiki/Special:FilePath/{image.replace(' ', '_')}?width=900" if image else None,
        "image_file": image,
        "sitelinks": {k[:-4]: v["title"] for k, v in ent.get("sitelinks", {}).items()
                      if k.endswith("wiki") and k not in ("commonswiki", "specieswiki")},
    }


# ---------- Wikipedia ----------

def wikipedia_summary(sitelinks, langs):
    for lang in langs + [l for l in sitelinks if l not in langs]:
        title = sitelinks.get(lang)
        if not title:
            continue
        url = f"https://{lang}.wikipedia.org/api/rest_v1/page/summary/{title.replace(' ', '_')}"
        try:
            s = cache.cached(f"wp:{lang}:{title}", 14 * cache.DAY, lambda: net.get_json(url))
        except Exception:
            continue
        if s.get("extract"):
            return {"lang": lang, "title": s.get("title"), "extract": s["extract"],
                    "url": s.get("content_urls", {}).get("desktop", {}).get("page")}
    return None


# ---------- Helsinki building register ----------

FACADE = {"1": "concrete", "2": "brick", "3": "sheet metal", "4": "stone", "5": "wood", "6": "glass", "7": "other"}
FRAME = {"1": "concrete", "2": "brick", "3": "steel", "4": "wood", "5": "other"}
USE_FI = {
    "Asuinkerrostalo": "Apartment building", "Rivi- tai ketjutalo": "Terraced house",
    "Erillinen pientalo": "Detached house", "Liikerakennus": "Commercial building",
    "Toimistorakennus": "Office building", "Opetusrakennus": "School",
    "Teollisuusrakennus": "Industrial building", "Varastorakennus": "Warehouse",
    "Kokoontumisrakennus": "Assembly building", "Hoitoalan rakennus": "Care building",
    "Liikenteen rakennus": "Transport building", "Kauppa tai kioski": "Shop or kiosk",
    "Uskonnollinen rakennus": "Religious building", "Muu rakennus": None,
}


def _wfs(layer, lat, lon, d=0.00025, n=10):
    bbox = f"{lat - d},{lon - d * 2},{lat + d},{lon + d * 2},urn:ogc:def:crs:EPSG::4326"
    return net.get_json(HKI_WFS, {
        "service": "WFS", "version": "1.1.0", "request": "GetFeature", "typeName": layer,
        "maxFeatures": n, "outputFormat": "application/json", "srsName": "EPSG:4326", "bbox": bbox,
    }, timeout=20)


def _feature_rings(f):
    g = f.get("geometry") or {}
    if g.get("type") == "Polygon":
        return g["coordinates"]
    if g.get("type") == "MultiPolygon":
        return [r for poly in g["coordinates"] for r in poly]
    return []


def helsinki_register(lat, lon):
    def fetch():
        feats = _wfs("avoindata:Rakennukset_alue_rekisteritiedot", lat, lon).get("features", [])
        hit = next((f for f in feats if any(point_in_ring(lon, lat, r) for r in _feature_rings(f))), None)
        if not hit:
            return None
        p = hit["properties"]
        prot = _wfs("avoindata:Asemakaavoissa_suojellut_rakennukset_alue", lat, lon, d=0.00008, n=3).get("features", [])
        protected = any(any(point_in_ring(lon, lat, r) for r in _feature_rings(f)) for f in prot)
        return {
            "completed": parse_year(p.get("c_valmpvm")),
            "floors": p.get("i_kerrlkm"),
            "use": USE_FI.get(p.get("tyyppi"), p.get("tyyppi")),
            "facade": FACADE.get(str(p.get("c_julkisivu"))),
            "frame": FRAME.get(str(p.get("c_rakeaine"))),
            "street_fi": p.get("katunimi_suomi"),
            "street_sv": p.get("katunimi_ruotsi"),
            "number": p.get("osoitenumero"),
            "apartments": p.get("i_asuinhuoneistojen_lkm"),
            "protected": protected,
            "building_id": p.get("vtj_prt"),
        }
    return cache.cached(f"hki:{lat:.6f},{lon:.6f}", 30 * cache.DAY, fetch)


# ---------- Merge ----------

def _num(v):
    try:
        return float(str(v).replace("m", "").strip())
    except (TypeError, ValueError):
        return None


def building_facts(osm):
    """osm = building dict from osm.py. Returns the merged card."""
    tags = osm["tags"]
    lon, lat = osm["center"]
    city = city_of(lat, lon)
    langs = LANGS[city]

    qid = tags.get("wikidata")
    with ThreadPoolExecutor(3) as pool:
        f_hki = pool.submit(helsinki_register, lat, lon) if city == "helsinki" else None
        f_wdn = pool.submit(wikidata_near, lat, lon, osm["rings"]) if not qid else None
        hki = _safe(f_hki)
        qid = qid or _safe(f_wdn)
    wd = _safe_call(wikidata_facts, qid, langs) if qid else {}
    wd = wd or {}
    wiki = _safe_call(wikipedia_summary, wd.get("sitelinks", {}), langs) if wd else None
    image_credit = _safe_call(_image_credit, wd.get("image_file")) if wd.get("image_file") else None
    hki = hki or {}

    sources = ["OpenStreetMap"]
    if wd:
        sources.append(f"Wikidata {qid}")
    if wiki:
        sources.append(f"Wikipedia ({wiki['lang']})")
    if hki:
        sources.append("Helsinki building register")

    def pick(*pairs):
        for value, src in pairs:
            if value not in (None, "", [], 0):
                return {"value": value, "source": src}
        return None

    built = pick((wd.get("built"), "Wikidata"),
                 (parse_year(tags.get("start_date") or tags.get("construction_date")), "OpenStreetMap"),
                 (hki.get("completed"), "Helsinki register"))
    street = tags.get("addr:street") or hki.get("street_fi")
    number = tags.get("addr:housenumber") or hki.get("number")
    heritage = wd.get("heritage") or ([tags["heritage:operator"]] if tags.get("heritage:operator") else []) \
        or (["Protected in Helsinki's local plan"] if hki.get("protected") else []) \
        or (["Heritage listed"] if tags.get("heritage") else [])
    heritage = dedupe(heritage)
    year = built["value"] if built else None
    tier, tier_label, xp = rarity(year, bool(heritage))

    names = {k: v for k, v in tags.items() if k.startswith(("name", "old_name", "alt_name", "official_name", "loc_name"))}
    if wd.get("label"):
        names.setdefault("wikidata", wd["label"])

    return {
        "id": osm["id"],
        "city": city,
        "center": osm["center"],
        "name": tags.get("name") or wd.get("label") or (f"{street} {number}" if street else "Unnamed building"),
        "names": names,
        "address": " ".join(x for x in (street, number) if x) or None,
        "address_sv": " ".join(x for x in (hki.get("street_sv"), hki.get("number")) if x) or None,
        "built": built,
        "demolished": wd.get("demolished"),
        "style": pick((", ".join(wd.get("styles", [])), "Wikidata"),
                      (tags.get("building:architecture", "").replace("_", " ").title(), "OpenStreetMap")),
        "architect": pick((", ".join(wd.get("architects", [])), "Wikidata"), (tags.get("architect"), "OpenStreetMap")),
        "floors": pick((wd.get("floors") and int(wd["floors"]), "Wikidata"),
                       (_num(tags.get("building:levels")) and int(_num(tags["building:levels"])), "OpenStreetMap"),
                       (hki.get("floors"), "Helsinki register")),
        "height_m": pick((wd.get("height_m"), "Wikidata"), (_num(tags.get("height")), "OpenStreetMap")),
        "use": pick((hki.get("use"), "Helsinki register"),
                    (", ".join(wd.get("types", [])[:2]), "Wikidata"),
                    (tags.get("building") if tags.get("building") not in ("yes",) else None, "OpenStreetMap")),
        "material": pick((" / ".join(x for x in (hki.get("facade"), hki.get("frame")) if x), "Helsinki register")),
        "heritage": heritage,
        "occupants": wd.get("occupants", []),
        "image": images.proxied(wd.get("image")),
        "image_credit": image_credit,
        "wikipedia": wiki,
        "wikidata": qid,
        "rarity": {"tier": tier, "label": tier_label, "xp": xp},
        "sources": sources,
        "rings": osm["rings"],
    }


def _image_credit(filename):
    from .photos import _commons_info
    info = cache.cached(f"credit:{filename}", 30 * cache.DAY, lambda: _commons_info([f"File:{filename}"]))
    if not info:
        return None
    i = info[0]
    return {"owner": i.get("credit") or "Unknown photographer", "license": i.get("license"),
            "link": i.get("link"), "institution": "Wikimedia Commons"}


def _safe(future):
    try:
        return future.result() if future else None
    except Exception as e:
        sys.stderr.write(f"  [facts] {type(e).__name__}: {e}\n")
        return None


def _safe_call(fn, *args):
    try:
        return fn(*args)
    except Exception as e:
        sys.stderr.write(f"  [facts] {fn.__name__} failed: {type(e).__name__}: {e}\n")
        return None
