import React,{act} from "react";
import {createRoot, type Root} from "react-dom/client";
import {beforeEach, afterEach, expect, test, vi} from "vitest";
import {CombatPanel} from "../src/battle/CombatPanel";

let root:Root, container:HTMLDivElement, snapshot:any;
let fetcher:ReturnType<typeof vi.fn>;
beforeEach(()=>{
  (globalThis as any).IS_REACT_ACT_ENVIRONMENT=true;
  container=document.createElement("div"); document.body.append(container); root=createRoot(container);
  snapshot={
    encounter_id:"native",revision:1,active:true,paused:false,busy:false,error:"",phase:"battle",
    round:1,current_id:"pc",focus_id:"pc",control_source:"pc",can_act:true,driver:"human",
    map:{width:4,height:4,regions:[{id:"road",name:"街道",elevation_ft:0,runs:[[0,0,4],[1,0,4],[2,0,4],[3,0,4]]}],obstacles:[]},
    units:[
      {id:"pc",name:"游侠",hp:15,max_hp:15,position:{x:0,y:0},side:"party",visible:true,controlled:true,initiative:19,altitude:0,distance:0},
      {id:"foe",name:"卫兵",hp:12,max_hp:12,position:{x:1,y:0},side:"enemies",visible:true,initiative:14,altitude:0,distance:5},
    ],
    order:["pc","foe"],objects:[],zones:[],events:[],end_conditions:[],
    actions:[{id:"core.move",name:"移动",form:"move",slots:[],options:[]},{id:"core.attack",name:"攻击",form:"attack",slots:[],options:[]}],
    weapons:[{id:"sword",name:"长剑",reach:5,mode:"melee",targets:["foe"]}],
    spell_slots:{},resources:{},budget:{actions:1,bonus_actions:1,reactions:1,movement:30,extra_attacks:0},
    reachable:[{destination:{x:0,y:2},path:[{x:0,y:1},{x:0,y:2}],cost:10,opportunity:["卫兵"]}],
    decisions:null,
  };
  fetcher=vi.fn(async (_url:string, init?:RequestInit)=>{
    if (_url.endsWith("/area-preview")) {
      const point = JSON.parse(String(init?.body)).intent.point;
      return {ok:true,json:async()=>({cells:[point,{x:point.x+1,y:point.y}]})};
    }
    if(init?.body) {
      snapshot.revision++;
      const body=JSON.parse(String(init.body));
      if(body.op==="act" && body.intent.action_id==="core.attack") {
        snapshot.events=[
          {kind:"turn_started",actor_id:"pc",round:1},
          {kind:"action_used",actor_id:"pc",round:1,action_name:"攻击",targets:["foe"]},
          {kind:"final_hit",actor_id:"pc",total:17},
          {kind:"roll",purpose:"damage",value:5,sides:8,actor_id:"pc"},
          {kind:"damage",target:"foe",amount:7,damage_type:"slashing"},
        ];
      }
      if(body.op==="answer") snapshot.decisions=null;
      return {ok:true,json:async()=>({ok:true})};
    }
    return {ok:true,json:async()=>structuredClone(snapshot)};
  });
  vi.stubGlobal("fetch",fetcher);
});
afterEach(async()=>{await act(async()=>root.unmount());container.remove();vi.unstubAllGlobals();});

async function render(revision=1) {
  await act(async()=>root.render(<CombatPanel roomId="room" roomRevision={revision} isHost={false} onChange={()=>{}} onReturn={()=>{}}/>));
}
async function select(name:string,value:string) {
  const select=container.querySelector<HTMLSelectElement>(`select[aria-label="${name}"]`)!;
  await act(async()=>{select.value=value;select.dispatchEvent(new Event("change",{bubbles:true}));});
}
async function click(text:string) {
  const button=[...container.querySelectorAll("button")].find(b=>b.textContent?.trim()===text)!;
  expect(button.disabled).toBe(false);
  await act(async()=>button.click());
}
async function tile(name:string) {
  const findAction=()=>container.querySelector<HTMLButtonElement>(`.action-tile[aria-label="${name}"]`);
  if (!findAction()) {
    const category=name==="攻击" ? "攻击" : "法术";
    const tab=container.querySelector<HTMLButtonElement>(`.action-tabs [aria-label="切换到${category}"]`)!;
    await act(async()=>tab.click());
  }
  await act(async()=>findAction()!.click());
}
async function hex(x:number,y:number) {
  const cell=container.querySelector(`polygon[aria-label^="坐标 ${x}, ${y} "]`)!;
  await act(async()=>{cell.dispatchEvent(new MouseEvent("click",{bubbles:true}));});
}
async function unit(name:string) {
  const token=[...container.querySelectorAll(".combat-unit")].find(g=>g.getAttribute("aria-label")?.startsWith(name+" "))!;
  await act(async()=>{token.dispatchEvent(new MouseEvent("click",{bubbles:true}));});
}
async function confirm() {
  const button=container.querySelector<HTMLButtonElement>(".combat-buttons .go")!;
  expect(button.disabled).toBe(false);
  await act(async()=>button.click());
}
function submitted() {
  const call=fetcher.mock.calls.find(([url,init])=>String(url).includes("/command") && init?.body)!;
  return JSON.parse(String(call[1].body));
}

