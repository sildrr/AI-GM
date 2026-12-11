import React, { act } from "react";
import { createRoot, Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { BattleLab, BattleMap, RollLog, SpellSlots, BattleEndConditions } from "../src/battle/main";
let root: Root, container: HTMLDivElement;
const unit = (id: string, npc = false) => ({
  id,
  name: npc ? "守卫" : "艾林",
  hp: 12,
  max_hp: 12,
  ac: 13,
  owner: npc ? null : "host",
  mode: npc ? "ai" : "human",
  can_control: !npc,
  control_version: 0,
  profile_id: "demo",
  conditions: [],
  dnd: {
    npc,
    weapons: ["longsword"],
    prepared: ["fireball"],
    slots: { "3": { remaining: 2, max: 2 } },
  },
});
const battle = () => ({
  active: true,
  encounter_id: "enc",
  serial: 1,
  turn_id: "enc:1",
  index: 0,
  round: 1,
  order: ["pc", "enemy"],
  enemies: [unit("enemy", true)],
  map: {
    width: 4,
    height: 4,
    regions: [
      { id: "a", name: "大厅", runs: Array.from({length:4},(_,y)=>[y,0,2]), elevation_ft: 0 },
      { id: "b", name: "高台", runs: Array.from({length:4},(_,y)=>[y,2,2]), elevation_ft: 5 },
    ],
    transitions: [],
    obstacles: [{id:"window",name:"窗",kind:"window",from:{x:11.25,y:0},to:{x:11.25,y:18},height_ft:10}],
  },
  positions: { pc: { x: 0, y: 1 }, enemy: { x: 3, y: 1 } },
  budgets: {
    pc: { movement: 30, action: 1, bonus: 1, reaction: 1 },
    enemy: { movement: 30, action: 1, bonus: 1, reaction: 1 },
  },
});
const room = () => ({
  id: "lab",
  name: "地图测试",
  characters: [unit("pc")],
  combat: battle(),
  events: [],
  member_id: "host",
  is_host: true,
  busy: false,
  paused: false,
  error: "",
  dm_profile: "demo",
  battle_controller: { actor_id: "pc", can_act: true },
  reachable: [{ x: 1, y: 1, cost: 5 }],
  target_geometry: {
    pc: { distance: 0, visible: true },
    enemy: { distance: 16, visible: true },
  },
});
beforeEach(() => {
  (globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
  container = document.createElement("div");
  document.body.append(container);
  root = createRoot(container);
});
afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});
const render = async (node: React.ReactNode) => {
  await act(async () => root.render(node));
};
const button = (text: string) =>
  [...container.querySelectorAll<HTMLButtonElement>("button")].find((b) =>
    b.textContent?.includes(text),
  )!;
async function settlePreview() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 140));
  });
}
function mock(snapshot = room()) {
  const commands: any[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, options?: RequestInit) => {
      let data: any = {};
      if (url === "/api/bootstrap")
        data = {
          authenticated: true,
          account: { display_name: "主持" },
          profiles: [{ id: "demo", name: "离线演示" }],
          rooms: [{ id: "lab", name: "地图测试", is_host: true }],
        };
      else if (url === "/api/dnd/catalog")
        data = {
          weapons: { longsword: { name: "长剑" } },
          spells: [{ id: "fireball", name: "火球术", casting_time: "Action" }],
        };
      else if (url.endsWith("/battle/view")) data = snapshot;
      else if (url.endsWith("/battle/preview")) {
        const input = JSON.parse(options!.body as string);
        data = {
          actor_id: "pc",
          turn_id: "enc:1",
          revision: 7,
          mode: input.mode,
          origin: { x: 0, y: 1 },
          range_cells: [],
          area_cells: [],
          targets: [],
          threat_cells: [],
          risks: [],
          path: [],
          has_slot: true,
        };
        if (input.mode === "move" && input.to)
          data = {
            ...data,
            to: input.to,
            path: [{ x: 0, y: 1 }, input.to],
            cost_ft: 5,
            movement_remaining: 25,
          };
        if (input.mode === "cast")
          data = {
            ...data,
            name: "火球术",
            shape: "sphere",
            range_ft: 150,
            radius_ft: 20,
            slots: { level: 3, remaining: 2, max: 2 },
            ...(input.to
              ? {
                  area_cells: [input.to],
                  targets: ["enemy"],
                  friendly_targets: [],
                }
              : {}),
          };
      } else if (url.endsWith("/dnd/command"))
        commands.push(JSON.parse(options!.body as string));
      return { ok: true, json: async () => data };
    }),
  );
  return commands;
}

