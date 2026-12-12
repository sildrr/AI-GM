import {CocInvestigator} from "../src/coc";
import React,{act} from "react";
import {createRoot} from "react-dom/client";
import {expect,test,vi} from "vitest";
import {StoryStage} from "../src/story-stage";

test("selects the speaking companion's portrait by class and keeps the AI art out of human and DM turns",async()=>{
  (globalThis as typeof globalThis & {IS_REACT_ACT_ENVIRONMENT:boolean}).IS_REACT_ACT_ENVIRONMENT=true;
  const area=document.createElement("div");
  document.body.append(area);
  const root=createRoot(area);
  const room={
    id:"room",name:"渡鸦旅店",round:1,premise:"故事背景",is_host:true,dm_profile:"demo",
    characters:[{id:"hero",name:"米拉",dnd:{class_id:"cleric"}}],
  };
  const event={seq:1,kind:"action",text:"我点亮神龛。",actor:"米拉",character_id:"hero",controller:"ai",companion_id:"claude"};
  async function render(entry:typeof event) {
    await act(async()=>root.render(<StoryStage room={room} events={[entry]} onHistory={()=>{}} renderText={text=>text}/>));
  }
  const portrait=()=>area.querySelector(".narrative-figure > img")?.getAttribute("src");
  try {
    await render(event);
    expect(portrait()).toContain("claude-cleric.webp");
    room.characters[0].dnd.class_id="bard";
    await render(event);
    expect(portrait()).toContain("claude-bard.webp");
    room.characters[0].dnd.class_id="fighter";
    await render(event);
    expect(portrait()).toContain("claude-fighter.webp");
    room.characters[0].dnd.class_id="artificer";
    await render(event);
    expect(portrait()).toBe("/story-portraits/claude.webp");
    await render({...event,controller:"human"});
    expect(portrait()).toBeUndefined();
    await render({...event,kind:"narration",actor:"DM"});
    expect(area.querySelector(".narrative-figure")).toBeNull();
  } finally {
    await act(async()=>root.unmount());
    area.remove();
  }
});


test("covers all twelve classes for each configured companion family",()=>{
  const sprites=import.meta.glob("../src/assets/story/companions/*.webp",{query:"?url"});
  const families=["claude","deepseek","gemini","gpt"];
  const classes=["barbarian","bard","cleric","druid","fighter","monk","paladin","ranger","rogue","sorcerer","warlock","wizard"];
  for(const family of families) {
    for(const classId of classes) {
      expect(sprites[`../src/assets/story/companions/${family}-${classId}.webp`]).toBeDefined();
    }
  }
});

test("a human character gets a default class portrait and can switch to the other style",async()=>{
  (globalThis as typeof globalThis & {IS_REACT_ACT_ENVIRONMENT:boolean}).IS_REACT_ACT_ENVIRONMENT=true;
  const area=document.createElement("div");
  document.body.append(area);
  const root=createRoot(area);
  const hero={id:"hero",name:"sildr",dnd:{class_id:"ranger"},portrait_style:undefined as "female"|undefined};
  const room={id:"room",name:"无冬城",round:1,premise:"故事背景",is_host:true,dm_profile:"demo",characters:[hero]};
  const event={seq:1,kind:"action",text:"我走向城门。",actor:"sildr",character_id:"hero",controller:"human"};
  const render=()=>act(async()=>root.render(<StoryStage room={room} events={[event]} onHistory={()=>{}} renderText={text=>text}/>));
  const portrait=()=>area.querySelector(".narrative-figure > img")?.getAttribute("src");
  try {
    await render();
    expect(portrait()).toContain("ranger-male.webp");
    hero.portrait_style="female";
    await render();
    expect(portrait()).toContain("ranger-female.webp");
  } finally {
    await act(async()=>root.unmount());
    area.remove();
  }
});