test("previews a route on the map and submits the exact six-hex path from the server", async()=>{
  await render();
  await hex(0,2);
  expect(container.querySelector(".combat-route-line")).not.toBeNull();
  expect(container.querySelector(".combat-board-hint")?.textContent).toContain("可能触发借机攻击");
  expect(container.querySelector(".combat-board-hint")?.textContent).toContain("10 尺");
  await confirm();
  expect(submitted()).toEqual({encounter_id:"native",revision:1,op:"act",intent:{action_id:"core.move",path:[{x:0,y:1},{x:0,y:2}]}});
});

test("clicking the chosen destination again moves without the confirm button", async()=>{
  await render();
  await hex(0,2);
  await hex(0,2);
  expect(submitted().intent).toEqual({action_id:"core.move",path:[{x:0,y:1},{x:0,y:2}]});
});

test("cells the server did not offer cannot be chosen as a destination", async()=>{
  await render();
  await hex(3,3);
  expect(container.querySelector(".combat-route-line")).toBeNull();
  expect([...container.querySelectorAll("button")].find(b=>b.textContent?.trim()==="确认移动")!.disabled).toBe(true);
});

test("an attack picks its target on the map and keeps the rolls in the log", async()=>{
  await render();
  await tile("攻击");
  expect(container.querySelector(".combat-unit.targetable")?.getAttribute("aria-label")).toContain("卫兵");
  await unit("卫兵");
  expect(container.querySelector(".target-list")?.textContent).toContain("卫兵");
  await confirm();
  expect(submitted().intent).toEqual({action_id:"core.attack",weapon_id:"sword",target_id:"foe"});
  const log=container.querySelector(".combat-log")?.textContent;
  expect(log).toContain("第 1 轮 · 游侠 的回合");
  expect(log).toContain("第 1 轮 · 游侠 · 攻击 → 卫兵");
  expect(log).toContain("命中");
  expect(log).toContain("伤害掷骰 d8 → 5");
  expect(log).toContain("卫兵 受到 7 点挥砍伤害");
});

test("units the weapon cannot reach are not selectable as attack targets", async()=>{
  snapshot.weapons[0].targets=[];
  await render();
  await tile("攻击");
  await unit("卫兵");
  expect(container.querySelector(".target-list")).toBeNull();
  expect(container.querySelector(".combat-board-hint")?.textContent).toContain("没有可攻击的目标");
});

test("an area spell aims at a map point and sends the chosen slot", async()=>{
  snapshot.actions.push({id:"spell.burning-hands",name:"燃烧之手",form:"cast",rank:1,slots:[1,2],options:[],range:"Self",sculpt:true,haste:false,aim:"area",area_preview:true,cost:"action",elements:["fire"],heals:false});
  snapshot.spell_slots={"1":2,"2":1};
  await render();
  await tile("燃烧之手");
  await click("2 环余 1");
  await unit("卫兵"); // area aiming: clicking a creature aims at its cell
  expect(container.querySelector(".target-chip.point")?.textContent).toContain("1,0");
  expect(container.querySelectorAll(".combat-tile.area-preview")).toHaveLength(2);
  expect(container.querySelector('polygon[aria-label^="坐标 2, 0 "]')?.classList.contains("area-preview")).toBe(true);
  await hex(1,1);
  expect(container.querySelector('polygon[aria-label^="坐标 2, 0 "]')?.classList.contains("area-preview")).toBe(false);
  expect(container.querySelector('polygon[aria-label^="坐标 2, 1 "]')?.classList.contains("area-preview")).toBe(true);
  await act(async()=>container.querySelector<HTMLButtonElement>('[aria-label="清除落点"]')!.click());
  expect(container.querySelector(".combat-tile.area-preview")).toBeNull();
  await unit("卫兵");
  await confirm();
  expect(submitted().intent).toEqual({action_id:"spell.burning-hands",point:{x:1,y:0},slot:2});
});