test("map renders terrain elevation, coordinates, occupied units and reachable cells", async () => {
  const onCell = vi.fn(),
    onUnit = vi.fn();
  await render(
    <BattleMap
      battle={battle()}
      units={[unit("pc"), unit("enemy", true)]}
      current={unit("pc")}
      reachable={[{ x: 1, y: 1, cost: 5 }]}
      geometry={{}}
      mode="move"
      canAct
      onCell={onCell}
      onUnit={onUnit}
    />,
  );
  expect(container.querySelectorAll(".cell")).toHaveLength(16);
  expect(container.querySelector(".region-label")?.textContent).toContain(
    "大厅",
  );
  expect(container.querySelectorAll(".map-unit")).toHaveLength(2);
  await act(async () =>
    container
      .querySelector<SVGElement>('[aria-label^="格 1,1"]')!
      .dispatchEvent(new MouseEvent("click", { bubbles: true })),
  );
  expect(onCell).toHaveBeenCalledWith({ x: 1, y: 1 });
});

test("map movement sends coordinates and stale-turn guard, never client distance", async () => {
  const commands = mock();
  await render(<BattleLab />);
  await act(async () => button("地图测试").click());
  await act(async () =>
    container
      .querySelector('[aria-label^="格 1,1"]')!
      .dispatchEvent(new MouseEvent("click", { bubbles: true })),
  );
  expect(commands).toHaveLength(0);
  await settlePreview();
  expect(container.querySelector(".route-preview polyline")).toBeTruthy();
  await act(async () => button("确认移动").click());
  expect(commands[0].command).toEqual({
    op: "move",
    actor_id: "pc",
    turn_id: "enc:1",
    to: { x: 1, y: 1 },
    preview_revision: 7,
  });
  expect(commands[0].request_id).toBeTruthy();
});

test("select attack then a map target submits the actual unit ID", async () => {
  const commands = mock();
  await render(<BattleLab />);
  await act(async () => button("地图测试").click());
  await act(async () => button("攻击").click());
  await act(async () =>
    container
      .querySelector(".map-unit.enemy")!
      .dispatchEvent(new MouseEvent("click", { bubbles: true })),
  );
  expect(commands[0].command).toMatchObject({
    op: "attack",
    actor_id: "pc",
    target_id: "enemy",
    weapon: "longsword",
    turn_id: "enc:1",
  });
  expect(commands[0].command.distance).toBeUndefined();
});

test("area casting submits a point for server-derived targets", async () => {
  const commands = mock();
  await render(<BattleLab />);
  await act(async () => button("地图测试").click());
  await act(async () => button("法术").click());
  await act(async () =>
    container
      .querySelector('[aria-label^="格 3,2"]')!
      .dispatchEvent(new MouseEvent("click", { bubbles: true })),
  );
  expect(commands).toHaveLength(0);
  await settlePreview();
  await act(async () => button("确认施法").click());
  expect(commands[0].command).toMatchObject({
    op: "cast",
    spell: "fireball",
    target_point: { x: 3, y: 2 },
  });
  expect(commands[0].command.targets).toBeUndefined();
});

test('face-origin cube choices preserve decimal and zero values in preview and casting', async () => {
  const snapshot:any = room();
  snapshot.characters[0].dnd.prepared = ['thunderwave'];
  snapshot.spell_specs = {thunderwave:{name:'雷鸣波',level:1,requires_point:true,
    geometry:{shape:'cube',origin:'actor',cube_origin:'face'},parameters:[
      {id:'face_horizontal',kind:'number',label:'面上水平位置',minimum:0,maximum:15,default:7.5},
      {id:'face_vertical',kind:'number',label:'面上垂直位置',minimum:0,maximum:15,default:0},
      {id:'face_rotation',kind:'number',label:'面旋转',minimum:0,maximum:360,default:0},
    ]}};
  const commands = mock(snapshot);
  await render(<BattleLab/>);
  await act(async()=>button('地图测试').click());
  await act(async()=>button('法术').click());
  await settlePreview();
  expect(container.querySelector<HTMLInputElement>('[aria-label="面上水平位置"]')!.value).toBe('7.5');
  expect(container.querySelector<HTMLInputElement>('[aria-label="面上垂直位置"]')!.value).toBe('0');
  await act(async()=>{
    const input=container.querySelector<HTMLInputElement>('[aria-label="面上水平位置"]')!;
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value')!.set!.call(input,'0.25');
    input.dispatchEvent(new Event('input',{bubbles:true}));
  });
  await act(async()=>container.querySelector('[aria-label^="格 3,2"]')!
    .dispatchEvent(new MouseEvent('click',{bubbles:true})));
  await settlePreview();
  const previews=vi.mocked(fetch).mock.calls.filter(([url])=>String(url).endsWith('/battle/preview'));
  const parameters={face_horizontal:0.25,face_vertical:0,face_rotation:0};
  expect(JSON.parse(String(previews.at(-1)![1]?.body)).parameters).toEqual(parameters);
  await act(async()=>button('确认施法').click());
  expect(commands[0].command).toMatchObject({op:'cast',spell:'thunderwave',parameters});
});

