import React, { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { App } from "../src/main";

if (!HTMLElement.prototype.scrollTo) HTMLElement.prototype.scrollTo = () => {};
let root: Root;
let container: HTMLDivElement;
let snapshot: any;
let stream: any;
const scrolls = vi.fn();
const intro = "雨水沿旧旅店的屋檐落下。信使把铜徽章推到桌面。";
const event = (seq: number, kind: string, text: string) => ({
  seq,
  kind,
  text,
  actor: "DM",
  at: "2026-11-09T01:00:00Z",
});

beforeEach(() => {
  (globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
  const storage = new Map<string, string>();
  vi.stubGlobal("localStorage", {
    getItem: (key: string) => storage.get(key) ?? null,
    setItem: (key: string, value: string) => {
      storage.set(key, value);
    },
    removeItem: (key: string) => {
      storage.delete(key);
    },
    clear: () => storage.clear(),
  });
  snapshot = {
    id: "scene-1",
    name: "渡鸦旅店的来信",
    premise: "公开背景：北边的灯塔再次亮起。",
    dm_profile: "demo",
    characters: [
      {
        id: "pc",
        name: "艾林",
        role: "游侠",
        mode: "human",
        owner: "host",
        profile_id: "demo",
        control_version: 0,
        hp: 12,
        max_hp: 12,
        ac: 13,
        conditions: [],
        can_control: true,
      },
    ],
    events: [event(1, "system", "战役已建立。")],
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
  };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => ({
      ok: true,
      json: async () =>
        url === "/api/bootstrap"
          ? {
              member_id: "host",
              authenticated: true,
              account: { id: "host", username: "host", display_name: "主持者" },
              is_owner: true,
              profiles: [{ id: "demo", name: "离线演示", model: "demo" }],
              rooms: [{ id: "scene-1", name: snapshot.name, round: 1 }],
            }
          : url === "/api/dnd/catalog"
            ? {spells:[], weapons:{}}
            : structuredClone(snapshot),
    })),
  );
  vi.stubGlobal(
    "EventSource",
    class {
      onmessage: any;
      onopen: any;
      onerror: any;
      constructor() {
        stream = this;
      }
      close() {}
      addEventListener() {}
    },
  );
  vi.spyOn(HTMLElement.prototype, "scrollTo").mockImplementation(scrolls);
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(async () => {
  if (root) await act(async () => root.unmount());
  container?.remove();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  scrolls.mockClear();
});
async function render() {
  await act(async () => root.render(<App />));
}
async function update() {
  await act(async () => stream.onmessage());
}

async function openStoryMenu(label:string) {
  const button=[...container.querySelectorAll<HTMLButtonElement>(".story-top-button")].find(row=>row.textContent===label)!;
  await act(async()=>button.click());
}

test("DM narration renders paired bold markers without interpreting HTML", async () => {
  const text = "**凡达林｜石丘旅馆**\n\n桌上放着**旧地图**。<img src=x>，还有 **未闭合";
  snapshot.events.push(event(2, "narration", text));
  await render();
  const body = container.querySelector(".narrative-copy")!;
  expect([...body.querySelectorAll("strong")].map(node => node.textContent)).toEqual(["凡达林｜石丘旅馆", "旧地图"]);
  expect(body.textContent).toBe("凡达林｜石丘旅馆\n\n桌上放着旧地图。<img src=x>，还有 **未闭合");
  expect(body.querySelector("img")).toBeNull();
});

test("the campaign heading shows the server clock and updates with the room", async () => {
  snapshot.ruleset = "dnd2024";
  snapshot.world_clock = {day:1, time:"08:00", label:"第 1 天 上午 08:00"};
  const clock = () => container.querySelector('[title="游戏内时刻"]')?.textContent;
  await render();
  expect(clock()).toBe("世界时间 · 第 1 天 上午 08:00");
  snapshot.world_clock = {day:2, time:"20:00", label:"第 2 天 晚上 20:00"};
  await update();
  expect(clock()).toBe("世界时间 · 第 2 天 晚上 20:00");
});

test("the lobby chooses CoC and creates the original investigation with that ruleset", async () => {
  const previous = vi.mocked(fetch).getMockImplementation()!;
  const creations: any[] = [];
  vi.mocked(fetch).mockImplementation(async (url, options) => {
    if (url === "/api/bootstrap") {
      const response = await previous(url, options);
      const boot = await response.json();
      return {...response, json: async () => ({...boot, rooms: []})} as Response;
    }
    if (url === "/api/rooms" && options?.method === "POST") {
      creations.push(JSON.parse(String(options.body)));
      snapshot.ruleset = "coc7";
      snapshot.characters[0].coc = {configured:false};
    }
    return previous(url, options);
  });
  const click = (label: string) => act(async () => {
    [...container.querySelectorAll("button")].find(b => b.textContent?.trim() === label)!.click();
  });
  await render();
  await click("CoC 7");
  expect(container.querySelector(".app-shell")?.classList.contains("coc-theme")).toBe(true);
  expect(document.documentElement.dataset.campaignTheme).toBe("coc");
  await click("D&D 2024");
  expect(document.documentElement.dataset.campaignTheme).toBeUndefined();
  await click("CoC 7");
  await click("新建战役");
  const form = [...container.querySelectorAll("form")].find(f => f.textContent?.includes("钟楼底下的回声"))!;
  await act(async () => form.dispatchEvent(new Event("submit", {bubbles:true, cancelable:true})));
  expect(creations).toEqual([expect.objectContaining({ruleset:"coc7", coc_example:true, name:"钟楼底下的回声"})]);
  await click("艾林 · 角色卡");
  expect(container.textContent).toContain("创建调查员");
});

test("CoC shows SAN beneath HP in the party and keeps another investigator's private sheet private", async () => {
  snapshot.ruleset = "coc7";
  snapshot.characters[0].coc = {configured:true, san:47, skills:{mythos:4}};
  snapshot.characters.push({...snapshot.characters[0], id:"other", name:"邵", owner:"other",
    can_control:false, coc:{configured:true}});
  await render();
  await openStoryMenu("队伍与主持");
  const [own, other] = [...container.querySelectorAll(".character-card")];
  const sanity = own.querySelector(".san-row")!;
  expect(sanity.previousElementSibling?.classList.contains("hp-row")).toBe(true);
  expect(sanity.textContent).toContain("47 / 95");
  expect(other.querySelector(".san-row")).toBeNull();
});

test("CoC Keeper panel sends a private clue to the selected investigator", async () => {
  snapshot.ruleset = "coc7";
  snapshot.characters[0].coc = {configured:true, san:50};
  snapshot.characters.push({...snapshot.characters[0], id:"other", name:"陈", owner:"other"});
  const previous = vi.mocked(fetch).getMockImplementation()!;
  const requests: unknown[] = [];
  vi.mocked(fetch).mockImplementation(async (url, options) => {
    if (url === "/api/rooms/scene-1/coc/keeper") {
      requests.push(JSON.parse(String(options?.body)));
    }
    return previous(url, options);
  });
  await render();
  await openStoryMenu("队伍与主持");
  await act(async () => {
    [...container.querySelectorAll("button")].find(b => b.textContent?.trim() === "主持操作")!.click();
  });
  const text = "她发现窗台下有一枚铁钥匙。";
  const form = [...container.querySelectorAll("form")].find(f => f.textContent?.includes("私发线索"))!;
  await act(async () => {
    const select = form.querySelector("select")!;
    select.value = "other";
    select.dispatchEvent(new Event("change", {bubbles:true}));
    const textarea = form.querySelector("textarea")!;
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(textarea, text);
    textarea.dispatchEvent(new Event("input", {bubbles:true}));
  });
  await act(async () => form.querySelector("button")!.click());
  expect(requests).toEqual([{op:"clue", actor_id:"other", text}]);
  expect(form.textContent).toContain("线索已发送给 陈");
});

test("a CoC host can look up the bound module and open the cited PDF page", async () => {
  snapshot.ruleset = "coc7";
  snapshot.adventure = {collection_id:"the-haunting", title:"闹鬼屋", edition:"7"};
  snapshot.characters[0].coc = {configured:true, san:50};
  const entry = {id:"the-haunting:page-019:text-001", title:"The Boston Globe", locator:{kind:"pdf_page", page:19}};
  const previous = vi.mocked(fetch).getMockImplementation()!;
  const library = "/api/rooms/scene-1/library";
  vi.mocked(fetch).mockImplementation(async (url, options) => {
    const response = (data: unknown) => ({ok:true, json:async () => data}) as Response;
    if (url === library + "/adventure") return response({
      contents:[entry], assets:[{id:"the-haunting:source-pdf", title:"原版模组 PDF", kind:"source_pdf"}],
    });
    if (String(url).startsWith(library + "/search?")) {
      const params = new URL(String(url), "http://localhost").searchParams;
      expect(params.get("q")).toBe("波士顿环球报");
      expect(params.get("collection_id")).toBe("the-haunting");
      return response({results:[{...entry, text:"Keeper excerpt"}]});
    }
    return previous(url, options);
  });
  await render();
  const click = (label: string) => act(async () => {
    [...container.querySelectorAll("button")].find(b => b.textContent?.trim() === label)!.click();
  });
  await openStoryMenu("队伍与主持");
  await act(async () => {
    [...container.querySelectorAll(".tool-button")].find(b => b.querySelector("strong")?.textContent === "模组资料")!
      .dispatchEvent(new MouseEvent("click", {bubbles:true}));
  });
  const input = container.querySelector<HTMLInputElement>(".adventure-library input")!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, "波士顿环球报");
    input.dispatchEvent(new Event("input", {bubbles:true}));
  });
  await click("查询");
  await click("The Boston Globe · 第 19 页");
  expect(container.textContent).toContain("Keeper excerpt");
  expect(container.querySelector('a[href$="#page=19"]')?.getAttribute("href")).toBe(
    library + "/assets/the-haunting%3Asource-pdf#page=19",
  );
});

