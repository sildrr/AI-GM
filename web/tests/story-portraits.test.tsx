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