test("NPC dialogue pages retain narration, switch portraits and clear them on return",async()=>{
  (globalThis as typeof globalThis & {IS_REACT_ACT_ENVIRONMENT:boolean}).IS_REACT_ACT_ENVIRONMENT=true;
  const area=document.createElement("div");
  const root=createRoot(area);
  const room={id:"a",name:"城门",round:2,premise:"",is_host:true,dm_profile:"demo",characters:[]};
  const entry={seq:2,kind:"narration",actor:"DM",text:"门开了。\n请留步！\n我认识他们。\n雨停了。",
    npc_lines:[{line:1,portrait:"guard",name:"守卫"},{line:2,portrait:"merchant",name:"安娜"}]};
  const next=()=>act(async()=>area.querySelector<HTMLButtonElement>('[aria-label="下一段"]')!.click());
  const portrait=()=>area.querySelector(".narrative-figure img")?.getAttribute("src");
  try {
    await act(async()=>root.render(<StoryStage room={room} events={[entry]} onHistory={()=>{}} renderText={text=>text}/>));
    expect(area.textContent).toContain("门开了");
    await next();
    expect(portrait()).toContain("guard.webp");
    expect(area.textContent).toContain("守卫");
    await next();
    expect(portrait()).toContain("merchant.webp");
    await next();
    expect(portrait()).toBeUndefined();
    expect(area.textContent).toContain("雨停了");
  } finally {await act(async()=>root.unmount());}
});

test("CoC matches old and renamed investigators and only shows NPCs on public narration", async () => {
  (globalThis as typeof globalThis & {IS_REACT_ACT_ENVIRONMENT:boolean}).IS_REACT_ACT_ENVIRONMENT=true;
  const area=document.createElement("div");
  const root=createRoot(area);
  const hero={id:"pc",name:"林",role:"记者",portrait_occupation:"",portrait_style:undefined as "female"|undefined};
  const room={id:"c",name:"钟楼",round:1,premise:"",is_host:true,dm_profile:"demo",ruleset:"coc7",
    coc_catalog:{occupations:[{id:"journalist",name:"记者"}]},characters:[hero]};
  const render=(kind:string)=>act(async()=>root.render(<StoryStage room={room}
    events={[{seq:1,kind,text:"下午好。",actor:"林",character_id:"pc",controller:"human",
      npc_lines:[{line:0,portrait:"librarian",name:"管理员"}]}]} onHistory={()=>{}} renderText={text=>text}/>));
  const portrait=()=>area.querySelector(".narrative-figure img")?.getAttribute("src");
  try {
    await render("action");
    expect(portrait()).toContain("journalist-male.webp");
    hero.role="地方报记者";
    hero.portrait_occupation="journalist";
    hero.portrait_style="female";
    await render("action");
    expect(portrait()).toContain("journalist-female.webp");
    await render("narration");
    expect(portrait()).toContain("coc/npcs/librarian.webp");
    expect(area.textContent).toContain("管理员");
    await render("coc_clue");
    expect(portrait()).toBeUndefined();
    expect(area.textContent).toContain("KP 私有线索");
  } finally {
    await act(async()=>root.unmount());
  }
});

test("CoC companion portraits follow the recorded AI, with legacy, handoff and custom fallbacks",async()=>{
  (globalThis as typeof globalThis & {IS_REACT_ACT_ENVIRONMENT:boolean}).IS_REACT_ACT_ENVIRONMENT=true;
  const area=document.createElement("div");
  const root=createRoot(area);
  const hero={id:"pc",name:"林",role:"地方医生",portrait_occupation:"doctor",companion_id:"deepseek"};
  const room={id:"c",name:"钟楼",round:1,premise:"",is_host:true,dm_profile:"demo",ruleset:"coc7",
    coc_catalog:{occupations:[{id:"doctor",name:"医生"}]},characters:[hero]};
  const render=(companion_id?:string,controller="ai")=>act(async()=>root.render(<StoryStage room={room}
    events={[{seq:1,kind:"action",text:"检查伤处。",actor:"林",character_id:"pc",controller,companion_id}]}
    onHistory={()=>{}} renderText={text=>text}/>));
  const portrait=()=>area.querySelector(".narrative-figure img")?.getAttribute("src");
  try {
    await render();
    expect(portrait()).toContain("coc/companions/deepseek-doctor.webp");
    for(const family of ["claude","deepseek","gemini","gpt"]) {
      await render(family);
      expect(portrait()).toContain("coc/companions/"+family+"-doctor.webp");
    }
    await render("claude","human");
    expect(portrait()).toContain("coc/players/doctor-male.webp");
    hero.portrait_occupation="";
    await render("claude");
    expect(portrait()).toBe("/story-portraits/claude.webp");
  } finally {
    await act(async()=>root.unmount());
  }
});

