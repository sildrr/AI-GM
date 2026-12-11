import React, { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { beforeEach, afterEach, expect, test, vi } from "vitest";
import { DndCampaign, DndReference, DndSheet, DndCombat, DndHost, PartyPreparation, PendingChecks, PendingLevelUps, CharacterCreation, CharacterBuilder } from "../src/dnd";

let root: Root, node: HTMLDivElement, c: any, room: any, catalog: any;
const changed = vi.fn(async () => {});
const answer = (json: unknown) => ({ ok: true, json: async () => json });
beforeEach(() => {
  (globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
  c = {
    id: "hero",
    name: "艾林",
    role: "战士 · Lv.1",
    hp: 12,
    max_hp: 12,
    ac: 16,
    owner: "host",
    mode: "human",
    can_control: true,
    conditions: [],
    dnd: {
      class_id: "fighter",
      species: "human",
      background: "soldier",
      level: 1,
      xp: 0,
      proficiency: 2,
      abilities: { str: 16, dex: 14, con: 14, int: 10, wis: 12, cha: 8 },
      base_abilities: { str: 15, dex: 14, con: 13, int: 12, wis: 10, cha: 8 },
      skills: ["athletics"],
      saves: ["str", "con"],
      expertise: [],
      weapons: ["longsword"],
      masteries: ["longsword"],
      armor: "chain-mail",
      shield: false,
      hit_dice: 1,
      hit_die: 10,
      temp_hp: 0,
      exhaustion: 0,
      effective_speed: 30,
      heroic_inspiration: false,
      death: { successes: 0, failures: 0, dead: false, stable: false },
      slots: {},
      prepared: [],
      resources: { second_wind: 2, rage: 0, focus: 0 },
      inventory: [],
      configured: false,
      pending_choices: [],
    },
  };
  room = {
    id: "camp",
    ruleset: "dnd2024",
    is_host: true,
    member_id: "host",
    busy: false,
    paused: false,
    characters: [c],
    combat: null,
  };
  catalog = {
    page_count: 364,
    attribution: "SRD 5.2.1 CC BY 4.0",
    sections: [{ id: "playing", label: "游戏基础", page: 5 }],
    abilities: {
      str: "力量",
      dex: "敏捷",
      con: "体质",
      int: "智力",
      wis: "感知",
      cha: "魅力",
    },
    skills: {
      athletics: { name: "运动", ability: "str" },
      perception: { name: "察觉", ability: "wis" },
    },
    species: { human: "人类" },
    backgrounds: {
      soldier: { name: "士兵", abilities: ["str", "dex", "con"] },
    },
    classes: {
      fighter: {
        id: "fighter",
        name: "战士",
        skill_count: 2,
        skills: ["athletics", "perception"],
      },
    },
    weapons: {
      longsword: {
        name: "长剑",
        damage: "1d8",
        damage_type: "slashing",
        range: [5, 5],
        mastery: "sap",
      },
    },
    armor: { "chain-mail": { name: "锁甲" } },
    conditions: { prone: "倒地" },
    spells: [],
  };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (path: string) => {
      if (path === "/api/dnd/catalog") return answer(catalog);
      if (path.startsWith("/api/dnd/reference?"))
        return answer({
          results: [
            {
              page: 179,
              label: "规则术语",
              snippet: "Concentration and damage.",
            },
          ],
        });
      if (path === "/api/dnd/reference/179")
        return answer({
          page: 179,
          section_label: "规则术语",
          text: "Concentration\nDC is at most 30.\n<script>untrusted</script>",
        });
      return answer({ ok: true });
    }),
  );
  node = document.createElement("div");
  document.body.appendChild(node);
  root = createRoot(node);
  changed.mockClear();
});
afterEach(async () => {
  await act(async () => root.unmount());
  node.remove();
  vi.unstubAllGlobals();
});
async function render(view: React.ReactNode) {
  await act(async () => root.render(view));
}
function button(text: string) {
  return [...node.querySelectorAll("button")].find((b) =>
    b.textContent?.includes(text),
  )!;
}

