import React,{act} from "react";
import {createRoot} from "react-dom/client";
import {expect,test,vi} from "vitest";
import {StoryStage} from "../src/story-stage";

test("redraws and scene changes retain the previous backdrop until the latest image decodes",async()=>{
  (globalThis as typeof globalThis & {IS_REACT_ACT_ENVIRONMENT:boolean}).IS_REACT_ACT_ENVIRONMENT=true;
  const area=document.createElement("div");
  const root=createRoot(area);
  const room={id:"room",name:"冒险",round:1,premise:"",is_host:true,dm_profile:"dm",
    story_location:{location:"南门"},characters:[],scene_art_key:"day"};
  const events=["门开了。","门关了。"].map((text,seq)=>({kind:"narration",actor:"DM",seq,text}));
  const render=()=>act(async()=>root.render(<StoryStage room={{...room}} events={events} onHistory={()=>{}} renderText={t=>t}/>));
  const image=()=>Array.from(area.querySelectorAll<HTMLImageElement>(".narrative-background"))
    .find(node=>node.style.visibility!=="hidden")?.getAttribute("src");
  async function load(url:string,decoded=Promise.resolve()) {
    const node=area.querySelector<HTMLImageElement>(`img[src="${url}"]`)!;
    node.decode=()=>decoded;
    await act(async()=>{node.dispatchEvent(new Event("load"));});
    return node;
  }
  const request=vi.fn();
  for(const data of [{status:"ready",key:"day",url:"/day"},{status:"missing",key:"night"},
    {status:"generating",key:"night"},{status:"ready",key:"night",url:"/night"}]) {
    request.mockResolvedValueOnce({ok:true,json:async()=>data});
  }
  vi.stubGlobal("fetch",request);
  vi.useFakeTimers();
  try {
    await render();
    await load("/day");
    await act(async()=>area.querySelector<HTMLButtonElement>('[aria-label="上一段"]')!.click());
    room.round++;
    await render();
    expect(request).toHaveBeenCalledTimes(1);
    room.scene_art_key="night";
    await render();
    expect(image()).toBe("/day");
    expect(request.mock.calls[2][0]).toContain("?expected_key=night");
    expect(request.mock.calls[2][1].method).toBe("POST");
    await act(async()=>vi.advanceTimersByTimeAsync(4000));
    expect(image()).toBe("/day");
    const night=await load("/night");
    expect(image()).toBe("/night");
    expect(area.querySelector(".narrative-background")).toBe(night);
    expect(area.textContent).toContain("门开了。");

    async function enter(place:string) {
      room.story_location={location:place};
      room.scene_art_key=place;
      request.mockResolvedValueOnce({ok:true,json:async()=>({status:"ready",key:place,url:"/"+place})});
      await render();
      expect(image()).toBe("/night");
    }
    await enter("forest");
    let finish!:()=>void;
    await load("/forest",new Promise<void>(resolve=>{finish=resolve;}));
    expect(image()).toBe("/night");
    await enter("bridge");
    await act(async()=>{finish();});
    expect(image()).toBe("/night");
    await act(async()=>{area.querySelector('img[src="/bridge"]')!.dispatchEvent(new Event("error"));});
    expect(image()).toBe("/night");
    await enter("inn");
    await load("/inn");
    expect(image()).toBe("/inn");
  } finally {
    await act(async()=>root.unmount());
    vi.useRealTimers();
    vi.unstubAllGlobals();
  }
});