test("CoC AI creation previews the selected occupation", async()=>{
  (globalThis as typeof globalThis & {IS_REACT_ACT_ENVIRONMENT:boolean}).IS_REACT_ACT_ENVIRONMENT=true;
  const area=document.createElement("div");
  const root=createRoot(area);
  const actor={id:"pc",name:"林",can_control:false,can_manage_ai:true,hp:10,max_hp:10,
    companion_id:"gemini",coc:{configured:false}};
  const occupations=["journalist","author"].map(id=>({id,name:id,attributes:{},skills:{},luck:50,persona:""}));
  try {
    await act(async()=>root.render(<CocInvestigator actor={actor} disabled={false} send={async()=>true}
      catalog={{occupations,skills:{},attributes:{}}}/>));
    const preview=()=>area.querySelector<HTMLImageElement>(".coc-companion-preview")?.src;
    expect(preview()).toContain("gemini-journalist.webp");
    const select=area.querySelector("select")!;
    await act(async()=>{
      select.value="author";
      select.dispatchEvent(new Event("change",{bubbles:true}));
    });
    expect(preview()).toContain("gemini-author.webp");
    expect(area.querySelector(".coc-portraits")).toBeNull();
  } finally {
    await act(async()=>root.unmount());
  }
});

test("generated NPC portrait replaces its fallback only on the matching page and is reused",async()=>{
  (globalThis as any).IS_REACT_ACT_ENVIRONMENT=true;
  const area=document.createElement("div");
  const root=createRoot(area);
  const key="a".repeat(32);
  const url=`/api/rooms/a/npc-art/${key}/image`;
  const room={id:"a",name:"商店",round:2,premise:"",is_host:false,dm_profile:"dm",characters:[]};
  let finish!:()=>void;
  const pending=new Promise<void>(resolve=>{finish=resolve});
  const fetcher=vi.fn(async (path:string)=>{
    if(path.includes("npc-art")) await pending;
    return {ok:true,json:async()=>path.includes("npc-art")?{status:"ready",url}:{status:"fallback"}};
  });
  vi.stubGlobal("fetch",fetcher);
  const cue={portrait:"innkeeper",name:"巴森",art_key:key};
  const entry={seq:2,kind:"narration",actor:"DM",text:"你好。\n门开了。\n再见。",
    npc_lines:[{line:0,...cue},{line:2,...cue}]};
  const next=()=>act(async()=>area.querySelector<HTMLButtonElement>('[aria-label="下一段"]')!.click());
  const portrait=()=>area.querySelector(".narrative-figure img")?.getAttribute("src");
  try {
    await act(async()=>root.render(<StoryStage room={room} events={[entry]} onHistory={()=>{}} renderText={text=>text}/>));
    expect(portrait()).toContain("innkeeper.webp");
    await act(async()=>finish());
    expect(portrait()).toBe(url);
    await next();
    expect(portrait()).toBeUndefined();
    await next();
    expect(portrait()).toBe(url);
    expect(fetcher.mock.calls.filter(([path])=>path.includes("npc-art"))).toHaveLength(1);
  } finally {await act(async()=>root.unmount());vi.unstubAllGlobals();}
});

test("CoC module artwork is used for public NPC dialogue without generating images",async()=>{
  (globalThis as any).IS_REACT_ACT_ENVIRONMENT=true;
  const area=document.createElement("div");
  const root=createRoot(area);
  const key="e".repeat(32);
  const path=`/api/rooms/house/npc-art/${key}`;
  const room={id:"house",name:"波士顿",round:2,premise:"",is_host:false,dm_profile:"demo",characters:[],ruleset:"coc7"};
  const fetcher=vi.fn(async (url:string)=>({ok:true,json:async()=>({status:"ready",url:url+"/image"})}));
  vi.stubGlobal("fetch",fetcher);
  const entry={seq:2,kind:"narration",actor:"KP",text:"请进。",npc_lines:[{line:0,portrait:"unique",name:"诺特先生",art_key:key}]};
  try {
    await act(async()=>root.render(<StoryStage room={room} events={[entry]} onHistory={()=>{}} renderText={text=>text}/>));
    expect(area.textContent).toContain("诺特先生");
    expect(area.querySelector(".narrative-figure img")?.getAttribute("src")).toBe(path+"/image");
    expect(fetcher.mock.calls.map(([url])=>url)).toEqual([path]);
  } finally {await act(async()=>root.unmount());vi.unstubAllGlobals();}
});
