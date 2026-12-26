import { findTarget, smoothHeading, distanceM, levelFor, titleFor } from "./geo.js";

/* ---------------- state ---------------- */
const HOLD_MS = 5000;
const START = { helsinki: [24.9441, 60.1700], kl: [101.6941, 3.1478] };   // Ateneum / Merdeka Square
const RARITY_COLOR = { 1: "#8E8E93", 2: "#34C759", 3: "#0A84FF", 4: "#AF52DE", 5: "#FF9F0A" };
const store = {
  get: (k, d) => { try { return JSON.parse(localStorage.getItem("lintel." + k)) ?? d; } catch { return d; } },
  set: (k, v) => localStorage.setItem("lintel." + k, JSON.stringify(v)),
};
const S = {
  pos: null, acc: null, heading: null, sim: false, follow: true,
  buildings: new Map(), fetchedAt: null, fetching: false,
  target: null, mapReady: false,
  collection: store.get("collection", {}),
  xp: store.get("xp", 0),
  settings: store.get("settings", { tapToDiscover: false }),
  cards: new Map(), photos: new Map(),
};
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const safeUrl = (u) => (/^https?:\/\//i.test(u || "") ? u : null);
const imgUrl = (u) => (/^\/img\?u=/.test(u || "") || safeUrl(u) ? u : null);
// <img> (not CSS backgrounds) so a failed load is detected: fall back, then hide
window.lintelImgFail = (el) => {
  const fb = el.dataset.fallback;
  if (fb && el.src.indexOf(fb) === -1) { el.src = fb; return; }
  const box = el.closest("[data-hide-on-fail]"); if (box) box.remove(); else el.style.visibility = "hidden";
};
const img = (u, { alt = "", cls = "", eager = false, fallback = "" } = {}) => imgUrl(u)
  ? `<img class="${cls}" src="${esc(u)}" alt="${esc(alt)}" decoding="async" ${eager ? 'fetchpriority="high"' : 'loading="lazy"'} ${fallback ? `data-fallback="${esc(fallback)}"` : ""} onerror="lintelImgFail(this)">`
  : "";
// Every photo is credited to its owner wherever it is shown.
const ownerOf = (p) => (p && (p.owner || "Unknown photographer")) || "";
const creditLine = (p) => p ? `Photo: ${ownerOf(p)}${p.institution && p.institution !== ownerOf(p) ? ` · ${p.institution}` : ""}` : "";
const warm = new Set();
function preload(urls) { for (const u of urls) if (imgUrl(u) && !warm.has(u)) { warm.add(u); const i = new Image(); i.decoding = "async"; i.src = u; } }
const cssUrl = (u) => (imgUrl(u) ? `url("${u.replace(/["\\\n]/g, "")}")` : "none");
const vibrate = (p) => navigator.vibrate && navigator.vibrate(p);

/* ---------------- API ---------------- */
async function api(path, opts) {
  const r = await fetch(path, opts);
  const data = await r.json().catch(() => ({ message: `Server answered ${r.status}` }));
  if (!r.ok) throw Object.assign(new Error(data.message || `Request failed (${r.status})`), { data });
  return data;
}
function getCard(id) {
  if (!S.cards.has(id)) S.cards.set(id, api(`/api/building?id=${encodeURIComponent(id)}`)
    .then((c) => { if (c.image) preload([c.image]); return c; })
    .catch((e) => { S.cards.delete(id); throw e; }));
  return S.cards.get(id);
}
function getPhotos(id) {
  if (!S.photos.has(id)) S.photos.set(id, api(`/api/photos?id=${encodeURIComponent(id)}`)
    .then((d) => { preload(d.photos.slice(0, 8).map((p) => p.thumb)); if (d.photos[0]) preload([d.photos[0].src]); if (!d.complete) setTimeout(() => S.photos.delete(id), 15000); return d; })
    .catch((e) => { S.photos.delete(id); throw e; }));
  return S.photos.get(id);
}

S.config = { dig: false };
api("/api/config").then((c) => (S.config = c)).catch(() => {});

/* ---------------- toast ---------------- */
let toastTimer;
function toast(msg, ms = 3200) {
  const t = $("toast");
  t.textContent = msg; t.hidden = false;
  clearTimeout(toastTimer); toastTimer = setTimeout(() => (t.hidden = true), ms);
}

/* ---------------- map ---------------- */
const dark = matchMedia("(prefers-color-scheme: dark)").matches;
const map = new maplibregl.Map({
  container: "map",
  style: `https://tiles.openfreemap.org/styles/${dark ? "dark" : "positron"}`,
  center: START.helsinki, zoom: 17.2, pitch: 55, bearing: 0,
  attributionControl: { compact: true },
  canvasContextAttributes: { preserveDrawingBuffer: location.search.includes("shot") },   // headless screenshots
});
const meEl = document.createElement("div");
meEl.className = "me"; meEl.innerHTML = '<div class="cone" id="cone"></div><div class="dot"></div>';
meEl.setAttribute("aria-hidden", "true");
const meMarker = new maplibregl.Marker({ element: meEl, rotationAlignment: "map", pitchAlignment: "map" });

map.on("load", () => {
  map.addSource("blds", { type: "geojson", data: fc([]), promoteId: "bid" });
  map.addSource("ray", { type: "geojson", data: fc([]) });
  map.addLayer({
    id: "blds-3d", type: "fill-extrusion", source: "blds",
    paint: {
      "fill-extrusion-color": ["case",
        ["boolean", ["feature-state", "target"], false], "#0A84FF",
        ["has", "rc"], ["get", "rc"],
        dark ? "#3A3A3C" : "#D1D1D6"],
      "fill-extrusion-height": ["get", "h"],
      "fill-extrusion-opacity": 0.82,
    },
  });
  map.addLayer({
    id: "blds-edge", type: "line", source: "blds",
    filter: ["has", "rc"], paint: { "line-color": ["get", "rc"], "line-width": 2 },
  });
  map.addLayer({
    id: "ray", type: "line", source: "ray",
    paint: { "line-color": "#0A84FF", "line-width": 3, "line-dasharray": [1, 1.5], "line-opacity": 0.9 },
  });
  S.mapReady = true;
  refreshBuildingsLayer();
  if (S.pos) update();
});
map.on("dragstart", () => { if (!S.sim) S.follow = false; });
map.on("rotate", () => { if (S.sim) { S.heading = (map.getBearing() + 360) % 360; schedule(); } });
map.on("click", (e) => {
  if (!S.sim) return;
  setPosition([e.lngLat.lng, e.lngLat.lat], 5);
});

const fc = (features) => ({ type: "FeatureCollection", features });
function heightOf(b) {
  const lv = parseFloat(b.tags?.["building:levels"]); const h = parseFloat(b.tags?.height);
  return h || (lv ? lv * 3.3 : 10);
}
function refreshBuildingsLayer() {
  if (!S.mapReady) return;
  const feats = [];
  for (const b of S.buildings.values()) {
    const owned = S.collection[b.id];
    feats.push({ type: "Feature", geometry: { type: "Polygon", coordinates: b.rings },
      properties: { bid: b.id, h: heightOf(b), ...(owned ? { rc: RARITY_COLOR[owned.tier] } : {}) } });
  }
  map.getSource("blds").setData(fc(feats));
  if (S.target) map.setFeatureState({ source: "blds", id: S.target.building.id }, { target: true });
}

/* ---------------- location + compass ---------------- */
async function loadBuildings(force) {
  if (!S.pos || S.fetching) return;
  if (!force && S.fetchedAt && distanceM(S.pos, S.fetchedAt) < 120) return;
  S.fetching = true;
  const at = S.pos;
  try {
    const data = await api(`/api/buildings?lat=${at[1]}&lon=${at[0]}`);
    for (const b of data.buildings) S.buildings.set(b.id, b);
    S.fetchedAt = at;
    refreshBuildingsLayer();
    schedule();
  } catch (e) {
    toast(`Couldn't load buildings: ${e.message}`);
  } finally { S.fetching = false; }
}

function setPosition(lonlat, acc) {
  S.pos = lonlat; S.acc = acc;
  meMarker.setLngLat(lonlat); if (!meMarker._map) meMarker.addTo(map);
  if (S.sim) map.easeTo({ center: lonlat, duration: 500 });
  loadBuildings();
  schedule();
}

function startGeolocation() {
  if (!("geolocation" in navigator)) return enterSim("This browser has no location access.");
  navigator.geolocation.watchPosition(
    (p) => { if (!S.sim) setPosition([p.coords.longitude, p.coords.latitude], p.coords.accuracy); },
    (err) => enterSim(err.code === 1 ? "Location is off for this site." : "Can't get your location right now."),
    { enableHighAccuracy: true, maximumAge: 2000, timeout: 20000 },
  );
}

let gotHeading = false;
function onOrientation(e) {
  let h = null;
  if (typeof e.webkitCompassHeading === "number") h = e.webkitCompassHeading;              // iOS
  else if (e.absolute && typeof e.alpha === "number") h = (360 - e.alpha) % 360;            // Android
  if (h == null || S.sim) return;
  h = (h + (screen.orientation?.angle || 0) + 360) % 360;
  gotHeading = true;
  S.heading = smoothHeading(S.heading, h);
  schedule();
}
async function startCompass() {
  try {
    if (typeof DeviceOrientationEvent !== "undefined" && typeof DeviceOrientationEvent.requestPermission === "function") {
      const res = await DeviceOrientationEvent.requestPermission();               // iOS: must run inside the tap
      if (res !== "granted") return toast("Compass is off. Rotate the map with two fingers to aim instead.", 5000);
    }
  } catch { /* desktop browsers throw; fine */ }
  addEventListener("deviceorientationabsolute", onOrientation);
  addEventListener("deviceorientation", onOrientation);
  setTimeout(() => {
    if (!gotHeading && !S.sim) {
      toast("No compass on this device. Rotate the map to aim.", 5000);
      S.manualHeading = true;
    }
  }, 3500);
}
map.on("rotate", () => { if (S.manualHeading && !S.sim) { S.heading = (map.getBearing() + 360) % 360; schedule(); } });

function enterSim(reason) {
  if (S.sim) return;
  S.sim = true;
  $("sim").hidden = false;
  if (reason) toast(`${reason} Simulator is on.`, 4500);
  S.heading = (map.getBearing() + 360) % 360;
  if (!S.pos) setPosition(START.helsinki, 5);
}

addEventListener("keydown", (e) => {
  if (!S.sim || e.target.closest("input,textarea") || !$("sheet").hidden) return;
  if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
    e.preventDefault();
    map.easeTo({ bearing: map.getBearing() + (e.key === "ArrowLeft" ? -12 : 12), duration: 180 });
  }
});
document.querySelectorAll("[data-jump]").forEach((b) => b.addEventListener("click", () => {
  const p = START[b.dataset.jump]; S.buildings.clear(); S.fetchedAt = null;
  map.jumpTo({ center: p }); setPosition(p, 5);
}));