test("human reaction can decline without exposing manual turn advancement", async () => {
  const snapshot = room();
  (snapshot.combat as any).reaction = {
    id: "reaction-1",
    reactor: "pc",
    mover: "enemy",
  };
  const commands = mock(snapshot);
  await render(<BattleLab />);
  await act(async () => button("地图测试").click());
  await act(async () => button("放弃反应").click());
  expect(commands[0].command).toMatchObject({
    op: "reaction",
    reaction_id: "reaction-1",
    accept: false,
    actor_id: "pc",
  });
  expect(container.textContent).not.toContain("下一回合");
});

test("dice log shows attack, raw damage dice and applied damage", async () => {
  await render(
    <RollLog
      events={[
        {
          seq: 1,
          actor: "艾林",
          at: "2026-11-11T01:00:00Z",
          kind: "rules",
          text: "长剑命中",
          result: {
            attack: { rolls: [[14]], bonus: 5, total: 19, dc: 14 },
            hit: true,
            damage: { incoming: 9, applied: 4, hp_before: 12, hp_after: 8 },
            rolls: [
              { notation: "d20", rolls: [[14]], modifier: 0, total: 14 },
              { notation: "d8+3", rolls: [[6]], modifier: 3, total: 9 },
            ],
          },
        },
      ]}
    />,
  );
  expect(container.textContent).toContain("19");
  expect(container.textContent).toContain("实际 4");
  expect(container.textContent).toContain("d8+3");
  expect(container.textContent).toContain("HP 12 → 8");
});

test("campaign file import requires explicit confirmation and opens an independent copy", async () => {
  mock();
  const calls: any[] = [];
  const mocked = vi.mocked(fetch);
  const fallback = mocked.getMockImplementation()!;
  mocked.mockImplementation(async (url: any, options?: any) => {
    if (url === "/api/restore") {
      calls.push(JSON.parse(options.body));
      return { ok: true, json: async () => ({ id: "lab" }) } as Response;
    }
    return fallback(url, options);
  });
  await render(<BattleLab />);
  const bundle = {
    format: "ai-gm-web-0.1",
    name: "test2",
    characters: [unit("pc")],
    combat: { active: false, enemies: [unit("old", true)] },
  };
  const file = new File([JSON.stringify(bundle)], "campaign.json", {
    type: "application/json",
  });
  Object.defineProperty(file, "text", {
    value: async () => JSON.stringify(bundle),
  });
  const input = container.querySelector<HTMLInputElement>("input[type=file]")!;
  Object.defineProperty(input, "files", { value: [file] });
  await act(async () =>
    input.dispatchEvent(new Event("change", { bubbles: true })),
  );
  expect(container.textContent).toContain("没有地图与站位");
  expect(calls).toHaveLength(0);
  await act(async () =>
    button("导入为实验室副本")
      .closest("form")!
      .dispatchEvent(new Event("submit", { bubbles: true, cancelable: true })),
  );
  expect(calls[0]).toMatchObject({
    name: "test2 · 实验室副本",
    dm_profile: "demo",
    bundle,
  });
  expect(container.querySelector(".battle-heading h1")?.textContent).toBe(
    "地图测试",
  );
});

test("legacy encounter rehearsal is explicitly confirmed through its own endpoint", async () => {
  const snapshot = room();
  delete (snapshot.combat as any).map;
  delete (snapshot.combat as any).positions;
  snapshot.combat.active = false;
  mock(snapshot);
  const requests: any[] = [];
  const mocked = vi.mocked(fetch),
    fallback = mocked.getMockImplementation()!;
  mocked.mockImplementation(async (url: any, options?: any) => {
    if (url.endsWith("/battle/legacy-template"))
      return {
        ok: true,
        json: async () => ({
          op: "start_combat",
          map: { width: 12 },
          enemies: [],
          placements: [],
        }),
      } as Response;
    if (url.endsWith("/battle/rehearse")) {
      requests.push(JSON.parse(options.body));
      return { ok: true, json: async () => ({}) } as Response;
    }
    return fallback(url, options);
  });
  await render(<BattleLab />);
  await act(async () => button("地图测试").click());
  await act(async () => button("用原敌人重新演练").click());
  expect(requests).toHaveLength(0);
  expect(container.textContent).toContain("恢复敌人最大HP");
  await act(async () => button("确认配置并开始新演练").click());
  expect(requests[0].command.op).toBe("start_combat");
  expect(requests[0].request_id).toBeTruthy();
});

