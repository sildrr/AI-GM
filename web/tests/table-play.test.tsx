import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { RestPanel, TableDock, TableProfilePanel, type TableProfile, type TableRestState } from "../src/table-play";

let container: HTMLDivElement;
let root: Root;

beforeEach(() => {
  (globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
  container = document.createElement("div");
  document.body.append(container);
  root = createRoot(container);
});
afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  vi.unstubAllGlobals();
});

function button(name: string) {
  return [...container.querySelectorAll("button")].find((el) => el.textContent?.trim() === name);
}

test("shows all voters and confirms with only the selected life dice", async () => {
  const send = vi.fn(async () => true);
  const rest: TableRestState = {
    can_vote: true, can_propose: false, reason: "", long_reason: "",
    short_left: 2, short_limit: 2, dice: [{ id: "mine", name: "米拉", maximum: 2, suggested: 1 }],
    vote: { id: "proposal", kind: "short", ready: false, can_cancel: true,
      players: [{ name: "艾林", accepted: true }, { name: "米拉", accepted: false }] },
  };
  await act(async () => root.render(<RestPanel rest={rest} pending={false} send={send} />));
  expect(container.textContent).toContain("艾林 · 已确认");
  expect(container.textContent).toContain("米拉 · 待确认");
  const select = container.querySelector("select")!;
  expect(select.value).toBe("1");
  await act(async () => {
    select.value = "2";
    select.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await act(async () => button("确认休息")!.click());
  expect(send).toHaveBeenCalledWith("/rest/vote", { rest_id: "proposal", accept: true, hit_dice: { mine: 2 }, feat_targets: {} });
});

test("displays slots, resources, combat spells and story spells inline and submits the chosen use", async () => {
  const send = vi.fn(async () => true);
  const table: TableProfile = {
    slots: { "1": { remaining: 1, max: 2 } },
    resources: [{ id: "druid.wild_shape", name: "荒野形态", remaining: 1, maximum: 2 }],
    spells: [
      { id: "speak-with-animals", name: "动物交谈", rank: 1, scope: "story", ready: true, ritual: true, pact: false, slots: [1] },
      { id: "thorn-whip", name: "荆棘之鞭", rank: 0, scope: "battle", ready: true, ritual: false, pact: false, slots: [] },
      { id: "cure-wounds", name: "疗伤术", rank: 1, scope: "battle", story_allowed: true,
        ready: true, ritual: false, pact: false, slots: [1], target_limit: 1,
        targets: [{ id: "fallen", name: "艾林", hp: 0, max_hp: 7 }] },
    ],
    features: [{ id: "druid.wild_shape", name: "荒野形态", scope: "battle", available: true, options: [] }],
    preparation: null, recovery: null, recovery_rest: null,
  };
  const actor = { id: "pc", name: "米拉", hp: 13, can_control: true, mode: "human" as const, control_version: 2, table };
  await act(async () => root.render(<TableProfilePanel actor={actor} job={null} busy={false} pending={false} canUse send={send} />));
  expect(container.textContent).toContain("1 环 1 / 2");
  expect(container.textContent).toContain("荒野形态 1 / 2");
  expect(container.textContent).toContain("荆棘之鞭 戏法 · 战斗");
  expect([...container.querySelectorAll("button")].some((b) => b.textContent?.includes("荆棘之鞭"))).toBe(false);
  await act(async () => button("动物交谈 1 环")!.click());
  const form = container.querySelector("form")!;
  const select = form.querySelector("select")!;
  const field = form.querySelector("textarea")!;
  await act(async () => {
    select.value = "ritual";
    select.dispatchEvent(new Event("change", { bubbles: true }));
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(field, "询问旅店旁的马。");
    field.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => button("交给 DM 裁定")!.click());
  expect(send).toHaveBeenCalledWith("/story-power", {
    actor_id: "pc", version: 2, kind: "spell", power_id: "speak-with-animals",
    slot: 0, ritual: true, option: null, payment: null, description: "询问旅店旁的马。",
  });
  await act(async () => button("疗伤术 1 环 · 战斗／剧情")!.click());
  const target = [...container.querySelectorAll("select")].find(element => element.options[1]?.value === "fallen")!;
  expect(target.options[1].textContent).toContain("HP 0/7");
  const description = container.querySelector("form textarea")!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(description, "触碰艾林给他治疗。");
    description.dispatchEvent(new Event("input", { bubbles: true }));
  });
  expect(button("交给 DM 裁定")!.disabled).toBe(true);
  await act(async () => {
    target.value = "fallen";
    target.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await act(async () => button("交给 DM 裁定")!.click());
  expect(send).toHaveBeenLastCalledWith("/story-power", expect.objectContaining({
    power_id: "cure-wounds", slot: 1, target_ids: ["fallen"], description: "触碰艾林给他治疗。",
  }));
});

test("guidance requires a target and a specific skill without a spell slot", async () => {
  const send = vi.fn(async () => true);
  const table: TableProfile = {
    slots: {}, resources: [], features: [], preparation: null, recovery: null, recovery_rest: null,
    spells: [{ id: "guidance", name: "神导术", rank: 0, scope: "story",
      ready: true, ritual: false, pact: false, slots: [], target_limit: 1,
      targets: [{ id: "scout", name: "斥候", hp: 6, max_hp: 6 }],
      skill_options: [{ id: "stealth", name: "隐匿" }],
    }],
  };
  const actor = { id: "pc", name: "米拉", hp: 10, can_control: true,
    mode: "human" as const, control_version: 2, table };
  await act(async () => root.render(<TableProfilePanel actor={actor} job={null}
    busy={false} pending={false} canUse send={send} />));
  await act(async () => button("神导术 戏法")!.click());
  const field = container.querySelector("textarea")!;
  const [target, skill] = container.querySelectorAll("form select");
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(field, "触碰斥候");
    field.dispatchEvent(new Event("input", { bubbles: true }));
    target.value = "scout";
    target.dispatchEvent(new Event("change", { bubbles: true }));
  });
  expect(button("交给 DM 裁定")!.disabled).toBe(true);
  await act(async () => {
    skill.value = "stealth";
    skill.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await act(async () => button("交给 DM 裁定")!.click());
  expect(send).toHaveBeenCalledWith("/story-power", expect.objectContaining({
    power_id: "guidance", slot: 0, target_ids: ["scout"], option: "stealth",
  }));
});

test("collapsed dock releases conversation space but keeps pending vote visible", async () => {
  const storage = new Map<string, string>();
  vi.stubGlobal("localStorage", {
    getItem: (key: string) => storage.get(key) ?? null,
    setItem: (key: string, value: string) => storage.set(key, value),
  });
  const rest: TableRestState = {
    can_vote: true, can_propose: false, reason: "", long_reason: "",
    short_left: 2, short_limit: 2, dice: [],
    vote: { id: "one", kind: "short", ready: false, can_cancel: true, players: [] },
  };
  await act(async () => root.render(<TableDock roomId="dock-test" rest={rest}>
    <span>法术位</span>
  </TableDock>));
  const control = container.querySelector("button")!;
  const pane = document.getElementById(control.getAttribute("aria-controls")!)!;
  expect(pane.hidden).toBe(false);
  await act(async () => control.click());
  expect(pane.hidden).toBe(true);
  expect(control.textContent).toContain("休息待确认");
  expect(window.localStorage.getItem("ember-table-collapsed:dock-test")).toBe("true");
  await act(async () => control.click());
  expect(pane.hidden).toBe(false);
});