/* ---------------- targeting loop ---------------- */
let raf = 0;
function schedule() { if (!raf) raf = requestAnimationFrame(() => { raf = 0; update(); }); }

function update() {
  if (!S.pos) return;
  if (S.heading != null) $("cone").style.transform = `rotate(${S.heading}deg)`;
  if (!S.sim && S.follow && S.mapReady) {
    map.easeTo({ center: S.pos, bearing: S.manualHeading ? map.getBearing() : (S.heading ?? map.getBearing()), duration: 300 });
  }
  const near = [...S.buildings.values()].filter((b) => distanceM(b.center, S.pos) < 260);
  const hit = S.heading == null ? null : findTarget(near, S.pos, S.heading);
  const prevId = S.target?.building.id, nextId = hit?.building.id;
  if (prevId !== nextId) {
    if (holding) cancelHold();
    if (prevId && S.mapReady) map.setFeatureState({ source: "blds", id: prevId }, { target: false });
    if (nextId && S.mapReady) map.setFeatureState({ source: "blds", id: nextId }, { target: true });
    if (nextId) vibrate(6);
  }
  S.target = hit;
  if (prevId !== nextId) {
    clearTimeout(S.prefetchTimer);
    if (nextId) S.prefetchTimer = setTimeout(() => { getCard(nextId).catch(() => {}); getPhotos(nextId).catch(() => {}); }, 600);
  }
  if (S.mapReady) {
    const r = (S.heading ?? 0) * Math.PI / 180, d = hit ? hit.distance : 0;
    const end = [S.pos[0] + (Math.sin(r) * d) / (Math.cos(S.pos[1] * Math.PI / 180) * 111320), S.pos[1] + (Math.cos(r) * d) / 110540];
    map.getSource("ray").setData(fc(hit ? [{ type: "Feature", geometry: { type: "LineString", coordinates: [S.pos, end] } }] : []));
  }
  renderTarget();
}