test("preview route and opportunity exits are visible before committing movement", async () => {
  await render(
    <BattleMap
      battle={battle()}
      units={[unit("pc"), unit("enemy", true)]}
      current={unit("pc")}
      reachable={[]}
      geometry={{}}
      mode="move"
      canAct
      onCell={() => {}}
      onUnit={() => {}}
      preview={{
        path: [
          { x: 0, y: 1 },
          { x: 1, y: 1 },
        ],
        threat_cells: [{ x: 0, y: 1 }],
        risks: [
          {
            at: { x: 0, y: 1 },
            leaving_to: { x: 1, y: 1 },
            reactor_id: "enemy",
          },
        ],
      }}
    />,
  );
  expect(
    container.querySelector(".route-preview polyline")?.getAttribute("points"),
  ).toBe(`50,${50/Math.sqrt(3)+25*Math.sqrt(3)} 100,${50/Math.sqrt(3)+25*Math.sqrt(3)}`);
  expect(container.querySelector(".opportunity-warning line")).toBeTruthy();
  expect(container.querySelector(".threat-cell")).toBeTruthy();
});

test("range bands, spell area and affected friendly units use different map overlays", async () => {
  await render(
    <BattleMap
      battle={battle()}
      units={[unit("pc"), unit("enemy", true)]}
      current={unit("pc")}
      reachable={[]}
      geometry={{}}
      mode="cast"
      canAct
      onCell={() => {}}
      onUnit={() => {}}
      preview={{
        range_cells: [
          { x: 0, y: 1, band: "normal" },
          { x: 3, y: 1, band: "long" },
        ],
        area_cells: [{ x: 0, y: 1 }],
        targets: ["pc"],
        friendly_targets: ["pc"],
      }}
    />,
  );
  expect(container.querySelector(".range-normal")).toBeTruthy();
  expect(container.querySelector(".range-long")).toBeTruthy();
  expect(container.querySelector(".area-cell")).toBeTruthy();
  expect(container.querySelector(".map-unit.ally.friendly-fire")).toBeTruthy();
});

test("spell slots remain visible outside casting mode and show exhausted slots", async () => {
  const caster = unit("pc");
  caster.dnd.slots = { "3": { remaining: 0, max: 2 } };
  await render(<SpellSlots unit={caster} />);
  expect(
    container.querySelector('[aria-label="法术位剩余情况"]')?.textContent,
  ).toContain("0/2");
  expect(container.querySelectorAll(".slot-pips .filled")).toHaveLength(0);
});

test("rescue submits a stabilization action against the selected fallen ally", async () => {
  const snapshot = room(),
    ally = unit("fallen");
  ally.name = "倒地队友";
  ally.hp = 0;
  (ally as any).dnd.death = {
    successes: 1,
    failures: 2,
    stable: false,
    dead: false,
  };
  snapshot.characters.push(ally);
  (snapshot.combat.positions as any).fallen = { x: 1, y: 1 };
  const commands = mock(snapshot);
  await render(<BattleLab />);
  await act(async () => button("地图测试").click());
  await act(async () => button("急救").click());
  const target = [...container.querySelectorAll<SVGGElement>(".map-unit")].find(
    (e) => e.getAttribute("aria-label")?.includes("倒地队友"),
  )!;
  await act(async () =>
    target.dispatchEvent(new MouseEvent("click", { bubbles: true })),
  );
  expect(commands[0].command).toMatchObject({
    op: "stabilize",
    target_id: "fallen",
  });
  expect(container.textContent).toContain("成功 1/3");
  expect(container.textContent).toContain("失败 2/3");
});

