import assert from "node:assert/strict";
import test from "node:test";
import { starburst } from "../frontend/src/starburst.ts";

test("bursts stay stable and fit inside the local hover circle", () => {
  const dots = starburst(276);
  assert.deepEqual(dots, starburst(276));
  assert.notDeepEqual(dots, starburst(646));
  assert.ok(dots.length >= 24 && dots.length <= 36);
  for (const { x, y, radius, opacity } of dots) {
    const distance = Math.hypot(x, y);
    assert.ok(distance - radius > 34 && distance + radius < 96);
    assert.ok(radius >= 1 && radius <= 3);
    assert.ok(opacity >= 0.18 && opacity <= 0.35);
  }
});