function renderTarget() {
  const btn = $("discover"), name = $("target-name"), sub = $("target-sub"), label = $("discover-label");
  const t = S.target;
  if (!t) {
    name.textContent = S.heading == null ? "Waiting for compass…" : "Point at a building";
    sub.textContent = S.fetching ? "Loading buildings nearby…" : (S.sim ? "Turn with ← → or rotate the map" : "Turn slowly until one lights up");
    btn.disabled = true; btn.classList.remove("known"); label.textContent = "Hold";
    return;
  }
  const b = t.building, owned = S.collection[b.id];
  const nm = b.name || (b.tags?.["addr:street"] ? `${b.tags["addr:street"]} ${b.tags["addr:housenumber"] || ""}`.trim() : "Unnamed building");
  name.innerHTML = esc(nm) + (owned ? ` <span class="chip r${owned.tier}">${esc(owned.label)}</span>` : "");
  sub.textContent = `${Math.round(t.distance)} m ahead` + (owned ? " · in your collection" : " · undiscovered");
  btn.disabled = false;
  btn.classList.toggle("known", !!owned);
  btn.style.setProperty("--rc", owned ? RARITY_COLOR[owned.tier] : "");
  if (!holding) label.textContent = owned ? "Open" : (S.settings.tapToDiscover ? "Tap" : "Hold");
  btn.setAttribute("aria-label", owned ? `Open ${nm}` : `Hold to discover ${nm}`);
}

/* ---------------- hold to discover ---------------- */
let holding = false, holdStart = 0, holdRaf = 0, holdId = null, lastTick = 0;
const setP = (p) => { $("discover").style.setProperty("--p", p); $("vignette").style.setProperty("--p", p * 0.9); };

