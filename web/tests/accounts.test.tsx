import React, { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { beforeEach, afterEach, expect, test, vi } from "vitest";
import { App } from "../src/main";

if (!HTMLElement.prototype.scrollTo) HTMLElement.prototype.scrollTo = () => {};
let root: Root, container: HTMLDivElement, logged: boolean, legacy: boolean;
let room: any;
const account = { id: "player", username: "player", display_name: "米拉玩家" };
const response = (data: unknown) => ({ ok: true, json: async () => data });

beforeEach(() => {
  (globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
  logged = false;
  legacy = false;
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
      close() {}
      addEventListener() {}
    },
  );
  room = {
    id: "campaign",
    name: "渡鸦旅店的来信",
    premise: "雨夜的旅店。",
    dm_profile: "demo",
    characters: [
      {
        id: "other",
        name: "艾林",
        role: "游侠",
        mode: "human",
        owner: "host",
        owner_name: "主持玩家",
        profile_id: "demo",
        control_version: 0,
        hp: 12,
        max_hp: 12,
        ac: 13,
        conditions: [],
        can_control: false,
      },
      {
        id: "mine",
        name: "米拉",
        role: "法师",
        mode: "human",
        owner: "player",
        owner_name: "米拉玩家",
        profile_id: "demo",
        control_version: 1,
        hp: 8,
        max_hp: 8,
        ac: 12,
        conditions: [],
        can_control: true,
      },
    ],
    events: [
      {
        seq: 1,
        kind: "narration",
        actor: "DM",
        text: "旅店里燃着温暖的炉火。",
        at: "2026-11-09T01:00:00Z",
      },
    ],
    busy: false,
    paused: false,
    round: 2,
    error: "",
    activity: "",
    is_host: false,
    member_id: "player",
    read_cursor: 0,
    revision: 0,
    initiative: [],
  };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, options?: RequestInit) => {
      if (url === "/api/bootstrap")
        return response({
          authenticated: logged,
          legacy_available: legacy,
          account: logged ? account : null,
          member_id: logged ? "player" : "",
          is_owner: false,
          rooms: logged
            ? [
                {
                  id: "campaign",
                  name: room.name,
                  round: 2,
                  character: { id: "mine", name: "米拉", mode: "human" },
                },
              ]
            : [],
          profiles: logged
            ? [{ id: "demo", name: "离线演示", model: "demo" }]
            : [],
        });
      if (url === "/api/auth/login" || url === "/api/auth/register") {
        logged = true;
        return response({ account });
      }
      if (url === "/api/auth/logout") {
        logged = false;
        return response({ ok: true });
      }
      if (url === "/api/join") {
        expect(logged).toBe(true);
        return response({ room_id: "campaign" });
      }
      return response(structuredClone(room));
    }),
  );
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  history.replaceState({}, "", "/");
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});
async function render() {
  await act(async () => root.render(<App />));
}
async function type(name: string, value: string) {
  const input = container.querySelector(`input[name="${name}"]`)!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      "value",
    )!.set!.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
}
async function login() {
  await type("username", "player");
  await type("password", "strong-password");
  await act(async () => {
    container
      .querySelector("form")!
      .dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
  });
}

test("logged-out visitors get a login screen without campaign data or controls", async () => {
  await render();
  expect(container.querySelector(".auth-card")?.textContent).toContain(
    "登录",
  );
  expect(container.querySelector(".game-grid")).toBeNull();
  expect(container.querySelector(".sidebar")).toBeNull();
});
test("login restores campaign and exposes only the bound character in the composer", async () => {
  vi.stubGlobal("crypto", {
    getRandomValues(bytes: Uint8Array) {
      return bytes.fill(7);
    },
  });
  await render();
  await login();
  expect(container.querySelector(".auth-card")).toBeNull();
  expect(
    Array.from(container.querySelectorAll(".character-tabs button")).map(
      (b) => b.textContent,
    ),
  ).toEqual(["米拉"]);
  expect(container.querySelector(".account-menu")?.textContent).toContain(
    "米拉玩家",
  );
  await act(async () => [...container.querySelectorAll<HTMLButtonElement>(".story-top-button")].find(button => button.textContent === "队伍")!.click());
  const cards = container.querySelectorAll(".character-card");
  expect(cards[0].textContent).not.toContain("交给 AI");
  expect(cards[1].textContent).toContain("你的固定角色");
  const call = (fetch as any).mock.calls.find(
    (c: any[]) => c[0] === "/api/auth/login",
  );
  expect(JSON.parse(call[1].body)).toEqual({
    username: "player",
    password: "strong-password",
  });
});
test("logout clears the campaign view and returns to login", async () => {
  logged = true;
  await render();
  const button = container.querySelector(
    ".account-menu button",
  ) as HTMLButtonElement;
  await act(async () => button.click());
  expect(container.querySelector(".auth-card")).not.toBeNull();
  expect(container.querySelector(".game-grid")).toBeNull();
});
test("invitation waits until after login and then joins the fixed role", async () => {
  history.replaceState({}, "", "/?invite=valid-one-time-invite");
  await render();
  expect(
    (fetch as any).mock.calls.some((c: any[]) => c[0] === "/api/join"),
  ).toBe(false);
  await login();
  expect(
    (fetch as any).mock.calls.some((c: any[]) => c[0] === "/api/join"),
  ).toBe(true);
  expect(location.search).toBe("");
  expect(container.querySelector(".character-tabs")?.textContent).toBe("米拉");
});
test("old browser identity is offered registration with explicit migration notice", async () => {
  legacy = true;
  await render();
  expect(container.querySelector(".auth-card")?.textContent).toContain(
    "原有战役、个人角色和阅读进度将一并保留",
  );
  expect(container.querySelector(".auth-card h1")?.textContent).toContain(
    "注册账号",
  );
});

test("regular accounts can open the new-campaign form without server-admin rights", async () => {
  logged = true;
  await render();
  const home = container.querySelector(".breadcrumb button") as HTMLButtonElement;
  await act(async () => home.click());
  const create = [...container.querySelectorAll("button")].find((b) =>
    b.textContent?.includes("新建战役"),
  );
  expect(create).toBeDefined();
  await act(async () => create!.click());
  expect(container.querySelector(".modal")?.textContent).toContain(
    "新建战役",
  );
  expect(
    [...container.querySelectorAll(".side-link")].some((b) =>
      b.textContent?.includes("模型与连接"),
    ),
  ).toBe(false);
});

test("a non-admin campaign creator sees host identity and campaign settings without model-key editing", async () => {
  logged = true;
  room.is_host = true;
  await render();
  expect(container.querySelector(".account-role")?.textContent).toBe(
    "本团主持",
  );
  const settings = container.querySelector(
    'button[title="战役设置"]',
  ) as HTMLButtonElement;
  await act(async () => settings.click());
  expect(container.querySelector(".modal")?.textContent).toContain(
    "模型由服务器管理员统一配置",
  );
  expect(
    [...container.querySelectorAll(".modal button")].some((b) =>
      b.textContent?.includes("管理模型与连接"),
    ),
  ).toBe(false);
});