test("choosing a CoC occupation loads editable skill values and preserves the investigator's persona", async () => {
  snapshot.ruleset = "coc7";
  snapshot.characters[0].coc = {configured:false};
  snapshot.characters[0].persona = "记得每位患者的名字。";
  const attributes = {str:50, con:60, siz:50, dex:50, app:50, int:70, pow:60, edu:80};
  snapshot.coc_catalog = {attributes:{con:"体质"}, skills:{medicine:["医学",1]}, occupations:[
    {id:"journalist", name:"记者", attributes, skills:{}, luck:50, persona:"采访"},
    {id:"doctor", name:"医生", attributes, skills:{medicine:70}, luck:50, persona:"先观察症状。"},
  ]};
  const previous = vi.mocked(fetch).getMockImplementation()!;
  const submissions: any[] = [];
  vi.mocked(fetch).mockImplementation(async (url, options) => {
    if (options?.method === "PUT" && String(url).endsWith("/coc/investigators/pc")) {
      submissions.push(JSON.parse(String(options.body)));
    }
    return previous(url, options);
  });
  await render();
  const button = (label:string) => [...container.querySelectorAll("button")].find(b => b.textContent?.trim() === label);
  if (!button("艾林 · 角色卡")) await act(async () => (button("队伍与主持") ?? button("队伍"))!.click());
  await act(async () => button("艾林 · 角色卡")!.click());
  const form = container.querySelector<HTMLFormElement>("form.coc-panel")!;
  const preset = form.querySelector("select")!;
  await act(async () => {
    preset.value = "doctor";
    preset.dispatchEvent(new Event("change", {bubbles:true}));
  });
  expect(button("女性款")!.querySelector("img")!.src).toContain("doctor-female.webp");
  await act(async () => button("女性款")!.click());
  const skill = form.querySelector<HTMLInputElement>('input[aria-label="医学"]')!;
  expect(skill.value).toBe("70");
  expect(form.querySelector("textarea")!.value).toBe("记得每位患者的名字。");
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(skill, "65");
    skill.dispatchEvent(new Event("input", {bubbles:true}));
  });
  await act(async () => form.dispatchEvent(new Event("submit", {bubbles:true, cancelable:true})));
  expect(submissions).toEqual([expect.objectContaining({occupation:"医生", portrait_occupation:"doctor", portrait_style:"female", skills:{medicine:65}, persona:"记得每位患者的名字。"})]);
});

