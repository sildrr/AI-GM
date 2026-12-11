/**
 * Turns combat events reported by the server into short map animations.
 * Animations only replay what the server already resolved; they never decide anything.
 */
export type Point = { x: number; y: number };
export type Tone = "damage" | "heal" | "miss" | "crit" | "save";
export type Fx =
  | { kind: "projectile"; from: Point; to: Point; style: "arrow" | "bolt"; element: string; delay: number }
  | { kind: "impact"; at: Point; element: string; strong: boolean; delay: number }
  | { kind: "slash"; at: Point; from: Point; delay: number }
  | { kind: "area"; cells: Point[]; element: string; delay: number }
  | { kind: "heal"; at: Point; delay: number }
  | { kind: "text"; at: Point; text: string; tone: Tone; delay: number; lift?: number };
/** Animations played on the unit tokens themselves. */
export type TokenFx = { kind: "lunge" | "shake" | "glow"; toward?: Point; delay: number };
export type FxBatch = { items: Fx[]; tokens: Record<string, TokenFx>; duration: number };

type Event = { kind: string; attack_id?: string; actor_id?: string; target?: unknown; [key: string]: unknown };

/** Six-hex grid distance in cells (offset rows, odd rows shifted right). */
export function hexDistance(a: Point, b: Point) {
  const cube = (p: Point) => {
    const q = p.x - (p.y - (p.y & 1)) / 2;
    return { q, r: p.y, s: -q - p.y };
  };
  const A = cube(a), B = cube(b);
  return Math.max(Math.abs(A.q - B.q), Math.abs(A.r - B.r), Math.abs(A.s - B.s));
}

const STEP = 760; // time between consecutive groups of events
const MAX_GROUPS = 8; // replay at most the latest few actions when many arrive at once

function groups(events: Event[]) {
  const out: Event[][] = [];
  for (const event of events) {
    const key = event.attack_id ?? "";
    const last = out[out.length - 1];
    if (last && (last[0].attack_id ?? "") === key) last.push(event);
    else out.push([event]);
  }
  return out;
}

export function buildFx(events: Event[], positions: Map<string, Point>): FxBatch {
  const items: Fx[] = [];
  const tokens: Record<string, TokenFx> = {};
  const at = (id: unknown) => positions.get(String(id));
  const mark = (id: unknown, fx: TokenFx) => {
    if (!(String(id) in tokens)) tokens[String(id)] = fx;
  };
  let t = 0;
  let duration = 0;
  const relevant = groups(events).filter((g) =>
    g.some((e) => ["final_hit", "final_miss", "damage", "heal", "area", "save"].includes(e.kind)),
  );
  for (const group of relevant.slice(-MAX_GROUPS)) {
    const actorId = group.find((e) => e.actor_id)?.actor_id;
    const actor = at(actorId);
    const area = group.find((e) => e.kind === "area");
    const damage = group.filter((e) => e.kind === "damage");
    const heals = group.filter((e) => e.kind === "heal");
    const attacks = group.filter((e) => e.kind === "final_hit" || e.kind === "final_miss");
    const saves = group.filter((e) => e.kind === "save");
    const element = String(damage[0]?.damage_type ?? (heals.length ? "heal" : "arcane"));
    // Spell attacks carry the spell in their id ("…:<revision>:fire-bolt").
    const spellLike = /:[a-z][a-z-]+$/.test(String(group[0].attack_id ?? "")) || !!area || element !== "arcane" && !attacks.length;
    let landed = t;
    const textFor = (targetId: unknown, delay: number) => {
      const where = at(targetId);
      if (!where) return;
      for (const s of saves.filter((e) => e.target === targetId))
        items.push({ kind: "text", at: where, text: s.success ? "豁免成功" : "豁免失败", tone: "save", delay, lift: 18 });
      const hurt = damage.filter((e) => e.target === targetId).reduce((sum, e) => sum + Number(e.amount || 0), 0);
      const healed = heals.filter((e) => e.target === targetId).reduce((sum, e) => sum + Number(e.amount || 0), 0);
      if (hurt) {
        items.push({ kind: "text", at: where, text: `-${hurt}`, tone: "damage", delay: delay + 40 });
        mark(targetId, { kind: "shake", delay });
      }
      if (healed) {
        items.push({ kind: "heal", at: where, delay });
        items.push({ kind: "text", at: where, text: `+${healed}`, tone: "heal", delay: delay + 80 });
        mark(targetId, { kind: "glow", delay });
      }
    };

    if (area) {
      const cells = (area.cells as Point[] | undefined) ?? [];
      items.push({ kind: "area", cells, element, delay: t });
      const targets = new Set([...damage, ...heals, ...saves].map((e) => String(e.target)));
      for (const id of targets) textFor(id, t + 320);
      landed = t + 320;
    } else if (attacks.length) {
      for (const [index, hit] of attacks.entries()) {
        const start = t + index * 260;
        const targetId = hit.target ?? damage[index]?.target ?? damage[0]?.target;
        const target = at(targetId);
        if (!actor || !target) continue;
        const missed = hit.kind === "final_miss";
        const critical = !!hit.critical;
        const melee = !spellLike && (hit.weapon_use === "melee" || (hit.weapon_use == null && hexDistance(actor, target) <= 1));
        let impact = start;
        if (melee) {
          mark(actorId, { kind: "lunge", toward: target, delay: start });
          items.push({ kind: "slash", at: target, from: actor, delay: start + 160 });
          impact = start + 200;
        } else {
          items.push({ kind: "projectile", from: actor, to: target, style: spellLike ? "bolt" : "arrow", element, delay: start });
          impact = start + 380;
        }
        if (missed) items.push({ kind: "text", at: target, text: "未命中", tone: "miss", delay: impact });
        else {
          items.push({ kind: "impact", at: target, element: spellLike ? element : "physical", strong: critical, delay: impact });
          if (critical) items.push({ kind: "text", at: target, text: "重击!", tone: "crit", delay: impact, lift: 18 });
          textFor(targetId, impact + 40);
        }
        landed = Math.max(landed, impact);
      }
    } else {
      // Save spells, magic missile, healing words: aimed straight at each affected creature.
      const targets = [...new Set([...damage, ...heals, ...saves].map((e) => String(e.target)))];
      for (const [index, id] of targets.entries()) {
        const target = at(id);
        if (!target) continue;
        const start = t + index * 140;
        let impact = start;
        if (actor && id !== String(actorId) && hexDistance(actor, target) > 0) {
          items.push({ kind: "projectile", from: actor, to: target, style: "bolt", element, delay: start });
          impact = start + 380;
        }
        if (damage.some((e) => e.target === id)) items.push({ kind: "impact", at: target, element, strong: false, delay: impact });
        textFor(id, impact + 40);
        landed = Math.max(landed, impact);
      }
    }
    duration = Math.max(duration, landed + 1100);
    t = Math.max(t + STEP, landed + 360);
  }
  return { items, tokens, duration };
}
