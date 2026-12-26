"""Old photos of the same building / street, OldNYC-style, from open archives.

Every name variant x street variant x language is tried, then results are
deduplicated and ranked: this building first, then this street, then nearby.
"""
import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from concurrent.futures import TimeoutError as FutTimeout

from . import cache, images, net
from .geo import haversine_m, parse_year

FINNA = "https://api.finna.fi/v1/search"
COMMONS = "https://commons.wikimedia.org/w/api.php"
EUROPEANA = "https://api.europeana.eu/record/v2/search.json"

OLD_CUTOFF = 1990          # "old photo" = taken before this year
CITY_WORDS = {"helsinki": ["Helsinki", "Helsingfors"], "kuala_lumpur": ["Kuala Lumpur"], None: []}

# Colonial-era / former street names in Kuala Lumpur (current -> old)
KL_OLD_STREETS = {
    "Jalan Tuanku Abdul Rahman": ["Batu Road"],
    "Jalan Tun Perak": ["Mountbatten Road", "Java Street"],
    "Jalan Raja Laut": ["Shaw Road"],
    "Jalan Tun H.S. Lee": ["High Street"],
    "Jalan Tun Tan Cheng Lock": ["Foch Avenue"],
    "Jalan Hang Kasturi": ["Rodger Street"],
    "Jalan Hang Lekiu": ["Cross Street"],
    "Jalan Raja Chulan": ["Weld Road"],
    "Jalan Sultan Ismail": ["Treacher Road"],
    "Jalan Ampang": ["Ampang Road"],
    "Jalan Raja": ["Old Market Square"],
    "Jalan Sultan Hishamuddin": ["Victory Avenue"],
    "Jalan Tun Sambanthan": ["Brickfields Road"],
    "Jalan Petaling": ["Petaling Street"],
    "Jalan Bukit Bintang": ["Bukit Bintang Road"],
}

# Curated photographer collections searched on Finna, per city.
# Add more photographers here: name, Finna author filter, score boost.
COLLECTIONS = {
    "helsinki": [
        {
            "name": "Simo Rista",
            "filter": '(author:("Rista, Simo") OR author2_id_str_mv:("(isni)0000000050668624"))',
            "boost": 0.2,      # street-by-street address photos, 1950s-70s
        },
    ],
}

NAME_KEYS = ("name", "name:en", "name:fi", "name:sv", "name:ms", "name:zh", "name:ta",
             "official_name", "old_name", "alt_name", "loc_name", "wikidata")


def search_terms(facts):
    """Return [(query, kind, weight)] covering every useful name/street/language combo."""
    terms, seen = [], set()

    def add(q, kind, w):
        q = (q or "").strip()
        if len(q) < 3 or q.lower() in seen:
            return
        seen.add(q.lower())
        terms.append((q, kind, w))

    names = facts.get("names", {})
    for key in NAME_KEYS:
        for v in str(names.get(key, "")).split(";"):
            add(v, "building", 3.0 if key in ("name", "wikidata") else 2.6)

    for addr in (facts.get("address"), facts.get("address_sv")):
        add(addr, "building", 2.4)                 # "Kaivokatu 2", "Brunnsgatan 2"
    for addr in (facts.get("address"), facts.get("address_sv")):
        if addr:
            add(re.sub(r"\s+\d+\w?(-\d+)?$", "", addr), "street", 1.2)   # bare street name
    if facts.get("city") == "kuala_lumpur" and facts.get("address"):
        street = re.sub(r"\s+\d+\w?$", "", facts["address"])
        for old in KL_OLD_STREETS.get(street, []):
            add(old, "street", 1.4)
    return terms[:10]


def _phrase(q):
    return f'"{q}"' if " " in q else q


# ---------- Finna (Finnish museums & archives) ----------

def finna(term, kind, weight, city):
    words = CITY_WORDS.get(city) or []
    q = _phrase(term)
    if words and not any(w.lower() in term.lower() for w in words):
        q = f"{q} AND ({' OR '.join(words)})"
    data = cache.cached(f"finna:{q}", 14 * cache.DAY, lambda: net.get_json(FINNA, {
        "lookfor": q, "filter[]": ['format:"0/Image/"', 'online_boolean:"1"'],
        "sort": "main_date_str asc", "limit": 30,
        "field[]": ["id", "title", "year", "images", "imageRights", "buildings", "nonPresenterAuthors"],
    }))
    out = []
    for r in data.get("records", []):
        year = parse_year(r.get("year"))
        if not r.get("images") or (year and year >= OLD_CUTOFF):
            continue
        authors = ", ".join(a.get("name", "") for a in r.get("nonPresenterAuthors", [])[:2])
        institution = (r.get("buildings") or [{}])[0].get("translated")
        out.append({
            "owner": authors or "Unknown photographer", "institution": institution or "Finna",
            "src": "https://finna.fi" + r["images"][0].replace("size=large", "size=large"),
            "thumb": "https://finna.fi" + r["images"][0].replace("size=large", "size=medium"),
            "title": r.get("title"), "year": year,
            "credit": " · ".join(x for x in (authors, (r.get("buildings") or [{}])[0].get("translated")) if x),
            "license": (r.get("imageRights") or {}).get("copyright"),
            "link": f"https://finna.fi/Record/{r['id']}", "archive": "Finna",
            "match": kind, "score": weight, "term": term,
        })
    return out


