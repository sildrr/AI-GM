import React,{act} from "react";
import {createRoot} from "react-dom/client";
import {expect,test} from "vitest";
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