function selectValue(select: HTMLSelectElement, value: string) {
  select.value = value;
  select.dispatchEvent(new Event("change", { bubbles: true }));
}
function labeledSelect(label: string) {
  return [...node.querySelectorAll("label")].find((element) => element.textContent?.startsWith(label))!.querySelector("select")!;
}
test("standard array starts unassigned and returns cleared values to the pool", async () => {
  await render(<CharacterBuilder c={c} catalog={catalog} busy={false} onSubmit={changed} />);
  const strength = node.querySelector<HTMLSelectElement>('[aria-label="力量属性分配"]')!;
  const dexterity = node.querySelector<HTMLSelectElement>('[aria-label="敏捷属性分配"]')!;
  expect(strength.value).toBe("0");
  expect(button("保存基础角色卡").disabled).toBe(true);
  await act(async () => selectValue(strength, "15"));
  expect([...dexterity.options].map((option) => option.value)).not.toContain("15");
  await act(async () => selectValue(strength, "0"));
  expect([...dexterity.options].map((option) => option.value)).toContain("15");
});
test("point buy starts at eight and enforces incremental costs and remaining budget", async () => {
  await render(<CharacterBuilder c={c} catalog={catalog} busy={false} onSubmit={changed} />);
  await act(async () => selectValue(labeledSelect("属性生成方式"), "point-buy"));
  expect([...node.querySelectorAll("output")].map((output) => output.textContent)).toEqual(Array(6).fill("8"));
  expect(node.textContent).toContain("剩余点数：27 / 27");
  const plus = (ability: string) => node.querySelector<HTMLButtonElement>(`[aria-label="${ability}加点"]`)!;
  const minus = node.querySelector<HTMLButtonElement>('[aria-label="力量减点"]')!;
  expect(minus.disabled).toBe(true);
  for (const ability of ["力量", "敏捷", "体质"]) {
    for (let step = 0; step < 7; step++) await act(async () => plus(ability).click());
  }
  expect(node.textContent).toContain("剩余点数：0 / 27");
  expect(plus("智力").disabled).toBe(true);
  await act(async () => minus.click());
  expect(node.textContent).toContain("剩余点数：2 / 27");
  await act(async () => plus("力量").click());
  expect(plus("力量").disabled).toBe(true);
});
test("skill clicks retain choices and replace the earliest choice at the limit", async () => {
  catalog.skills.insight = { name: "洞悉", ability: "wis" };
  catalog.classes.fighter.skills.push("insight");
  await render(<CharacterBuilder c={c} catalog={catalog} busy={false} onSubmit={changed} />);
  await act(async () => button("运动").click());
  await act(async () => button("察觉").click());
  expect(button("运动").getAttribute("aria-pressed")).toBe("true");
  expect(button("察觉").getAttribute("aria-pressed")).toBe("true");
  await act(async () => button("洞悉").click());
  expect(button("运动").getAttribute("aria-pressed")).toBe("false");
  expect(button("察觉").getAttribute("aria-pressed")).toBe("true");
  expect(button("洞悉").getAttribute("aria-pressed")).toBe("true");
});
test("reroll clears assignments and permits duplicate scores and high rolled totals", async () => {
  const submit = vi.fn().mockResolvedValueOnce({ values: [15, 15, 15, 15, 15, 14] }).mockResolvedValueOnce({ values: [15, 15, 15, 15, 15, 15] });
  await render(<CharacterBuilder c={c} catalog={catalog} busy={false} onSubmit={submit} />);
  await act(async () => selectValue(labeledSelect("属性生成方式"), "rolled"));
  await act(async () => button("生成6组属性").click());
  const assignments = () => [...node.querySelectorAll<HTMLSelectElement>('[aria-label$="属性分配"]')];
  await act(async () => selectValue(assignments()[0], "15"));
  expect([...assignments()[1].options].map((option) => option.value)).toContain("15");
  await act(async () => button("重新掷骰").click());
  expect(assignments().every((select) => select.value === "0")).toBe(true);
  for (const select of assignments()) await act(async () => selectValue(select, "15"));
  await act(async () => button("运动").click());
  await act(async () => button("察觉").click());
  expect(button("保存基础角色卡").disabled).toBe(false);
  await act(async () => button("保存基础角色卡").click());
  expect(submit.mock.calls.at(-1)?.[0]).toMatchObject({ score_method: "rolled", scores: { str: 15, dex: 15, con: 15, int: 15, wis: 15, cha: 15 } });
});