test("the lucky decision stays on the narrative page and submits the selected choice", async () => {
  snapshot.events.push(event(2, "narration", intro), {
    ...event(3, "check_request", "DM 请求运动检定"), check_id: "check-1",
  });
  snapshot.pending_checks = [{id: "check-1", actor_id: "pc", label: "运动检定"}];
  snapshot.rule_windows = [{id: "rule-1", actor_id: "pc", check_id: "check-1",
    definition_id: "story-check.lucky", name: "幸运 · 消耗 1 点获得优势", can_answer: true,
    choices: ["accept", "decline"], decline: "decline", control_version: 0}];
  const previous = vi.mocked(fetch).getMockImplementation()!;
  const decisions: string[] = [];
  vi.mocked(fetch).mockImplementation(async (url, options) => {
    if (String(url).endsWith("/rules/decision")) {
      decisions.push(JSON.parse(String(options?.body)).choice);
      snapshot.rule_windows = [];
      snapshot.pending_checks = [];
      snapshot.revision++;
    }
    return previous(url, options);
  });
  await render();
  const card = container.querySelector(".story-rolls > .story-rule-decision")!;
  const choices = [...card.querySelectorAll("button")];
  expect(choices.map(b => b.textContent)).toEqual(["使用幸运", "不使用"]);
  expect(container.querySelector('[aria-label="叙事场景"]')).not.toBeNull();
  await act(async () => choices[1].click());
  expect(decisions).toEqual(["decline"]);
  expect(container.querySelector(".story-rule-decision")).toBeNull();
});

