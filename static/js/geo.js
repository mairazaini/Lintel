// Pure geometry: which building is the phone pointing at?
const M_PER_DEG_LAT = 110540;

export function toLocal([lon, lat], [lon0, lat0]) {
  return [(lon - lon0) * Math.cos((lat0 * Math.PI) / 180) * 111320, (lat - lat0) * M_PER_DEG_LAT];
}

export function fromLocal([x, y], [lon0, lat0]) {
  return [lon0 + x / (Math.cos((lat0 * Math.PI) / 180) * 111320), lat0 + y / M_PER_DEG_LAT];
}

export function distanceM(a, b) {
  const [x, y] = toLocal(a, b);
  return Math.hypot(x, y);
}

export function pointInRing([px, py], ring) {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i], [xj, yj] = ring[j];
    if (yi > py !== yj > py && px < ((xj - xi) * (py - yi)) / (yj - yi || 1e-12) + xi) inside = !inside;
  }
  return inside;
}

// Distance along a ray (origin 0,0, unit dir) to segment a-b, or Infinity.
function raySegment(dx, dy, [ax, ay], [bx, by]) {
  const ex = bx - ax, ey = by - ay;
  const den = dx * ey - dy * ex;
  if (Math.abs(den) < 1e-9) return Infinity;
  const t = (ax * ey - ay * ex) / den;      // along ray
  const u = (ax * dy - ay * dx) / den;      // along segment
  return t > 0 && u >= 0 && u <= 1 ? t : Infinity;
}

export function rayHit(building, origin, headingDeg) {
  const r = (headingDeg * Math.PI) / 180;
  const dx = Math.sin(r), dy = Math.cos(r);
  let best = Infinity;
  for (const ring of building.rings) {
    const pts = ring.map((p) => toLocal(p, origin));
    for (let i = 0; i < pts.length - 1; i++) best = Math.min(best, raySegment(dx, dy, pts[i], pts[i + 1]));
  }
  return best;
}

// Cast a small fan of rays (compasses wobble +-10 deg). Centre ray wins; the
// side rays only count when the centre ray hits nothing.
export function findTarget(buildings, origin, headingDeg, maxM = 160) {
  const inside = new Set(buildings.filter((b) => b.rings.some((r) => pointInRing(origin, r))).map((b) => b.id));
  const fan = [0, -4, 4, -8, 8];
  for (const off of fan) {
    let best = null, bestD = Infinity;
    for (const b of buildings) {
      if (inside.has(b.id)) continue;               // you're standing in it: GPS noise, not a target
      const d = rayHit(b, origin, headingDeg + off);
      if (d < bestD) { bestD = d; best = b; }
    }
    if (best && bestD <= maxM) return { building: best, distance: bestD };
  }
  return null;
}

export function smoothHeading(prev, next, alpha = 0.25) {
  if (prev == null) return next;
  const diff = ((next - prev + 540) % 360) - 180;
  return (prev + alpha * diff + 360) % 360;
}

export function levelFor(xp) {
  const level = Math.floor(Math.sqrt(xp / 50)) + 1;
  const floor = 50 * (level - 1) ** 2, next = 50 * level ** 2;
  return { level, into: xp - floor, span: next - floor };
}

export const TITLES = ["Passer-by", "Wanderer", "Flâneur", "Street Historian", "Archivist", "City Chronicler", "Keeper of Lintels"];
export const titleFor = (level) => TITLES[Math.min(level, TITLES.length) - 1];