test("English spell and action names are localized in choices and old log entries", async () => {
  mock();
  await render(<BattleLab />);
  await act(async () => button("地图测试").click());
  await act(async () => button("法术").click());
  expect(
    [...container.querySelectorAll("option")].some(
      (o) => o.textContent === "火球术 · 动作",
    ),
  ).toBe(true);
  await render(
    <RollLog
      events={[
        {
          seq: 1,
          kind: "rules",
          actor: "艾林",
          at: "2026-11-11T01:00:00Z",
          operation: "action",
          text: "艾林 执行 dash",
          result: { action: "dash" },
        },
        {
          seq: 2,
          kind: "rules",
          actor: "艾林",
          at: "2026-11-11T01:00:00Z",
          operation: "cast",
          text: "艾林 施放 Fireball",
          result: {},
        },
      ]}
    />,
  );
  expect(container.textContent).toContain("执行疾走");
  expect(container.textContent).toContain("施放 火球术");
  expect(container.textContent).not.toContain("dash");
});

test("death saves and stabilization results are explicit in the journal", async () => {
  await render(
    <RollLog
      events={[
        {
          seq: 1,
          kind: "rules",
          actor: "队友",
          at: "2026-11-11T01:00:00Z",
          operation: "death_save",
          text: "濒死豁免",
          result: {
            natural: 1,
            hp: 0,
            death: { successes: 1, failures: 2, stable: false, dead: false },
          },
        },
        {
          seq: 2,
          kind: "rules",
          actor: "艾林",
          at: "2026-11-11T01:00:00Z",
          operation: "stabilize",
          text: "急救",
          result: { check: { total: 15 }, stable: true },
        },
      ]}
    />,
  );
  expect(container.textContent).toContain("失败 2/3");
  expect(container.textContent).toContain("稳定，仍为0 HP");
  expect(container.textContent).toContain("医药检定 15 / DC 10");
});

test("a delayed preview cannot replace the route selected more recently", async () => {
  const commands = mock();
  const mocked = vi.mocked(fetch),
    fallback = mocked.getMockImplementation()!;
  let finishOld: ((r: any) => void) | undefined;
  mocked.mockImplementation(async (url: any, options?: any) => {
    if (url.endsWith("/battle/preview")) {
      const input = JSON.parse(options.body);
      if (input.to?.x === 1)
        return new Promise((resolve) => {
          finishOld = resolve;
        });
    }
    return fallback(url, options);
  });
  await render(<BattleLab />);
  await act(async () => button("地图测试").click());
  await act(async () =>
    container
      .querySelector('[aria-label^="格 1,1"]')!
      .dispatchEvent(new MouseEvent("click", { bubbles: true })),
  );
  await settlePreview();
  expect(finishOld).toBeTruthy();
  await act(async () =>
    container
      .querySelector('[aria-label^="格 1,2"]')!
      .dispatchEvent(new MouseEvent("click", { bubbles: true })),
  );
  // The latest route still uses the slow x=1 branch, so choose a distinct x.
  await act(async () =>
    container
      .querySelector('[aria-label^="格 2,2"]')!
      .dispatchEvent(new MouseEvent("click", { bubbles: true })),
  );
  await settlePreview();
  await act(async () =>
    finishOld!({
      ok: true,
      json: async () => ({
        actor_id: "pc",
        turn_id: "enc:1",
        revision: 1,
        mode: "move",
        path: [
          { x: 0, y: 1 },
          { x: 1, y: 1 },
        ],
        cost_ft: 5,
        to: { x: 1, y: 1 },
        risks: [],
      }),
    }),
  );
  await act(async () => button("确认移动").click());
  expect(commands[0].command.to).toEqual({ x: 2, y: 2 });
  expect(commands[0].command.preview_revision).toBe(7);
});

test("an ended battle with a fallen teammate offers post-battle rescue", async () => {
  const snapshot = room();
  snapshot.combat.active = false;
  const ally = unit("fallen");
  ally.hp = 0;
  (ally as any).dnd.death = { dead: false, stable: true };
  snapshot.characters.push(ally);
  mock(snapshot);
  const paths: string[] = [];
  const mocked = vi.mocked(fetch),
    fallback = mocked.getMockImplementation()!;
  mocked.mockImplementation(async (url: any, options?: any) => {
    if (url.endsWith("/battle/care")) paths.push(url);
    return fallback(url, options);
  });
  await render(<BattleLab />);
  await act(async () => button("地图测试").click());
  await act(async () => button("继续战后救援").click());
  expect(paths).toEqual(["/api/rooms/lab/battle/care"]);
});

test("clicking a unit can lock an area-spell center without casting immediately", async () => {
  const commands = mock();
  await render(<BattleLab />);
  await act(async () => button("地图测试").click());
  await act(async () => button("法术").click());
  await act(async () =>
    container
      .querySelector(".map-unit.enemy")!
      .dispatchEvent(new MouseEvent("click", { bubbles: true })),
  );
  expect(commands).toHaveLength(0);
  await settlePreview();
  await act(async () => button("确认施法").click());
  expect(commands[0].command.target_point).toEqual({ x: 3, y: 1 });
});