test("opens the tabletop side conversation and returns to the same adventure", async () => {
  snapshot.events.push(event(2, "narration", intro));
  const previous = vi.mocked(fetch).getMockImplementation()!;
  const sent: any[] = [];
  vi.mocked(fetch).mockImplementation(async (url, options) => {
    if (!String(url).endsWith("/companion-chat")) return previous(url, options);
    if (options?.method === "POST") sent.push(JSON.parse(String(options.body)));
    return {
      ok: true,
      json: async () => options?.method === "POST" ? {ok:true} : {
        messages: [], busy: false, error: "", can_retry: false, has_older: false,
        guest_options: [],
        companions: [{id:"deepseek",name:"DeepSeek",available:true}, {id:"claude",name:"Claude",available:true}],
      },
    } as Response;
  });
  await render();
  const click = async (label:string) => {
    const button = [...container.querySelectorAll("button")].find(b => b.textContent?.trim() === label)!;
    await act(async () => button.click());
  };
  await click("桌外聊天");
  expect(container.textContent).not.toContain("请谁回复");
  await click("邀请伙伴讨论");
  expect(container.textContent).not.toContain("按选择顺序发言");
  const input = container.querySelector<HTMLTextAreaElement>('textarea[aria-label="讨论话题"]')!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(input, "聊聊下雨天。");
    input.dispatchEvent(new Event("input", {bubbles:true}));
  });
  await click("开始讨论");
  expect(sent).toEqual([expect.objectContaining({op:"discuss", text:"聊聊下雨天。"})]);
  expect(sent[0]).not.toHaveProperty("speakers");
  // Chat shares the story panel: no separate dialog, and the action composer is swapped out.
  expect(container.querySelector('[role="dialog"]')).toBeNull();
  expect(container.querySelector('[aria-label="桌外聊天记录"]')).not.toBeNull();
  expect(container.querySelector(".narrative-stage")).toBeNull();
  await act(async () => container.querySelector<HTMLButtonElement>('.channel-tabs [role="tab"]')!.click());
  expect(container.querySelector('[aria-label="桌外聊天记录"]')).toBeNull();
  expect(container.querySelector(".narrative-copy")?.textContent).toContain(intro);
  expect(container.querySelector('textarea[aria-label="角色行动"]')).not.toBeNull();
});

test("new side-chat messages show an unread count on the chat channel tab", async () => {
  snapshot.events.push(event(2, "narration", intro));
  let messages:any[] = [{seq:1, kind:"human", name:"主持者", text:"大家好"}];
  const previous = vi.mocked(fetch).getMockImplementation()!;
  vi.mocked(fetch).mockImplementation(async (url, options) => {
    if (!String(url).endsWith("/companion-chat")) return previous(url, options);
    return {ok:true, json:async () => ({messages, busy:false, error:"", can_retry:false, has_older:false, guest_options:[],
      companions:[{id:"deepseek",name:"DeepSeek",available:true}]})} as Response;
  });
  await render();
  const tab = () => [...container.querySelectorAll<HTMLButtonElement>(".channel-tabs button")].find(b => b.textContent?.includes("桌外聊天"))!;
  expect(tab().querySelector(".channel-count")).toBeNull();
  messages = [...messages, {seq:2, kind:"companion", name:"DeepSeek", text:"你好", companion_id:"deepseek"},
    {seq:3, kind:"companion", name:"DeepSeek", text:"下一步呢？", companion_id:"deepseek"}];
  snapshot.revision++;
  await update();
  expect(tab().querySelector(".channel-count")?.textContent).toBe("2");
  await act(async () => tab().click());
  expect(container.querySelector('[aria-label="桌外聊天记录"]')?.textContent).toContain("下一步呢？");
  expect(tab().querySelector(".channel-count")).toBeNull();
});