test("action economy, slots and class resources are drawn as graphics", async()=>{
  snapshot.budget={actions:0,bonus_actions:1,reactions:1,movement:15,extra_attacks:0};
  snapshot.spell_slots={"1":1}; snapshot.spell_slot_max={"1":3}; snapshot.slot_recovery="short";
  snapshot.resources={"fighter.second_wind":{name:"回气",remaining:1,maximum:2,recovery:{short:1,long:true}}};
  await render();
  expect(container.querySelector(".economy-token.action")?.classList.contains("ready")).toBe(false);
  expect(container.querySelector(".economy-token.bonus")?.classList.contains("ready")).toBe(true);
  expect(container.querySelector('[aria-label="1环法术位 1/3"]')).not.toBeNull();
  expect(container.querySelector(".slot-track .rest-badge")?.textContent).toBe("短休回满");
  const card=container.querySelector('[aria-label="回气 1/2"]')!;
  expect(card.querySelectorAll(".pips i.on")).toHaveLength(1);
  expect(card.querySelector(".rest-badge")?.textContent).toBe("短休 +1");
});

test("a reaction locks actions until its real controller answers",async()=>{
  snapshot.decisions={id:"w1",owner_id:"pc",rule_id:"core.opportunity_attack",label:"借机攻击",target_ids:["foe"]};
  snapshot.actions=[]; snapshot.can_act=false;
  await render();
  expect(container.textContent).toContain("等待 游侠 回应");
  expect([...container.querySelectorAll("button")].some(b=>b.textContent?.trim()==="接受")).toBe(false);
  snapshot.revision++; snapshot.can_act=true;
  await render(2);
  await click("卫兵");
  await click("接受");
  expect(submitted()).toMatchObject({op:"answer",window_id:"w1",target_id:"foe",accept:true,revision:2});
});

test("localized combat decisions submit the original rule value", async()=>{
  snapshot.decisions={
    id:"w1",owner_id:"pc",rule_id:"wizard.diviner.portent",label:"先兆",
    description:"当前结算：力量豁免。",option:"internal_payload",
    target_ids:["0:3","1:17"],target_labels:{"0:3":"先兆骰 1（3 点）","1:17":"先兆骰 2（17 点）"},
  };
  snapshot.actions=[];
  await render();
  expect(container.textContent).toContain("当前结算：力量豁免。");
  expect(container.textContent).not.toContain("internal_payload");
  expect(container.textContent).not.toContain("1:17");
  await click("先兆骰 2（17 点）");
  await click("接受");
  expect(submitted()).toMatchObject({op:"answer",window_id:"w1",target_id:"1:17",accept:true});
});

test("new hits replay as map effects, but loading an old battle does not", async()=>{
  snapshot.events=[{kind:"final_hit",actor_id:"pc",target:"foe",total:17,revision:1},{kind:"damage",actor_id:"pc",target:"foe",amount:7,damage_type:"slashing",revision:1}];
  await render();
  expect(container.querySelector(".combat-fx")).toBeNull();
  snapshot.revision=2;
  snapshot.events.push({kind:"final_hit",attack_id:"e:2",actor_id:"pc",target:"foe",total:15,weapon_use:"melee",revision:2},{kind:"damage",attack_id:"e:2",actor_id:"pc",target:"foe",amount:4,damage_type:"slashing",revision:2});
  await render(2);
  expect(container.querySelector(".combat-fx .fx-slash")).not.toBeNull();
  expect(container.querySelector(".combat-fx .fx-text.damage")?.textContent).toBe("-4");
});

test("battle map shows three ground-light levels and updates after lighting changes", async () => {
  snapshot.lighting = [
    ["bright", "dim", "dark", "dark"],
    ["dark", "dark", "dark", "dark"],
    ["dark", "dark", "dark", "dark"],
    ["dark", "dark", "dark", "dark"],
  ];
  await render();
  const cell = (x:number) => container.querySelector(`polygon[aria-label^="坐标 ${x}, 0 "]`)!;
  expect(cell(0).classList.contains("light-bright")).toBe(true);
  expect(cell(1).getAttribute("aria-label")).toContain("微光");
  expect(cell(2).classList.contains("light-dark")).toBe(true);
  expect(container.querySelector('[aria-label="地面光照图例"]')?.textContent).toBe("明亮微光黑暗");
  snapshot.lighting[0][2] = "dim";
  snapshot.revision = 2;
  await render(2);
  expect(cell(2).classList.contains("light-dim")).toBe(true);
});