test("hex tiles have six vertices and odd rows shift half a cell", async () => {
  await render(<BattleMap battle={battle()} units={[]} reachable={[]} geometry={{}} mode="move" onCell={()=>{}} onUnit={()=>{}} />);
  const a=container.querySelector('[aria-label^="格 0,0"]')!;
  const b=container.querySelector('[aria-label^="格 0,1"]')!;
  expect(a.tagName.toLowerCase()).toBe('polygon');
  const vertices=(node:Element)=>node.getAttribute('points')!.split(' ').map(v=>v.split(',').map(Number));
  expect(vertices(a)).toHaveLength(6);
  const meanX=(node:Element)=>vertices(node).reduce((sum,v)=>sum+v[0],0)/6;
  expect(meanX(b)-meanX(a)).toBeCloseTo(25);
});

test("door is drawn as a straight world segment and keyboard interaction submits its identity", async () => {
  const map=battle();
  map.map.obstacles=[{id:'gate',name:'木门',kind:'door',from:{x:5,y:4},to:{x:15,y:8},height_ft:10,is_open:false} as any];
  const onDoor=vi.fn();
  await render(<BattleMap battle={map} units={[]} reachable={[]} geometry={{}} mode="move" canAct onCell={()=>{}} onUnit={()=>{}} onDoor={onDoor} />);
  const door=container.querySelector('[aria-label^="木门"]')!;
  const line=door.querySelector('line')!;
  expect([line.getAttribute('x1'),line.getAttribute('y1'),line.getAttribute('x2'),line.getAttribute('y2')]).toEqual(['50','40','150','80']);
  await act(async()=>door.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true})));
  expect(onDoor).toHaveBeenCalledWith(map.map.obstacles[0]);
});

test("generate encounter uses dedicated endpoint instead of advancing a story turn", async () => {
  mock({...room(),combat:null,dm_profile:'real'} as any);
  await render(<BattleLab />);
  await act(async()=>button('地图测试').click());
  await act(async()=>button('让 AI DM 生成战场').click());
  const calls=(globalThis.fetch as any).mock.calls.map((args:any[])=>args[0]);
  expect(calls).toContain('/api/rooms/lab/battle/generate');
  expect(calls).not.toContain('/api/rooms/lab/turn');
});

test("second wind appears as a bonus action and submits the server feature command", async () => {
  const snapshot:any=room();
  snapshot.feature_options=[{id:'second_wind',name:'回气',cost_name:'附赠动作',remaining:2,maximum:2,description:'恢复1d10+1点HP',available:true,unavailable_reason:''}];
  const commands=mock(snapshot);
  await render(<BattleLab />);
  await act(async()=>button('地图测试').click());
  expect(button('回气').textContent).toContain('附赠动作');
  expect(button('回气').textContent).toContain('剩余 2/2');
  await act(async()=>button('回气').click());
  expect(commands[0].command).toEqual({op:'feature',feature:'second_wind',actor_id:'pc',turn_id:'enc:1'});
});

test("spent second wind stays visible with its server reason and cannot submit", async () => {
  const snapshot:any=room();
  snapshot.feature_options=[{id:'second_wind',name:'回气',cost_name:'附赠动作',remaining:1,maximum:2,description:'恢复HP',available:false,unavailable_reason:'本回合附赠动作已用完'}];
  const commands=mock(snapshot);
  await render(<BattleLab />);
  await act(async()=>button('地图测试').click());
  expect(button('回气').disabled).toBe(true);
  expect(container.textContent).toContain('本回合附赠动作已用完');
  await act(async()=>button('回气').click());
  expect(commands).toHaveLength(0);
});

test("embedded encounter uses the existing campaign and returns to its story without laboratory controls", async () => {
  mock();const back=vi.fn();
  await render(<BattleLab embeddedRoomId="lab" onReturnToStory={back} />);
  expect(container.querySelector('[aria-label="战斗地图"]')).toBeTruthy();
  expect(container.querySelector('.top')).toBeNull();
  expect(container.textContent).not.toContain('结束本次测试');
  await act(async()=>button('返回剧情').click());
  expect(back).toHaveBeenCalledOnce();
});