test("old campaigns have an explicit upgrade button, not automatic conversion", async () => {
  room.ruleset = undefined;
  await render(
    <DndCampaign
      room={room}
      onChange={changed}
      onCombat={() => {}}
      onReference={() => {}}
    />,
  );
  expect((fetch as any).mock.calls).toHaveLength(0);
  await act(async () => button("升级到 2024").click());
  expect((fetch as any).mock.calls[0][0]).toBe("/api/rooms/camp/dnd/upgrade");
  expect(changed).toHaveBeenCalledOnce();
});
test("2024 sheet shows all ability scores and server-derived skill totals", async () => {
  await render(<DndSheet character={c} room={room} onChange={changed} />);
  expect(node.querySelectorAll(".ability-grid>div")).toHaveLength(6);
  expect(node.querySelector(".ability-grid")?.textContent).toContain("16");
  expect(node.querySelector(".skill-grid .proficient")?.textContent).toContain(
    "5",
  );
  expect(node.querySelector(".sheet-edition")?.textContent).toContain("2024");
});
test("bound players do not receive host damage/rest controls", async () => {
  room.is_host = false;
  await render(<DndSheet character={c} room={room} onChange={changed} />);
  expect(button("应用伤害")).toBeUndefined();
  expect(button("按规则掷骰")).toBeUndefined();
  expect(node.textContent).not.toContain("执行检定");
});
test("host controls live in their own panel and create check requests", async () => {
  await render(<DndHost room={room} onChange={changed} />);
  expect(button("应用伤害")).toBeDefined();
  expect(button("短休 · 1小时")).toBeDefined();
  await act(async () => button("请求掷骰").click());
  const call = (fetch as any).mock.calls.find((entry: any[]) => entry[0].endsWith("/dnd/command"));
  expect(JSON.parse(call[1].body).command.op).toBe("request_check");
});
test("pending checks submit only the DM-issued identifier", async () => {
  room.pending_checks = [{ id: "pending-1", actor_id: c.id, label: "察觉检定" }];
  await render(<PendingChecks room={room} onChange={changed} />);
  expect(node.querySelector("input")).toBeNull();
  await act(async () => button("确认掷骰").click());
  const call = (fetch as any).mock.calls.find((entry: any[]) => entry[0].endsWith("/dnd/command"));
  expect(JSON.parse(call[1].body).command).toEqual({ op: "resolve_check", check_id: "pending-1" });
});
test("party preparation exposes character creation before opening", async () => {
  room.characters = [c];
  room.party_setup = true;
  room.party_confirmed = false;
  await render(<PartyPreparation room={room} onChange={changed} />);
  expect(button("保存基础角色卡")).toBeDefined();
  expect(button("快速建卡 · 使用推荐配置")).toBeDefined();
  expect(button("确认队伍，准备开场")).toBeUndefined();
  await act(async () => button("快速建卡 · 使用推荐配置").click());
  const call = (fetch as any).mock.calls.find((entry: any[]) => entry[0].endsWith("/dnd/command"));
  expect(JSON.parse(call[1].body).command).toEqual({ op: "configure", actor_id: c.id });
});
test("completed characters require explicit party confirmation", async () => {
  c.dnd.configured = true;
  room.characters = [c];
  await render(<PartyPreparation room={room} onChange={changed} />);
  expect(button("保存基础角色卡")).toBeUndefined();
  await act(async () => button("确认队伍，准备开场").click());
  const call = (fetch as any).mock.calls.find((entry: any[]) => entry[0].endsWith("/dnd/command"));
  expect(JSON.parse(call[1].body).command).toEqual({ op: "confirm_party" });
});
test("saved base sheet needs first-level choices before party confirmation", async () => {
  c.dnd.configured = true;
  c.dnd.creation_training = true;
  c.rules_content = { enabled: true, requirements: [{
    id: "druid_order", kind: "class_training", label: "原初职能",
    groups: [{ count: 1, options: { magician: "术师", warden: "卫士" } }],
  }] };
  room.characters = [c];
  await render(<PartyPreparation room={room} onChange={changed} />);
  expect(node.textContent).toContain("原初职能");
  expect(button("确认一级角色卡").disabled).toBe(true);
  expect(button("确认队伍，准备开场")).toBeUndefined();

  c.rules_content.requirements = [];
  await render(<PartyPreparation room={room} onChange={changed} />);
  await act(async () => button("确认一级角色卡").click());
  const call = vi.mocked(fetch).mock.calls.find(([url]) => String(url).endsWith("/dnd/command"));
  expect(JSON.parse(call?.[1]?.body as string).command).toEqual({ op: "finish_character_creation", actor_id: c.id });
});
test("new teammate creation offers a full builder instead of accepting defaults", async () => {
  c.can_manage_ai = true;
  c.mode = "ai";
  await render(<CharacterCreation character={c} room={room} onChange={changed} />);
  expect(button("保存基础角色卡")).toBeDefined();
  expect(node.textContent).toContain("属性生成方式");
  expect(node.textContent).toContain("背景 +2");
  expect(node.querySelectorAll(".ability-inputs select")).toHaveLength(6);
  expect((fetch as any).mock.calls.filter((entry: any[]) => entry[0].endsWith("/dnd/command"))).toHaveLength(0);
});
test("reference lookup renders original source text safely and links to the source page", async () => {
  await render(<DndReference />);
  await act(async () => button("阅读全文").click());
  expect(node.querySelector(".source-page pre")?.textContent).toContain(
    "<script>untrusted</script>",
  );
  expect(node.querySelector("script")).toBeNull();
  expect(node.querySelector(".source-page>a")?.getAttribute("href")).toBe(
    "/api/dnd/source#page=179",
  );
});
test("start encounter sends actual enemy stats and a request id", async () => {
  vi.stubGlobal("crypto", {
    getRandomValues(bytes: Uint8Array) {
      return bytes.fill(9);
    },
  });
  await render(<DndCombat room={room} onChange={changed} />);
  await act(async () => button("掷先攻并开始战斗").click());
  const call = (fetch as any).mock.calls.find((x: any[]) =>
    x[0].endsWith("/dnd/command"),
  );
  const body = JSON.parse(call[1].body);
  expect(body.command.op).toBe("start_combat");
  expect(body.command.enemies[0].hp).toBe(11);
  expect(body.request_id).toBeTruthy();
});
test("combat on another bound player remains read-only even for room host", async () => {
  c.owner = "other";
  c.can_control = false;
  room.combat = {
    active: true,
    enemies: [],
    round: 1,
    index: 0,
    order: ["hero"],
    budgets: {
      hero: { action: 1, bonus: 1, reaction: 1, attacks: 0, movement: 30 },
    },
  };
  await render(<DndCombat room={room} onChange={changed} />);
  expect(node.textContent).toContain("只有所属玩家可以操作");
  expect(button("攻击并结算伤害").disabled).toBe(true);
});
test("AI turns have a distinct host trigger and do not require impersonating a player", async () => {
  c.mode = "ai";
  room.combat = {
    active: true,
    enemies: [],
    round: 1,
    index: 0,
    order: ["hero"],
    budgets: {
      hero: { action: 1, bonus: 1, reaction: 1, attacks: 0, movement: 30 },
    },
  };
  await render(<DndCombat room={room} onChange={changed} />);
  await act(async () => button("让 AI 行动").click());
  expect(
    (fetch as any).mock.calls.some(
      (x: any[]) => x[0] === "/api/rooms/camp/dnd/ai-turn",
    ),
  ).toBe(true);
});