function beginHold() {
  const t = S.target; if (!t) return;
  const id = t.building.id;
  if (S.collection[id]) return openCard(id);
  getCard(id).catch(() => {}); getPhotos(id).catch(() => {});          // fetch while they hold
  if (S.settings.tapToDiscover) return discover(id);
  holding = true; holdId = id; holdStart = performance.now(); lastTick = 0;
  $("discover").classList.add("holding");
  const step = (now) => {
    if (!holding) return;
    const p = Math.min(1, (now - holdStart) / HOLD_MS);
    setP(p);
    const left = Math.ceil((HOLD_MS - (now - holdStart)) / 1000);
    $("discover-label").textContent = left > 0 ? left : "✓";
    const sec = Math.floor((now - holdStart) / 1000);
    if (sec > lastTick) { lastTick = sec; vibrate(12); }
    if (p >= 1) { endHold(); discover(id); return; }
    holdRaf = requestAnimationFrame(step);
  };
  holdRaf = requestAnimationFrame(step);
}
function endHold() {
  holding = false; cancelAnimationFrame(holdRaf);
  $("discover").classList.remove("holding");
  setP(0); renderTarget();
}
function cancelHold() {
  if (!holding) return;
  const elapsed = performance.now() - holdStart;
  endHold();
  if (elapsed > 400 && elapsed < HOLD_MS) toast("Keep holding for 5 seconds to discover it.", 2000);
}
const btn = $("discover");
btn.addEventListener("pointerdown", (e) => { e.preventDefault(); btn.setPointerCapture?.(e.pointerId); beginHold(); });
btn.addEventListener("pointerup", cancelHold);
btn.addEventListener("pointercancel", cancelHold);
btn.addEventListener("contextmenu", (e) => e.preventDefault());
btn.addEventListener("keydown", (e) => { if ((e.key === " " || e.key === "Enter") && !e.repeat) { e.preventDefault(); beginHold(); } });
btn.addEventListener("keyup", (e) => { if (e.key === " " || e.key === "Enter") cancelHold(); });

/* ---------------- discovery + XP ---------------- */
function addXp(n) {
  const before = levelFor(S.xp).level;
  S.xp += n; store.set("xp", S.xp); renderHud();
  return levelFor(S.xp).level > before;
}
function renderHud() {
  const { level, into, span } = levelFor(S.xp);
  $("hud-level").textContent = level;
  $("hud-title").textContent = titleFor(level);
  $("hud-xp").textContent = `${S.xp} XP`;
  $("hud-fill").style.width = `${(into / span) * 100}%`;
  $("hud-bar").setAttribute("aria-valuenow", Math.round((into / span) * 100));
}

async function discover(id) {
  vibrate([30, 60, 90]);
  const reveal = $("reveal");
  reveal.hidden = false;
  reveal.innerHTML = '<div class="ai-note" style="color:#fff"><span class="spinner"></span> Reading the archives…</div>';
  let card;
  try { card = await getCard(id); } catch (e) {
    reveal.hidden = true; return toast(`Couldn't read this building: ${e.message}`);
  }
  const styles = new Set(Object.values(S.collection).map((c) => c.style).filter(Boolean));
  const style = card.style?.value?.split(",")[0].trim() || null;
  const newStyle = style && !styles.has(style);
  const year = card.built?.value ?? null;
  S.collection[id] = {
    id, name: card.name, year, tier: card.rarity.tier, label: card.rarity.label, style,
    architect: card.architect?.value || null, city: card.city, center: card.center,
    thumb: card.image || null, thumbCredit: card.image ? (card.image_credit ? creditLine(card.image_credit) : "Photo: Wikimedia Commons") : null,
    at: Date.now(), photoBonus: false, digBonus: false,
  };
  store.set("collection", S.collection);
  const gained = card.rarity.xp + (newStyle ? 25 : 0);
  const levelUp = addXp(gained);
  refreshBuildingsLayer(); renderTarget(); renderCollection();

  const { level } = levelFor(S.xp);
  reveal.style.setProperty("--rc", RARITY_COLOR[card.rarity.tier]);
  reveal.innerHTML = `
    <div class="rcard r${card.rarity.tier}">
      <div class="ph">${img(card.image, { eager: true })}</div>
      ${card.image ? `<div class="credit">${esc(card.image_credit ? creditLine(card.image_credit) : "Photo: Wikimedia Commons")}</div>` : ""}
      <div class="body">
        <div class="tier">${esc(card.rarity.label.toUpperCase())}</div>
        <h2 id="reveal-name">${esc(card.name)}</h2>
        <div class="yr">${esc([year && `Built ${year}`, card.architect?.value].filter(Boolean).join(" · ") || "Year unknown")}</div>
        <div class="xp">+${gained} XP</div>
        <div class="lvl">${levelUp ? `Level up! <b>Level ${level} · ${esc(titleFor(level))}</b>` : `Level ${level} · ${esc(titleFor(level))}`}${newStyle ? `<br>New style collected: <b>${esc(style)}</b> +25` : ""}</div>
        <button class="btn-prominent" id="reveal-open" type="button">See Its Story</button>
        <button class="btn-plain" id="reveal-close" type="button">Keep Exploring</button>
      </div>
    </div>`;
  sparks(RARITY_COLOR[card.rarity.tier], 14 + card.rarity.tier * 8);
  $("reveal-open").focus();
  $("reveal-open").onclick = () => { reveal.hidden = true; openCard(id); };
  $("reveal-close").onclick = () => { reveal.hidden = true; };
  getPhotos(id).then((p) => awardPhotos(id, p)).catch(() => {});
}

