# Lintel

**Point your phone at a building. Hold for five seconds. Meet its past.**

Lintel turns a city walk into a collecting game. Aim at any building and it tells you when it was built,
who designed it and in what style, then shows old photos taken on that same street, sometimes more than a century ago.
Older buildings are rarer finds, from *Common* to *Legendary*.

Built for Helsinki and Kuala Lumpur. Works anywhere OpenStreetMap does.

---

## Features

- **Aim & discover:** GPS + compass work out which building you're facing; it lights up on a 3D map.
- **Hold to discover:** a 5-second hold fills a ring, then a collectible card reveals the building, its rarity and XP.
- **Then:** old photos of *this building*, *this street* and *nearby*, with a slider to travel through the years.
- **Facts with sources:** built, style, architect, floors, height, use, material, heritage status; each fact shows where it came from.
- **Collection:** every building you've found, styles collected, levels from *Passer-by* to *Keeper of Lintels*.
- **Hidden History (optional):** Claude searches old newspapers and archives for niche stories, with sources and confidence.
- **iPhone feel:** system fonts, frosted floating controls, bottom sheets, light & dark mode, reduced-motion and tap-to-discover options.

## Try it in 2 minutes (computer)

Needs Python 3.10+. No other installs for the core app.

```bash
git clone https://github.com/<your-username>/lintel.git
cd lintel
python3 server.py
```

Open <http://localhost:8787> and choose **Try the Simulator**:

- click the map to stand somewhere
- turn with **← →** (or rotate the map)
- press and hold **Hold** for 5 seconds
- **Helsinki** / **Kuala Lumpur** buttons jump to a good starting spot

## Try it on your phone

Phones only share GPS and compass with **https** pages, so open a free tunnel to your computer:

```bash
# install cloudflared once: https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/
cloudflared tunnel --url http://localhost:8787
```

Open the `https://….trycloudflare.com` address it prints, on your phone (Safari on iPhone, Chrome on Android).
Tap **Start Exploring**, allow **Location** and **Motion**, go outside and aim the top of your phone at a building.

Tips: wrong building lighting up? Move the phone in a figure-8 to calibrate the compass.
On iPhone, **Share → Add to Home Screen** opens it full-screen like an app.
Anyone with the tunnel address can use the app while it runs; press Ctrl+C to close it.

## Optional: Hidden History with Claude

Without this, the section simply doesn't appear. To turn it on:

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
.venv/bin/python server.py
```

Uses Claude Opus 5.6 with web search and web fetch (your Console organization needs 30-day data retention).
Each building is researched once and saved. Public safety limits: `LINTEL_DIG_PER_IP` (default 5) and
`LINTEL_DIG_PER_DAY` (default 60) new researches per day. Set `LINTEL_DIG=off` to disable it entirely.

## How it works

```
phone ── GPS + compass ──► which building? (ray cast against OSM footprints, in the browser)
   │
   └──► Python server ──► facts:  OpenStreetMap · Wikidata · Wikipedia · Helsinki building register
                      ──► photos: PastVu · Finna (+ Simo Rista collection) · Wikimedia Commons · Europeana
                      ──► story:  Claude + web search (optional)
                      ──► every answer and image cached locally, so repeat visits are instant
```

- **Every word combination:** photo search tries each building name (local languages too) × address × street,
  including Swedish street names in Helsinki and colonial-era street names in Kuala Lumpur (Batu Road, Mountbatten Road…).
- **No broken previews:** the server downloads and checks each photo before the phone sees it, then serves its own copy.
- **No build step:** Python standard library + plain JavaScript modules. MapLibre map with OpenFreeMap tiles.

| Path | What |
|---|---|
| `server.py` | web server and API (`/api/buildings`, `/api/building`, `/api/photos`, `/api/dig`, `/img`) |
| `lintel/` | data sources, photo search, caching, Claude research |
| `static/` | the app (HTML, CSS, JS) |
| `tests/` | unit tests |

## Photo ownership & credits

**I do not own any of the photographs shown in Lintel.** Every photograph belongs to its photographer and
the archive or museum that holds it. Lintel only links to and displays them from their original archives
(PastVu, Finna incl. Simo Rista / Helsinki City Museum, Wikimedia Commons, Europeana) and stores none of them in this repository.

Wherever a photo appears in the app (preview tiles, the building header, the full-screen viewer, the discovery
card and the collection), it is credited to its rightful owner, with the holding archive, the licence when known,
and a link to the original record.

If you use, share or screenshot a photograph from Lintel, **always credit its owner** exactly as shown in the app
and follow the licence on the original record. If the licence is unclear, ask the holding archive before reusing it.
If you own a photograph and want its credit corrected or the photo removed, open an issue.

## Data, credits and licences

| Source | Used for | Licence |
|---|---|---|
| [OpenStreetMap](https://www.openstreetmap.org/copyright) | building outlines, names, addresses | ODbL |
| [Wikidata](https://www.wikidata.org) / [Wikipedia](https://www.wikipedia.org) | year, architect, style, heritage, summaries | CC0 / CC BY-SA |
| [City of Helsinki](https://hri.fi) | building register, protected buildings | CC BY 4.0 |
| [PastVu](https://pastvu.com) | geotagged historical photos | per photo, linked |
| [Finna](https://finna.fi) incl. Simo Rista / Helsinki City Museum | historical photos | per photo, shown (many public domain) |
| [Wikimedia Commons](https://commons.wikimedia.org) · [Europeana](https://www.europeana.eu) | historical photos | per photo, shown |
| [OpenFreeMap](https://openfreemap.org) · [MapLibre](https://maplibre.org) | map tiles and rendering | open source |

Photos are always shown with their owner, licence and a link to the original record (see *Photo ownership & credits*).

## Privacy & safety

- No accounts, no tracking. Your position is used only to ask for nearby buildings; your collection lives in your phone's browser storage.
- The image proxy only fetches from the listed archive hosts (redirects included), with size and type checks.
- Error messages never expose server details; credentials stay on the server and are never sent to the browser.
- No API keys or personal data are stored in this repository.

## Tests

```bash
python3 -m unittest discover -s tests -t .   # facts, rarity, photo search terms, ranking, PastVu
node --test tests/geo.test.mjs               # which-building-am-I-facing geometry
```

## Known limits & next steps

- Compass accuracy varies by phone; dense streets can light up the neighbour. Next: let photos of the street help confirm the target.
- Kuala Lumpur has thinner open data than Helsinki; Hidden History fills the gap.
- Next ideas: walking quests ("find three Jugendstil buildings"), photo overlays you line up with the real street, shared city leaderboards.

## Licence

[MIT](LICENSE)