def _norm(t):
    return re.sub(r"\s+", " ", (t or "").lower()).strip()


def finna_collection(term, kind, weight, coll):
    """Search one photographer's work for a name or address. Titles are often
    the bare address ("Kaivokatu 2"), so an exact address title counts as this building."""
    q = f"{coll['filter']} AND {_phrase(term)}"
    data = cache.cached(f"finnacoll:{q}", 14 * cache.DAY, lambda: net.get_json(FINNA, {
        "lookfor": q, "type": "AllFields", "filter[]": ['online_boolean:"1"'],
        "sort": "main_date_str asc", "limit": 40,
        "field[]": ["id", "title", "year", "images", "imageRights", "buildings"],
    }))
    out = []
    for r in data.get("records", []):
        year = parse_year(r.get("year"))
        if not r.get("images") or (year and year >= OLD_CUTOFF):
            continue
        title = r.get("title") or ""
        exact = _norm(title).startswith(_norm(term)) and re.search(r"\d", term)
        match = "building" if exact else kind
        out.append({
            "owner": coll["name"], "institution": (r.get("buildings") or [{}])[0].get("translated") or "Finna",
            "src": "https://finna.fi" + r["images"][0],
            "thumb": "https://finna.fi" + r["images"][0].replace("size=large", "size=medium"),
            "title": title, "year": year,
            "credit": " · ".join(x for x in (coll["name"], (r.get("buildings") or [{}])[0].get("translated")) if x),
            "license": (r.get("imageRights") or {}).get("copyright"),
            "link": f"https://finna.fi/Record/{r['id']}", "archive": f"{coll['name']} · Finna",
            "match": match, "score": (3.2 if exact else weight) + coll["boost"], "term": term,
        })
    return out


# ---------- PastVu (community archive of geotagged old photos, worldwide) ----------
# The archive behind Time Portal. Queried per building on demand (not bulk),
# images hot-linked with credit + link back, as PastVu's own pages do.

PASTVU = "https://pastvu.com/api2"
PV_DIR = {"n": "north", "ne": "north-east", "e": "east", "se": "south-east",
          "s": "south", "sw": "south-west", "w": "west", "nw": "north-west"}


def pastvu_near(lat, lon, match_words, radius=150):
    data = cache.cached(f"pastvu:{lat:.5f},{lon:.5f}:{radius}", 14 * cache.DAY, lambda: net.get_json(PASTVU, {
        "method": "photo.giveNearestPhotos",
        "params": json.dumps({"geo": [round(lat, 6), round(lon, 6)], "limit": 40, "distance": radius}),
    }))
    words = [_norm(w) for w in match_words if w and len(w) >= 4]
    out = []
    for ph in (data.get("result") or {}).get("photos", []):
        year = parse_year(ph.get("year"))
        if not ph.get("file") or (year and year >= OLD_CUTOFF):
            continue
        title = ph.get("title") or ""
        named = any(w in _norm(title) for w in words)
        glat, glon = (ph.get("geo") or [lat, lon])[:2]
        dist = haversine_m(lat, lon, glat, glon)
        out.append({
            "owner": None, "institution": "PastVu", "cid": ph["cid"],      # owner filled by pastvu_details()
            "src": f"https://pastvu.com/_p/d/{ph['file']}",
            "thumb": f"https://pastvu.com/_p/h/{ph['file']}",
            "title": title, "year": year,
            "credit": "PastVu community archive" + (f" · camera facing {PV_DIR[ph['dir']]}" if ph.get("dir") in PV_DIR else ""),
            "license": None,
            "link": f"https://pastvu.com/p/{ph['cid']}", "archive": "PastVu",
            "match": "building" if named else "nearby",
            # pinned to this spot AND named after the building = strongest evidence we get
            "score": 3.5 if named else max(1.4, 2.6 - dist / 100),
            "geo": [glon, glat], "dir": ph.get("dir"),
        })
    return out