test("story distinguishes the AI performer from the character and the human takeover", async () => {
  snapshot.characters.push({
    ...snapshot.characters[0],
    id: "companion", name: "林汐", role: "法师", mode: "ai", owner: null,
    can_control: false, companion_id: "deepseek",
  });
  snapshot.events.push(
    event(2, "narration", intro),
    {...event(3, "action", "我沿着岸边看看。"), actor: "林汐", character_id: "companion",
      controller: "ai", companion_id: "deepseek"},
    {...event(4, "action", "我回到石阶上。"), actor: "林汐", character_id: "companion",
      controller: "human"},
  );
  await render();
  await openStoryMenu("队伍与主持");
  const card = [...container.querySelectorAll(".character-card")].find(row => row.textContent?.includes("林汐"))!;
  expect(card.querySelector('img[alt="DeepSeek 头像"]')).not.toBeNull();
  Object.assign(snapshot.characters[1], {mode:"human", owner:"guest", owner_name:"青禾"});
  snapshot.revision += 1;
  await update();
  expect(card.querySelector('img[alt="DeepSeek 头像"]')).toBeNull();
  expect(card.querySelector('[aria-label="真人玩家头像"]')).not.toBeNull();
  await openStoryMenu("记录");
  const ai = container.querySelector("#event-3")!;
  expect(ai.querySelector("strong")?.textContent).toBe("林汐");
  expect(ai.textContent).toContain("由 DeepSeek 饰演");
  expect(ai.querySelector('img[alt="DeepSeek 头像"]')).not.toBeNull();
  expect(container.querySelector("#event-4 img")).toBeNull();
  expect(container.querySelector('#event-4 [aria-label="真人玩家头像"]')).not.toBeNull();
});

