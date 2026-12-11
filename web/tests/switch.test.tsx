import React, { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { App } from "../src/main";

if (!HTMLElement.prototype.scrollTo) HTMLElement.prototype.scrollTo = () => {};
let root: Root, container: HTMLDivElement;
let streams: Record<string, any>;
let held: Record<string, (() => void)[]>;
const names: Record<string, string> = { alpha: "渡鸦旅店", beta: "灰烬王座" };
const snapshot = (id: string) => ({
  id,
  name: names[id],
  premise: "背景",
  dm_profile: "demo",
  characters: [],
  events: [],
  busy: false,
  paused: false,
  round: 1,
  error: "",
  activity: "",
  is_host: true,
  member_id: "host",
  read_cursor: 0,
  revision: 0,
  initiative: [],
});
const title = () => container.querySelector(".campaign-title h1")?.textContent;
const link = (name: string) =>
  [...container.querySelectorAll<HTMLButtonElement>(".room-link")].find((b) =>
    b.textContent?.includes(name),
  )!;
const flush = () => act(async () => {});

beforeEach(() => {
  (globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
  streams = {};
  held = {};
  const storage = new Map<string, string>();
  vi.stubGlobal("localStorage", {
    getItem: (k: string) => storage.get(k) ?? null,
    setItem: (k: string, v: string) => storage.set(k, v),
  });
  vi.spyOn(HTMLElement.prototype, "scrollTo").mockImplementation(() => {});
  vi.stubGlobal(
    "EventSource",
    class {
      onmessage: any;
      onopen: any;
      onerror: any;
      constructor(url: string) {
        streams[url.split("/")[3]] = this;
      }
      close() {}
      addEventListener(type: string, listener: () => void) {
        (this as any)[type] = listener;
      }
    },
  );
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      if (url === "/api/bootstrap")
        return {
          ok: true,
          json: async () => ({
            authenticated: true,
            account: { id: "host", username: "host", display_name: "主持者" },
            member_id: "host",
            is_owner: true,
            profiles: [{ id: "demo", name: "离线演示", model: "demo" }],
            rooms: Object.keys(names).map((id) => ({
              id,
              name: names[id],
              round: 1,
              is_host: true,
            })),
          }),
        };
      const id = url.split("/")[3];
      // A test can hold a campaign's responses back to simulate a slow request.
      if (held[id]) await new Promise<void>((done) => held[id].push(done));
      return { ok: true, json: async () => snapshot(id) };
    }),
  );
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

test("clicking another campaign in the sidebar switches to it and stays there", async () => {
  await act(async () => root.render(<App />));
  expect(title()).toBe(names.alpha);
  await act(async () => link(names.beta).click());
  await flush();
  expect(title()).toBe(names.beta);
  expect(link(names.beta).className).toContain("active");
  expect(localStorage.getItem("ember-room")).toBe("beta");
});

test("campaign deletion requires confirmation and returns to the refreshed lobby", async () => {
  const originalFetch = fetch;
  let deleted = false;
  vi.stubGlobal("fetch", vi.fn(async (url: string, options?: RequestInit) => {
    if (options?.method === "DELETE") {
      expect(url).toBe("/api/rooms/alpha");
      deleted = true;
      return { ok: true, json: async () => ({ ok: true }) };
    }
    const response = await originalFetch(url, options);
    if (url === "/api/bootstrap" && deleted) {
      const data = await response.json();
      return { ok: true, json: async () => ({ ...data, rooms: data.rooms.filter((room: any) => room.id !== "alpha") }) };
    }
    return response;
  }));
  const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
  await act(async () => root.render(<App />));
  await act(async () => container.querySelector<HTMLButtonElement>('[title="战役设置"]')!.click());
  const remove = () => [...container.querySelectorAll("button")].find((button) => button.textContent === "永久删除战役")!;
  await act(async () => remove().click());
  expect(deleted).toBe(false);
  expect(confirm).toHaveBeenCalledWith(expect.stringContaining(names.alpha));
  confirm.mockReturnValue(true);
  await act(async () => remove().click());
  expect(deleted).toBe(true);
  expect(title()).toBeUndefined();
  expect(link(names.alpha)).toBeUndefined();
  expect(link(names.beta)).toBeDefined();
  expect(localStorage.getItem("ember-room")).toBe("");
});

test("a deleted campaign stream clears the current view", async () => {
  await act(async () => root.render(<App />));
  await act(async () => streams.alpha.deleted());
  expect(title()).toBeUndefined();
  expect(container.textContent).toContain("该战役已被房主删除");
});

test("a late refresh of the campaign you just left does not pull you back", async () => {
  await act(async () => root.render(<App />));
  held.alpha = [];
  // The old campaign's stream fires; its refresh is still in flight…
  await act(async () => streams.alpha.onmessage());
  await act(async () => link(names.beta).click());
  await flush();
  expect(title()).toBe(names.beta);
  // …and lands only after the switch.
  await act(async () => held.alpha.forEach((done) => done()));
  await flush();
  expect(title()).toBe(names.beta);
});

test("switching is not blocked while another request is pending", async () => {
  await act(async () => root.render(<App />));
  held.alpha = [];
  // A host action on the current campaign is still waiting on the server.
  const pause = [...container.querySelectorAll("button")].find((b) =>
    b.textContent?.includes("暂停"),
  )!;
  await act(async () => pause.click());
  await act(async () => link(names.beta).click());
  await flush();
  expect(title()).toBe(names.beta);
  await act(async () => held.alpha.forEach((done) => done()));
  await flush();
  expect(title()).toBe(names.beta);
});

test("a host can create a separate campaign from a saved scene", async () => {
  const originalFetch = fetch;
  const oldText = "路牌给出了两个方向。";
  const future = "原分支已经深入废墟。";
  let created = false;
  const row = (seq: number, text: string) => ({seq, text, kind: "narration", actor: "DM", at: "2026-12-01T12:00:00Z"});
  vi.stubGlobal("fetch", vi.fn(async (url: string, options?: RequestInit) => {
    if (url === "/api/rooms/alpha/checkpoints") {
      return {ok: true, json: async () => ({checkpoints: [{event_seq: 3, scene_round: 2, text: oldText}]})};
    }
    if (url === "/api/rooms/alpha/checkpoints/3/branch") {
      expect(options?.method).toBe("POST");
      expect(JSON.parse(String(options?.body)).request_id).toBeTruthy();
      created = true;
      return {ok: true, json: async () => ({room_id: "fork"})};
    }
    if (url === "/api/rooms/fork") {
      return {ok: true, json: async () => ({
        ...snapshot("fork"), name: "渡鸦旅店 · 第2幕分支", round: 3, events: [row(3, oldText)],
      })};
    }
    if (url === "/api/rooms/alpha") {
      return {ok: true, json: async () => ({
        ...snapshot("alpha"), round: 4, events: [row(3, oldText), row(6, future)],
      })};
    }
    return originalFetch(url, options);
  }));
  const button = (text: string) =>
    [...container.querySelectorAll("button")].find(element => element.textContent?.trim() === text)!;
  await act(async () => root.render(<App />));
  expect(container.textContent).toContain(future);
  await act(async () => button("剧情存档").click());
  await act(async () => button("从这里另开分支").click());
  expect(container.textContent).toContain("下一次行动从第 3 幕开始");
  await act(async () => button("创建并进入分支").click());
  expect(created).toBe(true);
  expect(title()).toBe("渡鸦旅店 · 第2幕分支");
  expect(container.textContent).toContain(oldText);
  expect(container.textContent).not.toContain(future);
  expect(localStorage.getItem("ember-room")).toBe("fork");
});