test("initiative log identifies the surprised combatant and shows both dice", async () => {
  snapshot.events = [
    {kind:"roll", purpose:"initiative", actor_id:"foe", sides:20, value:17},
    {kind:"roll", purpose:"initiative", actor_id:"foe", sides:20, value:6},
    {kind:"initiative", target:"foe", total:8, surprised:true},
    {kind:"initiative", target:"pc", total:19},
  ];
  await render();
  const log = container.querySelector('[aria-label="战斗记录"]')?.textContent;
  expect(log).toContain("卫兵 · 先攻 8 · 受突袭");
  expect(log).toContain("卫兵 · 先攻 d20 → 17");
  expect(log).toContain("卫兵 · 先攻 d20 → 6");
  expect(log).not.toContain("游侠 · 先攻 19 · 受突袭");
});

test("raised tiles, stair edges, tokens and a route share the oblique projection", async () => {
  snapshot.map.regions = [
    {id:"floor", name:"下层", elevation_ft:0, runs:[[0,0,4],[1,0,4]]},
    {id:"ledge", name:"岩台", elevation_ft:10, runs:[[2,0,4],[3,0,4]]},
  ];
  snapshot.map.stair_edges = [{from:{x:0,y:1},to:{x:0,y:2}}];
  await render();
  await tile("移动");
  await hex(0,2);
  const route = container.querySelector(".combat-route-line")!.getAttribute("points")!.split(" ");
  expect(Number(route[2].split(",")[1])).toBeLessThan(Number(route[1].split(",")[1]));
  expect(container.querySelectorAll(".raised-stair")).toHaveLength(1);
  expect(container.querySelector('[aria-label^="坐标 0, 2"]')?.getAttribute("aria-label")).toContain("高度 10 尺");
  expect(container.textContent).toContain("岩台 · +10 尺");
  await confirm();
  expect(submitted().intent.path).toEqual([{x:0,y:1},{x:0,y:2}]);
});

test("contiguous legal crossings share a staircase, with a separate staircase beyond a blocked stretch", async () => {
  snapshot.map.width = 6;
  snapshot.map.regions = [
    {id:"floor",name:"低地",elevation_ft:0,runs:[[0,0,6],[1,0,6]]},
    {id:"ledge",name:"台地",elevation_ft:10,runs:[[2,0,6],[3,0,6]]},
  ];
  snapshot.map.stair_edges = [
    {from:{x:0,y:1},to:{x:0,y:2}}, {from:{x:0,y:1},to:{x:1,y:2}},
    {from:{x:4,y:1},to:{x:5,y:2}},
  ];
  await render();
  expect(container.querySelectorAll(".raised-stair")).toHaveLength(2);
  const toggle=container.querySelector<HTMLButtonElement>('[aria-label="显示地格与标高"]')!;
  await act(async()=>toggle.click());
  expect(container.querySelectorAll(".raised-terrain-label")).toHaveLength(0);
  await hex(0,2);
  await confirm();
  expect(submitted().intent.path).toEqual(snapshot.reachable[0].path);
});

test("projects a temporary bridge footprint and updates it when the object expires", async () => {
  snapshot.map.blocked_ground = [{x:0,y:2},{x:1,y:2}];
  snapshot.objects = [{id:"bridge",name:"临时桥",position:{x:0,y:2},cells:snapshot.map.blocked_ground,
    condition:"intact",display_kind:"bridge",interactions:[]}];
  await render();
  expect(container.querySelectorAll(".combat-object.bridge polygon")).toHaveLength(2);
  snapshot.objects = [];
  await render(2);
  expect(container.querySelectorAll(".combat-object.bridge")).toHaveLength(0);
});