test("a prepared party is confirmed above the stage before the host can generate opening narration", async () => {
  snapshot.party_setup = true;
  snapshot.party_confirmed = false;
  snapshot.characters[0].dnd = {configured:true};
  const oldFetch = vi.mocked(fetch).getMockImplementation()!;
  const requests: string[] = [];
  vi.mocked(fetch).mockImplementation(async (url,options)=>{
    if (String(url).endsWith("/dnd/command")) {
      requests.push(JSON.parse(String(options?.body)).command.op);
      snapshot.party_confirmed = true;
    } else if (String(url).endsWith("/turn")) {
      requests.push("turn");
      snapshot.events.push(event(2,"narration",intro));
    }
    return oldFetch(url,options);
  });
  await render();

  const stage = container.querySelector(".narrative-stage")!;
  const preparation = container.querySelector(".story-preparation")!;
  expect(preparation.compareDocumentPosition(stage) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(container.querySelector(".story-opening")).toBeNull();
  const confirmation = preparation.querySelector<HTMLButtonElement>("button.primary")!;
  expect(confirmation.textContent).toContain("确认队伍");
  expect(confirmation.disabled).toBe(false);
  await act(async()=>confirmation.click());
  expect(requests).toEqual(["confirm_party"]);
  expect(container.querySelector(".story-preparation")).toBeNull();

  const start = container.querySelector<HTMLButtonElement>(".story-opening button")!;
  expect(start.disabled).toBe(false);
  expect(start.compareDocumentPosition(stage) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  await act(async()=>start.click());
  expect(requests).toEqual(["confirm_party","turn"]);
  expect(container.querySelector(".narrative-copy")?.textContent).toContain(intro);
});

test("initial scene shows background and waits for DM opening before enabling actions", async () => {
  await render();
  expect(container.querySelector(".narrative-copy")?.textContent).toContain("公开背景");
  expect(container.querySelector(".feed-empty")?.textContent).toContain("生成开场");
  expect(
    (
      container.querySelector(
        'textarea[aria-label="角色行动"]',
      ) as HTMLTextAreaElement
    ).disabled,
  ).toBe(true);
});

test("DM opening is rendered in main feed and background stays available after starting", async () => {
  await render();
  snapshot.events.push(event(2, "narration", intro));
  snapshot.round = 2;
  await update();
  expect(
    container.querySelector(".narrative-copy")?.textContent,
  ).toContain(intro);
  await openStoryMenu("记录");
  expect(
    container.querySelector(".campaign-background")?.textContent,
  ).toContain(snapshot.premise);
  expect(
    container.querySelector(".campaign-background")?.hasAttribute("open"),
  ).toBe(false);
  expect(
    (
      container.querySelector(
        'textarea[aria-label="角色行动"]',
      ) as HTMLTextAreaElement
    ).disabled,
  ).toBe(false);
  await openStoryMenu("队伍与主持");
  expect(container.querySelector(".host-controls")?.textContent).toContain("剧情会自动推进");
  expect(scrolls).toHaveBeenCalledWith(
    expect.objectContaining({ behavior: "auto" }),
  );
});

test("reading earlier text is not interrupted; new narration gets a visible jump link", async () => {
  snapshot.events.push(event(2, "narration", intro));
  snapshot.round = 2;
  await render();
  await openStoryMenu("记录");
  const feed = container.querySelector(".story-feed") as HTMLElement;
  Object.defineProperty(feed, "scrollHeight", { value: 1600 });
  Object.defineProperty(feed, "clientHeight", { value: 290 });
  await act(async () => feed.dispatchEvent(new Event("scroll")));
  scrolls.mockClear();
  snapshot.events.push(event(3, "narration", "新的局面：马车在门外停下。"));
  await update();
  expect(scrolls).not.toHaveBeenCalled();
  const jump = Array.from(container.querySelectorAll("button")).find((b) =>
    b.textContent?.includes("回到最新"),
  )!;
  expect(jump).toBeDefined();
  await act(async () => jump.click());
  expect(scrolls).toHaveBeenCalledTimes(1);
});

test("exploration rulings stay in the original record without interrupting the story feed", async () => {
  snapshot.events.push(event(2, "narration", intro));
  await render();
  scrolls.mockClear();
  const exploration = {
    ...event(3, "rules", "内部裁定：抵达倒马弯道"),
    operation: "exploration_ruling",
  };
  snapshot.events.push(exploration);
  await update();
  expect(container.querySelector(".story-feed #event-3")).toBeNull();
  expect(scrolls).not.toHaveBeenCalled();
  snapshot.events.push(event(4, "rules", "游侠恢复 2 点生命值。"));
  snapshot.events.push(event(5, "narration", "你们看见两匹倒在路上的马。"));
  await update();
  await openStoryMenu("记录");
  expect(container.querySelector(".story-feed #event-4")?.textContent).toContain("游侠恢复");
  expect(container.querySelector(".story-feed #event-5")?.textContent).toContain("两匹");

  const fetchMock = vi.mocked(fetch);
  const original = fetchMock.getMockImplementation()!;
  fetchMock.mockImplementation(async (url, options) =>
    url === "/api/rooms/scene-1/recap"
      ? { ok: true, json: async () => ({ from: 0, until: 5, text: "", fallback: true, events: snapshot.events }) } as Response
      : original(url, options),
  );
  await act(async () => container.querySelector<HTMLButtonElement>('button[title="前情提要"]')!.click());
  expect(container.querySelector(".recap-events #event-3")?.textContent).toContain(exploration.text);
});

test("busy status changes do not scroll the narration away", async () => {
  snapshot.events.push(event(2, "narration", intro));
  snapshot.round = 2;
  await render();
  scrolls.mockClear();
  snapshot.busy = true;
  snapshot.activity = "米拉正在思考";
  await update();
  expect(container.querySelector(".story-stage-status")?.textContent).toContain(
    "米拉正在思考",
  );
  expect(scrolls).not.toHaveBeenCalled();
});

test("a pending DM check is rolled from its own feed entry", async () => {
  const roll = vi.fn();
  const fetchMock = vi.mocked(fetch);
  const original = fetchMock.getMockImplementation()!;
  fetchMock.mockImplementation(async (url: any, options?: any) => {
    if (url === "/api/rooms/scene-1/dnd/command") {
      roll(JSON.parse(options.body).command);
      snapshot.pending_checks = [];
      snapshot.events.push(event(6, "rules", "威吓检定成功。"));
      return { ok: true, json: async () => ({}) } as Response;
    }
    return original(url, options);
  });
  snapshot.events.push(event(2, "narration", intro));
  await render();
  snapshot.pending_checks = [{ id: "check-1", actor_id: "pc", label: "威吓检定" }];
  snapshot.events.push(
    { ...event(3, "check_request", "已取消的检定"), check_id: "old-check" },
    { ...event(4, "check_request", "DM 请求艾林进行威吓检定。"), check_id: "check-1" },
  );
  await update();
  await openStoryMenu("记录");
  const check = container.querySelector(".story-feed #event-4")!;
  const confirm = check.querySelector<HTMLButtonElement>("button.primary")!;
  expect(confirm.textContent).toBe("确认掷骰");
  expect(container.querySelector("#event-3 button")).toBeNull();
  expect(container.querySelectorAll(".story-feed button.primary")).toHaveLength(1);

  scrolls.mockClear();
  snapshot.events.push(event(5, "narration", "等候检定结果。"));
  await update();
  expect(scrolls).not.toHaveBeenCalled();
  await act(async () => confirm.click());
  expect(roll).toHaveBeenCalledWith({ op: "resolve_check", check_id: "check-1" });
  expect(container.querySelector("#event-4 button")).toBeNull();
  expect(container.querySelector("#event-6")?.textContent).toContain("威吓检定成功。");
});

test.each([
  { apiProtocol: "anthropic", baseUrl: "https://example.com/v1" },
  { apiProtocol: "gemini", baseUrl: "https://example.com/v1beta" },
])("model settings save $apiProtocol protocol, stream compatibility and per-request timeout", async ({ apiProtocol, baseUrl }) => {
  const saved: any[] = [];
  const fetchMock = vi.mocked(fetch);
  const original = fetchMock.getMockImplementation()!;
  fetchMock.mockImplementation(async (url: any, options?: any) => {
    if (url === "/api/profiles") {
      saved.push(JSON.parse(options.body));
      return { ok: true, json: async () => ({ id: "slow-model" }) } as Response;
    }
    return original(url, options);
  });
  await render();
  await openStoryMenu("战役");
  const entry = [...container.querySelectorAll<HTMLButtonElement>("button")].find(b => b.textContent?.includes("模型与连接"))!;
  await act(async () => entry.click());
  const change = async (label: string, value: string) => {
    const input = [...container.querySelectorAll<HTMLLabelElement>("label")].find(l => l.textContent?.includes(label))!.querySelector("input")!;
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, value);
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
  };
  await change("配置名称", "慢速模型");
  await change("模型 ID", "slow-model");
  await change("接口基础地址", baseUrl);
  await change("最长等待", "600");
  const streaming = [...container.querySelectorAll<HTMLLabelElement>("label")].find(l => l.textContent?.includes("流式接收"))!.querySelector("input")!;
  expect(streaming.checked).toBe(true);
  const protocol = [...container.querySelectorAll<HTMLLabelElement>("label")].find(l => l.textContent?.includes("接口协议"))!.querySelector("select")!;
  await act(async () => {
    protocol.value = apiProtocol;
    protocol.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await act(async () => streaming.click());
  await act(async () => container.querySelector("form.form-card")!.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true })));
  expect(saved[0]).toMatchObject({ timeout_seconds: 600, stream: false, model: "slow-model", protocol: apiProtocol, base_url: baseUrl });
});