test("combat consumables show quantity and bonus cost and submit the selected owned item", async () => {
  const snapshot:any=room();
  snapshot.usable_items=[{item_id:'potion-stack',definition_id:'potion-of-healing',name:'治疗药水',quantity:2,cost:'bonus',cost_name:'附赠动作',effect:'heal',range_ft:5,available:true,unavailable_reason:''}];
  const commands=mock(snapshot);
  await render(<BattleLab />);
  await act(async()=>button('地图测试').click());
  await act(async()=>button('物品').click());
  expect(container.querySelector('[aria-label="战斗消耗品"]')?.textContent).toContain('治疗药水 ×2 · 附赠动作');
  expect(container.querySelector('.combat-item-grid svg')).toBeTruthy();
  await settlePreview();
  await act(async()=>container.querySelector<SVGGElement>('.map-unit.ally')!.dispatchEvent(new MouseEvent('click',{bubbles:true})));
  expect(commands[0].command).toMatchObject({op:'use_item',item_id:'potion-stack',actor_id:'pc',target_id:'pc',turn_id:'enc:1'});
  expect(commands[0].command).not.toHaveProperty('healed');
});


test("ending objectives display actor names, death versus HP, and full-round progress", async () => {
  const b: any = battle();
  b.round = 2;
  b.end_conditions = [
    {id: "boss",description: "首领投降",trigger: "hp_at_most",actors: ["enemy"],match: "all",hp: 5,outcome: "victory"},
    {id: "protect",description: "保护艾林",trigger: "dead",actors: ["pc"],match: "any",outcome: "defeat"},
    {id: "wait",description: "援军抵达",trigger: "rounds_completed",rounds: 3,outcome: "ended"}
  ];
  await render(<BattleEndConditions battle={b} units={[unit("pc"),unit("enemy",true)]} />);
  expect(container.textContent).toContain("守卫 · 全部 HP ≤ 5");
  expect(container.textContent).toContain("艾林 · 任意一个实际死亡");
  expect(container.textContent).toContain("完整经过 3 轮（已完成 1 轮）");
  expect(container.textContent).toContain("结束交战");
  expect(container.textContent).not.toContain("已触发");
  b.active = false;b.end_reason = {condition: b.end_conditions[0]};
  await render(<BattleEndConditions battle={b} units={[unit("pc"),unit("enemy",true)]} />);
  expect(container.querySelector(".triggered")?.textContent).toContain("首领投降");
  expect(container.textContent).toContain("已触发");
});

test("compiled spell metadata enables map aiming beyond the built-in spell list",async()=>{
  const snapshot:any=room();snapshot.characters[0].dnd.prepared=['test-area'];snapshot.spell_specs={'test-area':{name:'模板范围法术',requires_point:true,shape:'cylinder'}};
  const commands=mock(snapshot);
  await render(<BattleLab/>);
  await act(async()=>button('地图测试').click());
  await act(async()=>button('法术').click());
  expect([...container.querySelectorAll('option')].some(o=>o.value==='test-area')).toBe(true);
  await act(async()=>container.querySelector('[aria-label^="格 3,2"]')!.dispatchEvent(new MouseEvent('click',{bubbles:true})));
  await settlePreview();
  expect(commands).toHaveLength(0);
  await act(async()=>button('确认施法').click());
  expect(commands[0].command).toMatchObject({op:'cast',spell:'test-area',target_point:{x:3,y:2}});
});

test.each([false, true])("caster emanations confirm without choosing a point or a creature (ground footprint: %s)", async(grounded)=>{
  const snapshot:any=room();snapshot.characters[0].dnd.prepared=['thunderclap'];
  snapshot.spell_specs={thunderclap:{name:'鸣雷破',level:0,requires_point:false,shape:'emanation',geometry:{origin:'actor',radius_ft:5}}};
  const commands=mock(snapshot),original=vi.mocked(fetch).getMockImplementation()!;
  vi.mocked(fetch).mockImplementation(async(url:any,options?:RequestInit)=>{
    if(String(url).endsWith('/battle/preview') && JSON.parse(String(options?.body)).mode==='cast')
      return {ok:true,json:async()=>({actor_id:'pc',revision:7,mode:'cast',name:'鸣雷破',shape:'emanation',
        has_slot:true,range_cells:[],area_cells:grounded?[{x:0,y:1}]:[],targets:[],friendly_targets:[]})} as Response;
    return original(url,options);
  });
  await render(<BattleLab/>);
  await act(async()=>button('地图测试').click());
  await act(async()=>button('法术').click());
  await settlePreview();
  expect(button('确认施法').disabled).toBe(false);
  await act(async()=>container.querySelector<SVGGElement>('.map-unit.enemy')!.dispatchEvent(new MouseEvent('click',{bubbles:true})));
  expect(commands).toHaveLength(0);
  await act(async()=>button('确认施法').click());
  expect(commands[0].command).toMatchObject({op:'cast',spell:'thunderclap',slot_level:0,targets:[]});
  expect(commands[0].command).not.toHaveProperty('target_point');
});

