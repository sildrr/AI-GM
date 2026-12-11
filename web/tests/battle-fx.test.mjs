import test from "node:test";
import assert from "node:assert/strict";
import { buildFx, hexDistance } from "../src/battle/fx.ts";

const at = new Map([["pc", { x: 0, y: 0 }], ["foe", { x: 1, y: 0 }], ["far", { x: 6, y: 0 }]]);

test("hex distance counts six-hex steps on offset rows", () => {
  assert.equal(hexDistance({ x: 0, y: 0 }, { x: 1, y: 0 }), 1);
  assert.equal(hexDistance({ x: 0, y: 0 }, { x: 0, y: 1 }), 1);
  assert.equal(hexDistance({ x: 0, y: 0 }, { x: 3, y: 3 }), 5);
});

test("an adjacent weapon hit lunges, slashes and shows the damage", () => {
  const fx = buildFx([
    { kind: "final_hit", attack_id: "e:2", actor_id: "pc", target: "foe", total: 15, weapon_use: "melee" },
    { kind: "damage", attack_id: "e:2", actor_id: "pc", target: "foe", amount: 6, damage_type: "slashing" },
  ], at);
  assert.equal(fx.tokens.pc.kind, "lunge");
  assert.equal(fx.tokens.foe.kind, "shake");
  assert.ok(fx.items.some((i) => i.kind === "slash"));
  assert.ok(fx.items.some((i) => i.kind === "text" && i.text === "-6" && i.tone === "damage"));
  assert.ok(!fx.items.some((i) => i.kind === "projectile"));
});

test("a spell attack flies a bolt coloured by its damage type", () => {
  const fx = buildFx([
    { kind: "final_hit", attack_id: "e:3:fire-bolt", actor_id: "pc", target: "far", total: 14 },
    { kind: "damage", attack_id: "e:3:fire-bolt", actor_id: "pc", target: "far", amount: 6, damage_type: "fire" },
  ], at);
  const bolt = fx.items.find((i) => i.kind === "projectile");
  assert.equal(bolt.style, "bolt");
  assert.equal(bolt.element, "fire");
  assert.ok(fx.items.some((i) => i.kind === "impact" && i.element === "fire"));
});

test("a ranged weapon miss flies an arrow and floats 未命中 without damage", () => {
  const fx = buildFx([{ kind: "final_miss", attack_id: "e:4", actor_id: "pc", target: "far", total: 6, weapon_use: "ranged" }], at);
  assert.equal(fx.items.find((i) => i.kind === "projectile").style, "arrow");
  assert.ok(fx.items.some((i) => i.kind === "text" && i.tone === "miss"));
  assert.equal(fx.tokens.far, undefined);
});

test("an area spell lights exactly the cells the server reported", () => {
  const cells = [{ x: 1, y: 0 }, { x: 2, y: 0 }];
  const fx = buildFx([
    { kind: "area", attack_id: "e:5", actor_id: "pc", spell: "spell.burning-hands", shape: "cone", cells },
    { kind: "save", attack_id: "e:5", actor_id: "pc", target: "foe", success: false },
    { kind: "damage", attack_id: "e:5", actor_id: "pc", target: "foe", amount: 8, damage_type: "fire" },
  ], at);
  const area = fx.items.find((i) => i.kind === "area");
  assert.deepEqual(area.cells, cells);
  assert.equal(area.element, "fire");
  assert.ok(fx.items.some((i) => i.kind === "text" && i.text === "豁免失败"));
});

test("healing shows rising sparkles and a green number", () => {
  const fx = buildFx([{ kind: "heal", attack_id: "e:6", actor_id: "pc", target: "foe", amount: 5 }], at);
  assert.ok(fx.items.some((i) => i.kind === "heal"));
  assert.ok(fx.items.some((i) => i.kind === "text" && i.text === "+5" && i.tone === "heal"));
  assert.equal(fx.tokens.foe.kind, "glow");
});

test("rolls and bookkeeping alone produce no animation", () => {
  const fx = buildFx([{ kind: "roll", attack_id: "e:7", actor_id: "pc", sides: 20, value: 3 }, { kind: "spent", attack_id: "e:7" }], at);
  assert.equal(fx.items.length, 0);
});