function awardPhotos(id, p) {
  const entry = S.collection[id];
  if (!entry || entry.photoBonus) return;
  const n = p.photos.length; if (!n) return;
  entry.photoBonus = true;
  const first = p.photos.find((x) => x.match === "building") || p.photos[0];
  if ((!entry.thumb || !entry.thumb.startsWith("/img")) && first) { entry.thumb = first.thumb; entry.thumbCredit = creditLine(first); }
  store.set("collection", S.collection);
  const bonus = Math.min(30, n * 5);
  addXp(bonus);
  toast(`${n} old photo${n > 1 ? "s" : ""} found · +${bonus} XP`);
  renderCollection();
}

function sparks(color, n) {
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  for (let i = 0; i < n; i++) {
    const s = document.createElement("span");
    s.className = "spark";
    const a = Math.random() * Math.PI * 2, d = 120 + Math.random() * 220;
    s.style.cssText = `left:50%;top:42%;background:${i % 3 ? color : "#fff"};--dx:${Math.cos(a) * d}px;--dy:${Math.sin(a) * d}px;animation-delay:${Math.random() * 0.15}s`;
    document.body.appendChild(s); setTimeout(() => s.remove(), 1500);
  }
}

/* ---------------- sheet ---------------- */
const sheet = $("sheet"), scrim = $("scrim");
const DETENT = { medium: () => innerHeight * 0.94 - innerHeight * 0.58, large: () => 0 };
function showSheet(detent = "medium") {
  sheet.hidden = false; scrim.hidden = false;
  requestAnimationFrame(() => sheet.style.setProperty("--y", `${DETENT[detent]()}px`));
  sheet.dataset.detent = detent;
}
function hideSheet() {
  sheet.style.setProperty("--y", "100%"); scrim.hidden = true;
  setTimeout(() => { sheet.hidden = true; }, 380);
}
$("sheet-close").onclick = hideSheet;
scrim.onclick = hideSheet;
addEventListener("keydown", (e) => { if (e.key === "Escape") { if (!$("viewer").hidden) closeViewer(); else if (!sheet.hidden) hideSheet(); } });
(() => {   // drag the grabber between detents, or down to dismiss
  let y0 = 0, base = 0, dy = 0;
  const g = $("grabber");
  g.addEventListener("pointerdown", (e) => {
    y0 = e.clientY; base = DETENT[sheet.dataset.detent || "medium"](); dy = 0;
    sheet.classList.add("dragging"); g.setPointerCapture(e.pointerId);
  });
  g.addEventListener("pointermove", (e) => {
    if (!sheet.classList.contains("dragging")) return;
    dy = e.clientY - y0; sheet.style.setProperty("--y", `${Math.max(0, base + dy)}px`);
  });
  const end = () => {
    if (!sheet.classList.contains("dragging")) return;
    sheet.classList.remove("dragging");
    const y = base + dy;
    if (y > innerHeight * 0.55) return hideSheet();
    showSheet(y < DETENT.medium() / 2 ? "large" : "medium");
  };
  g.addEventListener("pointerup", end); g.addEventListener("pointercancel", end);
  $("sheet-body").addEventListener("scroll", () => { if (sheet.dataset.detent === "medium" && $("sheet-body").scrollTop > 40) showSheet("large"); });
})();

const fact = (k, f) => f ? `<li><span class="k">${k}</span><span class="v">${esc(f.value)}<small>${esc(f.source)}</small></span></li>` : "";