test("updates an angled door while retaining its window and the original grid", async () => {
  const angled={from:{x:4,y:5},to:{x:11,y:10},height_ft:8};
  snapshot.map.obstacles=[
    {...angled,id:"door",name:"斜墙门",kind:"door",is_open:false},
    {...angled,id:"window",name:"斜墙窗",kind:"window",is_open:false},
  ];
  await render();
  expect(container.querySelector(".raised-obstacle.door polygon")).not.toBeNull();
  expect(container.querySelectorAll(".combat-tile")).toHaveLength(16);
  snapshot.map.obstacles[0].is_open=true;
  await render(2);
  expect(container.querySelector(".raised-obstacle.door.open polygon")).toBeNull();
  expect(container.querySelector(".raised-obstacle.window polygon")).not.toBeNull();
  expect(container.querySelectorAll(".combat-tile")).toHaveLength(16);
});

test("keeps concealed enemies off the board and cannot locate a concealed turn", async () => {
  snapshot.units[1].visible=false;
  snapshot.current_id="foe";
  snapshot.can_act=false;
  await render();
  expect(container.querySelector('[aria-label="卫兵 12 生命值"]')).toBeNull();
  expect(container.textContent).not.toContain("定位当前单位");
});

test("rotates the map without changing the selected route sent to the server", async () => {
  await render();
  await tile("移动");
  await hex(0,2);
  const routePoints=()=>container.querySelector(".combat-route-line")?.getAttribute("points");
  const before=routePoints();
  expect(before).toBeTruthy();

  const button=(label:string)=>container.querySelector<HTMLButtonElement>(`button[aria-label="${label}"]`)!;
  await act(async()=>button("向右旋转视角").click());
  expect(button("重置视角").textContent).toBe("45°");
  expect(routePoints()).not.toBe(before);
  await act(async()=>button("向左旋转视角").click());
  expect(routePoints()).toBe(before);
  await act(async()=>button("向左旋转视角").click());
  expect(button("重置视角").textContent).toBe("315°");
  await act(async()=>button("重置视角").click());
  expect(routePoints()).toBe(before);
  await act(async()=>button("向右旋转视角").click());
  await confirm();
  expect(submitted().intent.path).toEqual([{x:0,y:1},{x:0,y:2}]);
});

test("ordinary campaigns use room characters and actual terrain without preview flags", async()=>{
  snapshot.map.regions[0].name="矿洞篝火";
  snapshot.map.light_sources=[{position:{x:3,y:1},bright_ft:10,dim_ft:20}];
  snapshot.units[0].name="新角色";
  snapshot.units[1].name="巡逻地精守卫";
  await act(async()=>root.render(<CombatPanel title="北部隧道" party={[{id:"pc",dnd:{class_id:"ranger"}}]}
    roomId="room" roomRevision={1} isHost={false} onChange={()=>{}} onReturn={()=>{}}/>));
  expect(container.querySelector(".cave-rim")).toBeTruthy();
  expect(container.querySelector(".raised-light image")).toBeTruthy();
  const sprites=[...container.querySelectorAll(".miniature image")].map(img=>img.getAttribute("href"));
  expect(sprites.some(src=>src?.includes("mini-archer"))).toBe(true);
  expect(sprites.some(src=>src?.includes("mini-guard"))).toBe(true);
});

test("explicit theme beats cave hints and paints independent surfaces at equal height",async()=>{
  snapshot.map.theme="forest";
  snapshot.map.regions=[
    {id:"a",name:"洞穴",elevation_ft:0,runs:[[0,0,4],[1,0,4]]},
    {id:"b",name:"道路",elevation_ft:0,runs:[[2,0,4],[3,0,4]],material:"dirt_road"},
  ];
  snapshot.map.obstacles=[{id:"fence",name:"木栅栏",kind:"wall",material:"palisade",from:{x:0,y:6},to:{x:12,y:6}}];
  await render();
  expect(container.querySelector(".cave-rim")).toBeNull();
  expect(container.querySelectorAll('.board-stone[fill*="forest_grass"]')).toHaveLength(8);
  expect(container.querySelectorAll('.board-stone[fill*="dirt_road"]')).toHaveLength(8);
  expect(container.querySelector(".stone-crest")?.getAttribute("style")).toContain("palisade");
});

test("large boards retain their theme under the tactical layer",async()=>{
  snapshot.map.width=21;
  snapshot.map.height=20;
  snapshot.map.theme="snow";
  snapshot.map.regions[0].runs=Array.from({length:20},(_,y)=>[y,0,21]);
  await render();
  expect(container.querySelectorAll('.board-stone[fill*="snow"]')).toHaveLength(420);
  expect(container.querySelectorAll('.combat-tile.matte')).toHaveLength(420);
});