test.each(["legacy", "combat-v2.1"])("main app opens the %s map and returns to story after battle", async (kernel) => {
  snapshot.ruleset='dnd2024';
  const sheet={npc:false,weapons:['longsword'],prepared:[],slots:{},death:{dead:false,stable:false,successes:0,failures:0},resources:{second_wind:2},class_id:'fighter',level:1};
  snapshot.characters[0].dnd=sheet;
  snapshot.events.push(event(2,'narration',intro));
  await render();
  expect(container.querySelector('[aria-label="战斗地图"]')).toBeNull();
  const enemy={...structuredClone(snapshot.characters[0]),id:'enemy',name:'守卫',owner:null,mode:'ai',can_control:false,dnd:{...sheet,npc:true}};
  const budget={action:1,bonus:1,reaction:1,movement:30};
  snapshot.combat={active:true,encounter_id:'main-encounter',serial:1,turn_id:'main-encounter:1',round:1,index:0,order:['pc','enemy'],enemies:[enemy],positions:{pc:{x:0,y:1},enemy:{x:3,y:1}},budgets:{pc:budget,enemy:budget},map:{width:4,height:4,cell_size_ft:5,regions:[{id:'floor',name:'山路',runs:[[0,0,4],[1,0,4],[2,0,4],[3,0,4]],elevation_ft:0}],transitions:[],obstacles:[]}};
  const modern=kernel==="combat-v2.1";
  if (modern) {
    snapshot.combat.kernel=kernel;
    const fetchMock=vi.mocked(fetch);
    const previous=fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation(async (url, options) => {
      if (String(url).endsWith("/combat-v2")) return {
        ok:true,
        json:async () => ({
          encounter_id:snapshot.combat.encounter_id, revision:1, active:snapshot.combat.active,
          current_id:"pc", focus_id:"pc", can_act:true, driver:"human",
          phase:"battle", round:1, map:snapshot.combat.map, order:[], units:[], objects:[], zones:[],
          budget:{actions:1, bonus_actions:1, reactions:1, movement:30}, spell_slots:{}, resources:{},
          decisions:null, actions:[], weapons:[], reachable:[], end_conditions:[], events:[],
        }),
      } as Response;
      return previous(url, options);
    });
  }
  snapshot.battle_controller={actor_id:'pc',can_act:true};snapshot.reachable=[];snapshot.target_geometry={};snapshot.feature_options=[];snapshot.revision++;
  await update();
  expect(container.querySelector(modern?'[aria-label="六边形战场"]':'[aria-label="战斗地图"]')).toBeTruthy();
  expect(container.querySelector('.tactical-modal')).toBeTruthy();
  expect(container.querySelector('.tactical-modal')?.textContent).not.toContain('独立测试');
  expect(container.querySelector('.tactical-modal')?.textContent).not.toContain('结束本次测试');
  snapshot.combat.active=false;snapshot.combat.outcome='victory';snapshot.busy=true;snapshot.activity='DM 正在根据战果恢复剧情';snapshot.revision++;
  await update();
  expect(container.querySelector('.tactical-modal')).toBeNull();
  snapshot.busy=false;snapshot.combat.story_status='done';snapshot.events.push(event(3,'narration','战斗结束，山路重新安静下来。'));snapshot.revision++;
  await update();
  expect(container.querySelector('.narrative-copy')?.textContent).toContain('战斗结束，山路重新安静下来。');
  expect(container.querySelector('.tactical-modal')).toBeNull();
});