test('split spell rays require a complete allocation and single targets omit it',async()=>{
 const snapshot:any=room();snapshot.characters[0].dnd.prepared=['scorching-ray'];
 snapshot.spell_specs={'scorching-ray':{name:'灼热射线',level:2,multiple_targets:true,requires_point:false,parameters:[{id:'rays',kind:'allocation',label:'射线数量',required:false}]}};
 snapshot.combat.enemies.push({...unit('enemy2',true),name:'弓手'});
 const commands=mock(snapshot),original=vi.mocked(fetch).getMockImplementation()!;
 vi.mocked(fetch).mockImplementation(async(url:any,options?:RequestInit)=>{
  if(String(url).endsWith('/battle/preview'))return {ok:true,json:async()=>({mode:'cast',shape:'target',targets:['enemy','enemy2'],maximum_targets:3,allocation_counts:{rays:3},has_slot:true,range_cells:[],area_cells:[],risks:[],threat_cells:[]})} as Response;
  return original(url,options);
 });
 await render(<BattleLab/>);await act(async()=>button('地图测试').click());await act(async()=>button('法术').click());await settlePreview();
 const toggle=async(name:string)=>act(async()=>container.querySelector<HTMLInputElement>(`[aria-label="选择法术目标${name}"]`)!.click());
 await toggle('守卫');await toggle('弓手');
 expect(button('确认对所选目标施法').disabled).toBe(true);
 const amount=async(name:string,value:number)=>act(async()=>{const el=container.querySelector<HTMLInputElement>(`[aria-label="射线数量${name}"]`)!;Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value')!.set!.call(el,String(value));el.dispatchEvent(new Event('input',{bubbles:true}));});
 await amount('守卫',2);await amount('弓手',1);
 await act(async()=>button('确认对所选目标施法').click());
 expect(commands[0].command.parameters).toEqual({rays:[{actor_id:'enemy',amount:2},{actor_id:'enemy2',amount:1}]});
 await toggle('弓手');await act(async()=>button('确认对所选目标施法').click());
 expect(commands[1].command.parameters).toEqual({});
});

test.each(['all','subset','none'])("selectable areas submit only chosen creatures (%s)",async(selection)=>{
  const snapshot:any=room();snapshot.characters[0].dnd.prepared=['sleep'];
  snapshot.spell_specs={sleep:{name:'睡眠术',level:1,requires_point:true,area_selectable:true,shape:'sphere'}};
  snapshot.characters.push({...unit('ally'),name:'队友'});
  const commands=mock(snapshot),original=vi.mocked(fetch).getMockImplementation()!;
  vi.mocked(fetch).mockImplementation(async(url:any,options?:RequestInit)=>{
    if(String(url).endsWith('/battle/preview') && JSON.parse(String(options?.body)).mode==='cast') {
      const input=JSON.parse(String(options?.body));
      return {ok:true,json:async()=>({actor_id:'pc',revision:7,mode:'cast',name:'睡眠术',shape:'sphere',
        has_slot:true,range_cells:[],area_cells:input.to?[input.to]:[],targets:input.to?['enemy','ally']:[],friendly_targets:['ally']})};
    }
    return original(url,options);
  });
  await render(<BattleLab/>);
  await act(async()=>button('地图测试').click());
  await act(async()=>button('法术').click());
  await act(async()=>container.querySelector('[aria-label^="格 3,2"]')!.dispatchEvent(new MouseEvent('click',{bubbles:true})));
  await settlePreview();
  expect(container.querySelector<HTMLInputElement>('[aria-label="选择区域目标守卫"]')!.checked).toBe(true);
  if(selection!=='all')await act(async()=>container.querySelector<HTMLInputElement>('[aria-label="选择区域目标队友"]')!.click());
  if(selection==='none')await act(async()=>container.querySelector<HTMLInputElement>('[aria-label="选择区域目标守卫"]')!.click());
  expect(button('确认施法').disabled).toBe(false);
  await act(async()=>button('确认施法').click());
  expect(commands[0].command).toMatchObject({op:'cast',spell:'sleep',target_point:{x:3,y:2},targets:selection==='all'?['enemy','ally']:selection==='subset'?['enemy']:[]});
});