async function openCard(id) {
  const body = $("sheet-body");
  body.innerHTML = `<div class="hero skeleton"></div><h2 id="sheet-title">Loading…</h2><p class="subtitle">Reading OpenStreetMap, Wikidata and local registers</p>`;
  body.scrollTop = 0;
  showSheet("medium");
  let c;
  try { c = await getCard(id); } catch (e) {
    body.innerHTML = `<h2 id="sheet-title">Couldn't load this building</h2><p class="subtitle">${esc(e.message)}</p><button class="btn-prominent" id="retry">Try Again</button>`;
    return ($("retry").onclick = () => openCard(id));
  }
  const owned = S.collection[id];
  const sub = [c.built && `Built ${c.built.value}`, c.architect?.value, c.address].filter(Boolean).join(" · ");
  body.innerHTML = `
    <figure class="hero" id="hero">${img(c.image, { eager: true, alt: c.name })}${c.image ? `<figcaption>${esc(c.image_credit ? creditLine(c.image_credit) : "Photo: Wikimedia Commons")}</figcaption>` : ""}</figure>
    <div class="title-row">
      <h2 id="sheet-title">${esc(c.name)}</h2>
      ${owned ? `<span class="chip r${c.rarity.tier}" style="margin-top:12px">${esc(c.rarity.label)}</span>` : ""}
    </div>
    <p class="subtitle">${esc(sub || "Details unknown so far")}</p>
    ${c.heritage?.length ? `<div class="chips" style="margin-top:8px">${c.heritage.map((h) => `<span class="chip r5">${esc(h.charAt(0).toUpperCase() + h.slice(1))}</span>`).join("")}</div>` : ""}

    <h3>Then</h3>
    <div class="then-row" id="then-row">${'<div class="ptile"><div class="img skeleton"></div></div>'.repeat(3)}</div>
    <p class="foot" id="then-foot">Searching PastVu, Finna, Wikimedia Commons and Europeana by location, name and street…</p>

    <h3>Facts</h3>
    <ul class="grouped">
      ${fact("Built", c.built)}
      ${c.demolished ? fact("Demolished", { value: c.demolished, source: "Wikidata" }) : ""}
      ${fact("Style", c.style)}
      ${fact("Architect", c.architect)}
      ${fact("Floors", c.floors)}
      ${fact("Height", c.height_m && { value: `${Math.round(c.height_m.value)} m`, source: c.height_m.source })}
      ${fact("Use", c.use)}
      ${fact("Material", c.material)}
      ${c.occupants?.length ? fact("Occupants", { value: c.occupants.join(", "), source: "Wikidata" }) : ""}
      ${fact("Address", c.address && { value: c.address + (c.address_sv ? ` / ${c.address_sv}` : ""), source: "OpenStreetMap" })}
    </ul>
    <p class="foot">Sources: ${esc(c.sources.join(", "))}</p>

    ${c.wikipedia ? `<h3>Story</h3><div class="prose"><p style="margin:0 0 8px">${esc(c.wikipedia.extract)}</p>
      ${safeUrl(c.wikipedia.url) ? `<a href="${esc(c.wikipedia.url)}" target="_blank" rel="noopener">Read on Wikipedia</a>` : ""}</div>` : ""}

    ${S.config.dig || S.digs?.[id] ? `<h3>Hidden History</h3>
    <div id="dig">
      <button class="btn-prominent" id="dig-btn" type="button">Dig Deeper</button>
      <p class="foot">Searches old newspapers and museum archives. Takes about a minute.${owned && !owned.digBonus ? " +15 XP." : ""}</p>
    </div>` : ""}`;
  if ($("dig-btn")) $("dig-btn").onclick = () => runDig(id);
  if (S.digs?.[id]) renderDig(id, S.digs[id]);
  try { renderPhotos(id, c, await getPhotos(id)); } catch (e) {
    $("then-row").innerHTML = ""; $("then-foot").textContent = `Couldn't search the photo archives: ${e.message}`;
  }
}

function renderPhotos(id, c, data) {
  const row = $("then-row"); if (!row) return;
  const photos = byYear(data.photos);                 // always oldest → newest, undated last
  if (owned(id)) awardPhotos(id, data);
  if (!photos.length) {
    row.innerHTML = "";
    $("then-foot").textContent = "No old photos found for this building yet. Dig Deeper may still find stories.";
    return;
  }
  const label = { building: "This building", street: "This street", nearby: "Nearby" };
  row.innerHTML = photos.map((p, i) => `
    <button class="ptile" type="button" data-i="${i}" data-hide-on-fail aria-label="${esc(`${p.year || "Undated"}: ${p.title}`)}">
      <div class="img">${img(p.thumb, { eager: i < 4 })}</div>
      <div class="yr">${esc(p.year || "Undated")}</div>
      <div class="mt">${esc(label[p.match] || "")}</div>
      <div class="mt owner">${esc(creditLine(p))}</div>
    </button>`).join("");
  row.querySelectorAll(".ptile").forEach((t) => (t.onclick = () => openViewer(photos, +t.dataset.i)));
  const hero = $("hero");
  const best = photos.find((p) => p.match === "building") || photos[0];
  if (hero && best) {
    hero.innerHTML = img(best.src, { eager: true, alt: best.title, fallback: best.fallback }) +
      `<figcaption>${esc(best.year || "Undated")} · ${esc(creditLine(best))}</figcaption>`;
  }
  $("then-foot").textContent = `${photos.length} old photos matched by location, name and street. Every photo belongs to its photographer and archive, not to Lintel. Tap one for the full credit, licence and original.`;
}
const owned = (id) => S.collection[id];

/* ---------------- dig deeper ---------------- */
S.digs = {};
async function runDig(id) {
  const box = $("dig");
  box.innerHTML = `<div class="ai-note"><span class="spinner"></span> Searching archives, old newspapers and heritage registers…</div>`;
  try {
    const d = await api("/api/dig", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id }) });
    S.digs[id] = d;
    const entry = S.collection[id];
    if (entry && !entry.digBonus) { entry.digBonus = true; store.set("collection", S.collection); addXp(15); toast("Hidden history found · +15 XP"); }
    renderDig(id, d);
  } catch (e) {
    if (e.data?.error === "unavailable") { S.config.dig = false; box.closest("#dig")?.previousElementSibling?.remove(); box.remove(); return; }
    box.innerHTML = `<p class="prose">${esc(e.message)}</p><button class="btn-plain" id="dig-retry" type="button">Try Again</button>`;
    $("dig-retry").onclick = () => runDig(id);
  }
}
function renderDig(id, d) {
  const box = $("dig"); if (!box) return;
  const stories = (d.stories || []).map((s) => `
    <article class="story">
      <div class="story-top">
        ${s.year ? `<span class="story-year">${esc(s.year)}</span>` : ""}
        <span class="chip conf-${esc(s.confidence || "low")}">${esc(s.confidence || "low")} confidence</span>
      </div>
      <h4>${esc(s.title)}</h4>
      <p>${esc(s.text)}</p>
      ${safeUrl(s.source_url) ? `<a class="src" href="${esc(s.source_url)}" target="_blank" rel="noopener">${esc(s.source_name || "Source")}</a>` : `<span class="src">${esc(s.source_name || "")}</span>`}
    </article>`).join("");
  const names = (d.names_over_time || []).map((n) => `${esc(n.name)}${n.from ? ` (${esc(n.from)})` : ""}`).join(" → ");
  box.innerHTML = `
    ${d.headline ? `<p class="headline">${esc(d.headline)}</p>` : ""}
    ${d.summary ? `<p class="prose" style="margin-bottom:12px">${esc(d.summary)}</p>` : ""}
    ${stories}
    ${names ? `<p class="foot"><b>Names over time:</b> ${names}</p>` : ""}
    <p class="foot">Researched by Claude with web search${d.cached ? " (saved earlier)" : ""}. AI can make mistakes: check the sources. ${d.searched ? `Searched: ${esc(d.searched)}` : ""}</p>`;
}

