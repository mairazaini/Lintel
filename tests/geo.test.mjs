import assert from "node:assert/strict";
import { test } from "node:test";
import { findTarget, smoothHeading, levelFor, pointInRing, fromLocal } from "../static/js/geo.js";

const origin = [24.94, 60.17];
// a 10x10 m square whose near edge is `dist` m away in direction `bearing`
function square(id, bearingDeg, dist) {
  const r = (bearingDeg * Math.PI) / 180, cx = Math.sin(r) * (dist + 5), cy = Math.cos(r) * (dist + 5);
  const pts = [[-5, -5], [5, -5], [5, 5], [-5, 5], [-5, -5]].map(([x, y]) => fromLocal([cx + x, cy + y], origin));
  return { id, rings: [pts] };
}

test("targets the building straight ahead", () => {
  const b = [square("north", 0, 20), square("east", 90, 20)];
  assert.equal(findTarget(b, origin, 0).building.id, "north");
  assert.equal(findTarget(b, origin, 90).building.id, "east");
});

test("nearest building on the line wins", () => {
  const b = [square("far", 0, 60), square("near", 0, 15)];
  const hit = findTarget(b, origin, 0);
  assert.equal(hit.building.id, "near");
  assert.ok(Math.abs(hit.distance - 15) < 1.5);
});

test("nothing in range returns null", () => {
  assert.equal(findTarget([square("far", 0, 400)], origin, 0), null);
});

test("skips the building you are standing in", () => {
  const around = { id: "inside", rings: [[[-1, -1], [1, -1], [1, 1], [-1, 1], [-1, -1]].map((p) => fromLocal([p[0] * 30, p[1] * 30], origin))] };
  assert.ok(pointInRing(origin, around.rings[0]));
  const hit = findTarget([around, square("ahead", 0, 50)], origin, 0);
  assert.equal(hit.building.id, "ahead");
});

test("heading smoothing wraps across north", () => {
  const h = smoothHeading(350, 10, 0.5);
  assert.ok(h < 5 || h > 355);
});

test("levels", () => {
  assert.deepEqual(levelFor(0), { level: 1, into: 0, span: 50 });
  assert.equal(levelFor(50).level, 2);
  assert.equal(levelFor(200).level, 3);
});