test("the story roll overlay confirms a spell check and shows its receipt without opening history",async()=>{
  snapshot.events.push(event(2,"narration",intro));
  await render();
  snapshot.pending_checks=[{id:"check-1",actor_id:"pc",label:"驯兽检定",power_id:"spell",power_name:"动物交谈"}];
  snapshot.events.push({...event(3,"check_request","检定"),check_id:"check-1"});
  await update();
  const card=()=>container.querySelector(".story-rolls");
  expect(card()?.textContent).toContain("艾林 · 动物交谈 · 驯兽检定");
  expect(card()?.textContent).not.toContain("取消请求");
  await act(async()=>card()!.querySelector<HTMLButtonElement>('[aria-label="收起待处理检定"]')!.click());
  expect(card()).toBeNull();
  await act(async()=>container.querySelector<HTMLButtonElement>(".roll-reopen")!.click());
  const original=vi.mocked(fetch).getMockImplementation()!;
  const calls:any[]=[];
  vi.mocked(fetch).mockImplementation(async(url,options)=>{
    if(String(url).endsWith("/dnd/command")){
      calls.push(JSON.parse(String(options?.body)).command);
      snapshot.pending_checks=[];
      snapshot.events.push({...event(4,"rules","通过"),label:"驯兽检定",actor:"艾林",
        operation:"check",result:{natural:10,rolls:[[10]],total:15,dc:12,success:true}});
      snapshot.events.push({...event(5,"rules","动物交谈 · 用途通过"),
        operation:"story_power_ruling",result:{slot:{rank:1,remaining:1}}});
    }
    return original(url,options);
  });
  await act(async()=>card()!.querySelector<HTMLButtonElement>(".primary")!.click());
  expect(calls).toEqual([{op:"resolve_check",check_id:"check-1"}]);
  expect(card()?.textContent).toContain("d20 [10]+ 5 =15/ DC 12成功");
  expect(card()?.textContent).toContain("1 环法术位 −1 · 剩余 1");
  await act(async()=>card()!.querySelector<HTMLButtonElement>('[aria-label="收起结算结果"]')!.click());
  expect(card()).toBeNull();
});

test("a story cast retains the speaker portrait before the DM reply even in a single update",async()=>{
  snapshot.events.push(event(2,"narration",intro));
  snapshot.characters[0].dnd={class_id:"cleric"};
  await render();
  snapshot.events.push({...event(3,"story_power","Claude 尝试使用神导术：我轻声祈祷。"),
    character_id:"pc",actor:"Claude",controller:"ai",companion_id:"claude"},
    {...event(4,"narration","肩头微微发暖。"),operation:"story_power"},event(5,"narration","马车继续前进。"));
  await update();
  const stage=()=>container.querySelector(".narrative-stage")!;
  expect(stage().textContent).toContain("Claude · 神导术");
  expect(stage().textContent).toContain("我轻声祈祷。");
  expect(stage().querySelector<HTMLImageElement>(".narrative-figure img")?.src).toContain("claude-cleric");
  const next=()=>act(async()=>stage().querySelector<HTMLButtonElement>('[aria-label="下一段"]')!.click());
  await next();
  expect(stage().textContent).toContain("DM 旁白");
  expect(stage().textContent).toContain("肩头微微发暖");
  expect(stage().querySelector(".narrative-figure")).toBeNull();
  await next();
  snapshot.events.push({...event(6,"story_power","艾林 尝试使用光亮术：点亮石头。"),actor:"艾林",character_id:"pc"});
  await update();
  expect(stage().textContent).toContain("艾林 · 光亮术");
  expect(stage().querySelector<HTMLImageElement>(".narrative-figure img")?.src).toContain("cleric-male");
});