/* ---------------- photo viewer (travel through time) ---------------- */
let vPhotos = [], vIdx = 0;
const byYear = (list) => [...list].sort((a, b) => (a.year == null) - (b.year == null) || (a.year || 0) - (b.year || 0));
function openViewer(photos, i) {
  vPhotos = byYear(photos);
  vIdx = vPhotos.indexOf(photos[i]);
  const v = $("viewer"); v.hidden = false;
  renderViewer();
  v.querySelector(".close-btn").focus();
}
function closeViewer() { $("viewer").hidden = true; }
function renderViewer() {
  const p = vPhotos[vIdx], v = $("viewer");
  const years = vPhotos.map((x) => x.year).filter(Boolean);
  const label = { building: "This building", street: "This street", nearby: "Nearby" }[p.match] || "";
  v.innerHTML = `
    <div class="viewer-top">
      <span class="viewer-count">${vIdx + 1} of ${vPhotos.length}</span>
      <button class="close-btn" type="button" aria-label="Close photo"><svg viewBox="0 0 24 24"><path d="M7 7l10 10M17 7 7 17"/></svg></button>
    </div>
    <div class="viewer-img" id="vimg">${img(p.src, { eager: true, alt: p.title, fallback: p.fallback || p.thumb })}</div>
    <div class="viewer-info">
      <div class="match">${esc(label)}</div>
      <div class="viewer-year">${esc(p.year || "Undated")}</div>
      <div class="viewer-title">${esc(p.title)}</div>
      <div class="viewer-credit"><b>${esc(creditLine(p))}</b>${p.license ? ` · Licence: ${esc(p.license)}` : " · Licence: see original"}
        ${safeUrl(p.link) ? `<br><a href="${esc(p.link)}" target="_blank" rel="noopener">View in ${esc(p.archive)}</a>` : ""}
        ${safeUrl(p.original) ? ` · <a href="${esc(p.original)}" target="_blank" rel="noopener">Original source</a>` : ""}
        <br>Lintel does not own this photograph. Credit the owner above when sharing it.</div>
      <input class="timeline" id="timeline" type="range" min="0" max="${vPhotos.length - 1}" value="${vIdx}" aria-label="Travel through time">
      <div class="timeline-ends"><span>${esc(years[0] || "")}</span><span>Drag to travel through time</span><span>${esc(years[years.length - 1] || "")}</span></div>
    </div>`;
  v.querySelector(".close-btn").onclick = closeViewer;
  preload([vPhotos[vIdx + 1]?.src, vPhotos[vIdx - 1]?.src].filter(Boolean));   // neighbours ready before the swipe
  $("timeline").oninput = (e) => { vIdx = +e.target.value; renderViewer(); $("timeline").focus(); };
  let x0 = null;
  const stage = $("vimg");
  stage.onpointerdown = (e) => (x0 = e.clientX);
  stage.onpointerup = (e) => {
    if (x0 == null) return; const dx = e.clientX - x0; x0 = null;
    if (Math.abs(dx) > 50) { vIdx = Math.max(0, Math.min(vPhotos.length - 1, vIdx + (dx < 0 ? 1 : -1))); renderViewer(); }
  };
}
addEventListener("keydown", (e) => {
  if ($("viewer").hidden) return;
  if (e.key === "ArrowRight" && vIdx < vPhotos.length - 1) { vIdx++; renderViewer(); }
  if (e.key === "ArrowLeft" && vIdx > 0) { vIdx--; renderViewer(); }
});