function levelPending() {
  c.can_confirm_level = true;
  c.dnd.level = 3;
  c.dnd.xp = 900;
  c.dnd.level_confirmation = {id: "upgrade-one", from_level: 1, to_level: 3, notice: "子职、专长后续接入。", changes: [
    {level: 2, hp_gain: 8, proficiency_before: 2, proficiency_after: 2, slots_before: {}, slots_after: {}},
    {level: 3, hp_gain: 8, proficiency_before: 2, proficiency_after: 2, slots_before: {}, slots_after: {"1": {max: 2, remaining: 2}}}
  ]};
}

test("level notice shows multi-level summary and confirms the exact server version", async () => {
  levelPending();
  await render(<PendingLevelUps room={room} onChange={changed} />);
  expect(node.textContent).toContain("Lv.1 → Lv.3");
  expect(node.textContent).toContain("最大生命值 +16");
  expect(node.textContent).toContain("1环 0 → 2");
  await act(async () => button("确认 艾林 的基础成长").click());
  const request = vi.mocked(fetch).mock.calls.find(([,opts]) => opts?.method === "POST")!;
  expect(JSON.parse(request[1]?.body as string).command).toEqual({op: "confirm_level_up",actor_id: "hero",confirmation_id: "upgrade-one"});
  expect(changed).toHaveBeenCalled();
});

test("other accounts see the gate but cannot confirm a character", async () => {
  levelPending();c.can_confirm_level = false;
  await render(<PendingLevelUps room={room} onChange={changed} />);
  expect(node.textContent).toContain("等待该角色绑定账号确认");
  expect(node.querySelectorAll("button")).toHaveLength(0);
});

test("level confirmation waits for DM completion and disappears once confirmed", async () => {
  levelPending();room.busy=true;
  await render(<PendingLevelUps room={room} onChange={changed} />);
  expect(button("确认 艾林 的基础成长").disabled).toBe(true);
  delete c.dnd.level_confirmation;room.busy=false;
  await render(<PendingLevelUps room={room} onChange={changed} />);
  expect(node.textContent).toBe("");
});