def pastvu_details(cid):
    """Photographer + original source for one PastVu photo (cached)."""
    data = cache.cached(f"pastvu:p:{cid}", 30 * cache.DAY, lambda: net.get_json(PASTVU, {
        "method": "photo.giveForPage", "params": json.dumps({"cid": cid})}, timeout=6))
    ph = (data.get("result") or {}).get("photo") or {}
    m = re.search(r'href="(https?://[^"]+)"', ph.get("source") or "")
    return {"author": (ph.get("author") or "").strip()[:80] or None, "source": m.group(1) if m else None}


def enrich_owner(p):
    if p.get("archive") == "PastVu" and p.get("cid") and not p.get("owner"):
        try:
            d = pastvu_details(p["cid"])
            p["owner"] = d["author"]
            if d["source"]:
                p["original"] = d["source"]
        except Exception:
            pass
    p["owner"] = p.get("owner") or "Unknown photographer"
    return p


# ---------- Wikimedia Commons ----------

def _commons_info(titles):
    if not titles:
        return []
    data = net.get_json(COMMONS, {
        "action": "query", "titles": "|".join(titles[:50]), "prop": "imageinfo",
        "iiprop": "url|extmetadata", "iiurlwidth": 1000, "format": "json", "origin": "*"})
    out = []
    for page in data.get("query", {}).get("pages", {}).values():
        info = (page.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata", {})
        raw_date = re.sub("<[^>]+>", "", (meta.get("DateTimeOriginal") or {}).get("value", ""))
        desc = re.sub("<[^>]+>", "", (meta.get("ImageDescription") or {}).get("value", ""))
        year = parse_year(raw_date)
        if not year:                       # old scans often carry the year only in the title/description
            guess = parse_year(page["title"] + " " + desc)
            year = guess if guess and 1830 <= guess < OLD_CUTOFF else None
        artist = re.sub("<[^>]+>", "", (meta.get("Artist") or {}).get("value", "")).strip()[:80]
        out.append({
            "owner": artist or "Unknown photographer", "institution": "Wikimedia Commons",
            "title": re.sub("<[^>]+>", "", (meta.get("ImageDescription") or {}).get("value", ""))[:200]
                     or page["title"].replace("File:", "").rsplit(".", 1)[0],
            "year": year,
            "src": info.get("thumburl") or info.get("url"),
            "thumb": (info.get("thumburl") or "").replace("1000px", "400px") or info.get("url"),
            "credit": re.sub("<[^>]+>", "", (meta.get("Artist") or {}).get("value", ""))[:80],
            "license": (meta.get("LicenseShortName") or {}).get("value"),
            "link": info.get("descriptionurl"), "archive": "Wikimedia Commons",
        })
    return out


def commons_geo(lat, lon, radius=90):
    def fetch():
        data = net.get_json(COMMONS, {
            "action": "query", "list": "geosearch", "gscoord": f"{lat}|{lon}", "gsradius": radius,
            "gsnamespace": 6, "gslimit": 50, "format": "json", "origin": "*"})
        titles = [g["title"] for g in data.get("query", {}).get("geosearch", [])
                  if g["title"].lower().endswith((".jpg", ".jpeg", ".png", ".tif", ".tiff"))]
        return _commons_info(titles)
    rows = cache.cached(f"cgeo2:{lat:.5f},{lon:.5f}", 14 * cache.DAY, fetch)
    return [dict(r, match="nearby", score=1.8) for r in rows if r["year"] and r["year"] < OLD_CUTOFF]


def commons_text(term, kind, weight, city):
    words = CITY_WORDS.get(city) or []
    q = _phrase(term) + (f" {words[0]}" if words and words[0].lower() not in term.lower() else "")

    def fetch():
        data = net.get_json(COMMONS, {
            "action": "query", "list": "search", "srsearch": q + " filetype:bitmap",
            "srnamespace": 6, "srlimit": 30, "format": "json", "origin": "*"})
        return _commons_info([s["title"] for s in data.get("query", {}).get("search", [])])
    rows = cache.cached(f"ctext2:{q}", 14 * cache.DAY, fetch)
    return [dict(r, match=kind, score=weight, term=term) for r in rows if r["year"] and r["year"] < OLD_CUTOFF]


# ---------- Europeana (European museums, incl. colonial-era Asia) ----------

def europeana(term, kind, weight, city):
    words = CITY_WORDS.get(city) or []
    q = _phrase(term) + (f' AND "{words[0]}"' if words and words[0].lower() not in term.lower() else "")
    data = cache.cached(f"eu:{q}", 14 * cache.DAY, lambda: net.get_json(EUROPEANA, {
        "wskey": "api2demo", "query": q, "qf": "TYPE:IMAGE", "rows": 20, "profile": "standard"}))
    out = []
    for it in data.get("items", []):
        year = parse_year((it.get("year") or [None])[0])
        if not it.get("edmPreview") or (year and year >= OLD_CUTOFF):
            continue
        provider = (it.get("dataProvider") or ["Europeana"])[0]
        out.append({
            "owner": provider, "institution": "Europeana",
            "src": it["edmPreview"][0], "thumb": it["edmPreview"][0],
            "title": (it.get("title") or [""])[0][:200], "year": year,
            "credit": (it.get("dataProvider") or [""])[0],
            "license": (it.get("rights") or [""])[0].rstrip("/").rsplit("/", 2)[-2:][0] if it.get("rights") else None,
            "link": it.get("guid"), "archive": "Europeana",
            "match": kind, "score": weight - 0.3, "term": term,
        })
    return out


# ---------- Orchestration ----------

def rank(photos):
    seen, out = set(), []
    photos = sorted(photos, key=lambda p: -p.get("score", 1))     # keep the best-scored copy of duplicates
    for p in photos:
        key = (p.get("link") or p.get("src") or "").split("?")[0]
        if not p.get("src") or key in seen:
            continue
        seen.add(key)
        age_bonus = 0.6 if p.get("year") and p["year"] < 1930 else 0.3 if p.get("year") else 0
        p["score"] = round(p.get("score", 1) + age_bonus, 2)
        out.append(p)
    out.sort(key=lambda p: (-p["score"], p.get("year") or 9999))
    return out


def cap_per_archive(ranked, limit, per_archive=12):
    """Mix sources: no single archive or photographer fills the whole row."""
    counts, out, rest = {}, [], []
    for p in ranked:
        n = counts.get(p["archive"], 0)
        (out if n < per_archive else rest).append(p)
        counts[p["archive"]] = n + 1
    return (out + rest)[:limit]


SOURCE_DEADLINE = 7      # seconds; slow archives finish in the background and are cached for next time
_pool = ThreadPoolExecutor(16)


def verify(photos, limit):
    """Download + check every thumbnail (in parallel), drop broken ones,
    and point the app at our cached copies so previews load instantly."""
    owner_jobs = [_pool.submit(enrich_owner, p) for p in photos]
    futs = {_pool.submit(images.ok, p["thumb"]): p for p in photos if images.allowed(p.get("thumb") or "")}
    good = set()
    try:
        for f in as_completed(futs, timeout=8):
            if f.result():
                good.add(id(futs[f]))
    except FutTimeout:
        pass
    for j in owner_jobs:
        try:
            j.result(timeout=6)
        except Exception:
            pass
    out = []
    for p in photos:
        p["owner"] = p.get("owner") or "Unknown photographer"
        if id(p) not in good:
            continue
        p = dict(p, thumb=images.proxied(p["thumb"]),
                 src=images.proxied(p["src"]) or images.proxied(p["thumb"]),
                 fallback=images.proxied(p["thumb"]))
        out.append(p)
        if len(out) >= limit:
            break
    raw = {id(p): p for p in photos}
    for p in photos:                       # warm full-size copies in the background (hero + viewer)
        if id(p) in good:
            _pool.submit(images.get, p["src"])
    return out


def find_photos(facts, limit=30):
    lon, lat = facts["center"]
    city = facts.get("city")
    terms = search_terms(facts)
    jobs = [_pool.submit(commons_geo, lat, lon),
            _pool.submit(pastvu_near, lat, lon, [t[0] for t in terms])]
    building_terms = [t for t in terms if t[1] == "building"][:3]
    street_terms = [t for t in terms if t[1] == "street"][:3]
    for q, kind, w in terms:                       # Finna is fast: every combo
        if city == "helsinki" or kind == "building":
            jobs.append(_pool.submit(finna, q, kind, w, city))
    for coll in COLLECTIONS.get(city, []):         # curated photographers: every combo
        for q, kind, w in terms:
            jobs.append(_pool.submit(finna_collection, q, kind, w, coll))
    for q, kind, w in building_terms + (street_terms if city == "kuala_lumpur" else []):
        jobs.append(_pool.submit(commons_text, q, kind, w, city))
        jobs.append(_pool.submit(europeana, q, kind, w, city))

    results, complete = [], True
    try:
        for j in as_completed(jobs, timeout=SOURCE_DEADLINE):
            try:
                results += j.result()
            except Exception:
                pass
    except FutTimeout:
        complete = False
    candidates = cap_per_archive(rank(results), limit + 15)      # spare ones replace broken images
    chosen = chronological(verify(candidates, limit))           # relevance picks them, time orders them
    return {"terms": [t[0] for t in terms], "photos": chosen, "complete": complete}


def chronological(photos):
    """Oldest first, undated last. Stable, so equal years keep their relevance order."""
    return sorted(photos, key=lambda p: (p.get("year") is None, p.get("year") or 0))