/* ---------------- collection ---------------- */
function renderCollection() {
  const items = Object.values(S.collection).sort((a, b) => b.at - a.at);
  const styles = [...new Set(items.map((c) => c.style).filter(Boolean))];
  const legendary = items.filter((c) => c.tier === 5).length;
  const { level, into, span } = levelFor(S.xp);
  $("collection-body").innerHTML = `
    <div class="stats">
      <div class="stat"><b>${items.length}</b><span>Discovered</span></div>
      <div class="stat"><b>${legendary}</b><span>Legendary</span></div>
      <div class="stat"><b>${level}</b><span>${esc(titleFor(level))}</span></div>
    </div>
    <div class="hud-bar" style="height:8px" aria-label="${into} of ${span} XP to next level"><span style="width:${(into / span) * 100}%"></span></div>
    <p class="foot">${span - into} XP to level ${level + 1}. Older buildings are rarer: Legendary means built before 1850 or before 1900 and protected.</p>
    <h2 class="section-h">Styles</h2>
    <div class="chips">${styles.length ? styles.map((s) => `<span class="chip plain">${esc(s)}</span>`).join("") : '<span class="foot">Each new architectural style you find is worth +25 XP.</span>'}</div>
    <h2 class="section-h">Buildings</h2>
    ${items.length ? `<div class="grid">${items.map((c) => `
      <button class="ccard r${c.tier}" type="button" data-id="${esc(c.id)}">
        <div class="ph">${img(c.thumb)}</div>
        <div class="meta"><div class="nm">${esc(c.name)}</div>
        <div class="yr">${esc(c.year || "Year unknown")} · <span style="color:var(--rt)">${esc(c.label)}</span></div>
        ${c.thumb ? `<div class="owner">${esc(c.thumbCredit || "Photo: see building page")}</div>` : ""}</div>
      </button>`).join("")}</div>`
      : `<div class="empty">Nothing here yet. Go to Explore, point at a building and hold for five seconds.</div>`}`;
  $("collection-body").querySelectorAll(".ccard").forEach((b) => (b.onclick = () => openCard(b.dataset.id)));
}

$("open-settings").onclick = () => {
  const body = $("sheet-body");
  body.innerHTML = `
    <h2 id="sheet-title">Settings</h2>
    <ul class="grouped" style="margin-top:14px">
      <li><label for="set-tap" class="k">Tap to discover</label><input id="set-tap" type="checkbox" role="switch" ${S.settings.tapToDiscover ? "checked" : ""}></li>
      <li><label for="set-sim" class="k">Simulator mode</label><input id="set-sim" type="checkbox" role="switch" ${S.sim ? "checked" : ""}></li>
    </ul>
    <p class="foot">Tap to discover replaces the 5-second hold, for anyone who finds holding hard.</p>
    <ul class="grouped" style="margin-top:24px"><li><button class="btn-plain" id="reset" style="color:var(--danger);margin:0" type="button">Reset Collection…</button></li></ul>
    <p class="foot">Building data © OpenStreetMap contributors, Wikidata, City of Helsinki. Lintel does not own any of the photographs it shows. Each one belongs to its photographer and archive (PastVu, Finna incl. Simo Rista and Helsinki City Museum, Wikimedia Commons, Europeana) and is credited with its licence and a link to the original.</p>`;
  showSheet("medium");
  $("set-tap").onchange = (e) => { S.settings.tapToDiscover = e.target.checked; store.set("settings", S.settings); renderTarget(); };
  $("set-sim").onchange = (e) => { if (e.target.checked) enterSim(); else location.reload(); };
  $("reset").onclick = () => {
    if (!confirm("Delete all discovered buildings and XP? This can't be undone.")) return;
    S.collection = {}; S.xp = 0; store.set("collection", {}); store.set("xp", 0);
    renderHud(); renderCollection(); refreshBuildingsLayer(); renderTarget(); hideSheet();
  };
};

/* ---------------- tabs ---------------- */
document.querySelectorAll("[data-tab]").forEach((t) => t.addEventListener("click", () => {
  document.querySelectorAll("[data-tab]").forEach((x) => x.setAttribute("aria-selected", String(x === t)));
  const col = t.dataset.tab === "collection";
  $("collection").hidden = !col; $("aim").hidden = col; $("hud").hidden = col;
  $("sim").hidden = col || !S.sim;
  if (col) renderCollection();
  else if (S.pos) { S.follow = true; schedule(); }
}));

/* ---------------- start ---------------- */
function begin(sim) {
  $("onboard").hidden = true; store.set("onboarded", true);
  if (sim) return enterSim();
  startCompass();          // must be first: iOS only allows the prompt inside the tap
  startGeolocation();
}
$("start").onclick = () => begin(false);
$("start-sim").onclick = () => begin(true);
renderHud(); renderCollection();
const qs = new URLSearchParams(location.search);       // dev/test hooks: ?sim=1&at=lon,lat&h=deg&open=way/123
if (qs.has("sim")) {
  $("onboard").hidden = true; enterSim();
  if (qs.get("at")) { const p = qs.get("at").split(",").map(Number); map.jumpTo({ center: p }); setPosition(p, 5); }
  if (qs.get("h")) map.jumpTo({ bearing: +qs.get("h") });
  if (qs.get("open")) openCard(qs.get("open"));
} else if (store.get("onboarded", false)) {
  $("onboard").hidden = true;
  const touch = matchMedia("(pointer: coarse)").matches;
  if (!touch) enterSim();
  else {                    // iOS still needs a tap for the compass
    toast("Tap anywhere to turn on the compass", 4000);
    addEventListener("pointerdown", () => begin(false), { once: true });
  }
}
