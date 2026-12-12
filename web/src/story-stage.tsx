import { companionImage, investigatorPortrait, investigatorImage, keeperImage, type OccupationCatalog } from "./coc-portraits";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { BookOpen, ChevronLeft, ChevronRight, Feather } from "lucide-react";
import { companionName, Portrait } from "./ui";
import inn from "./assets/story/raven-inn.webp";

import "./story-stage.css";

type Location = {location?:string; plane?:string};
type Cue = {art_key?:string; line:number; portrait:string; name:string};
type StoryEvent = {
  npc_lines?:Cue[]; description?:string; power_name?:string; operation?:string;
  seq:number; kind:string; text:string; actor:string; character_id?:string;
  controller?:string; companion_id?:string; story_location?:Location; round?:number;
};
type StoryRoom = {
  id:string; name:string; round:number; premise:string; is_host:boolean; dm_profile:string;
  scene_art_key?:string; story_location?:Location; story_preview?:boolean; ruleset?:string;
  coc_catalog?:OccupationCatalog;
  characters:{id:string; name:string; companion_id?:string; role?:string; portrait_occupation?:string; portrait_style?:"male"|"female"; dnd?:{class_id?:string}}[];
};
type ImageStatus = {key?:string;status:"missing"|"generating"|"ready"|"failed"|"fallback"; url?:string};

const classPortraits = import.meta.glob<string>("./assets/story/companions/*.webp", {
  eager: true, query: "?url", import: "default",
});

const playerPortraits = import.meta.glob<string>("./assets/story/players/*.webp", {
  eager: true, query: "?url", import: "default",
});

const npcPortraits = import.meta.glob<string>("./assets/story/npcs/*.webp", {
  eager:true, query:"?url", import:"default",
});

function useNpcPortrait(roomId:string, key?:string) {
  const [ready,setReady]=useState<Record<string,string>>({});
  const path=key && /^[a-f0-9]{32}$/.test(key) ? `/api/rooms/${roomId}/npc-art/${key}` : undefined;
  const cached=path && ready[path];
  useEffect(()=>{
    if(!path || cached) return;
    const endpoint=path;
    const controller=new AbortController();
    let timer:ReturnType<typeof setTimeout>;
    async function load() {
      try {
        const result=await fetch(endpoint,{signal:controller.signal});
        if(!result.ok) return;
        const data:ImageStatus=await result.json();
        if(controller.signal.aborted) return;
        if(data.status==="generating") timer=setTimeout(load,3000);
        if(data.status==="ready" && data.url) {
          const url=data.url;
          const picture=new Image();
          picture.src=url;
          if(picture.decode) await picture.decode();
          if(!controller.signal.aborted) setReady(old=>({...old,[endpoint]:url}));
        }
      } catch { /* Keep the local portrait or speaker label. */ }
    }
    void load();
    return ()=>{controller.abort();clearTimeout(timer)};
  },[path,cached]);
  return cached;
}

function dialoguePages(event:StoryEvent) {
  const parts:{text:string;npc?:Cue}[]=[];
  if(event.kind==="narration" && event.npc_lines?.length) {
    const cues=new Map(event.npc_lines.map(cue=>[cue.line,cue]));
    const rows=event.text.split("\n");
    let start=0;
    for(let i=0;i<rows.length;i++) {
      const npc=cues.get(i);
      if(!npc) continue;
      const before=rows.slice(start,i).join("\n").trim();
      if(before) parts.push({text:before});
      parts.push({text:rows[i],npc});
      start=i+1;
    }
    const tail=rows.slice(start).join("\n").trim();
    if(tail) parts.push({text:tail});
  }
  if(!parts.length) parts.push({text:event.text});
  return parts.map((part,page)=>({...event,...part,page,count:parts.length,key:event.seq+"-"+page}));
}

const locationKey = (location?:Location) => JSON.stringify([location?.location ?? "",location?.plane ?? ""]);

export function StoryStage({room,events,onHistory,renderText}:{
  room:StoryRoom; events:StoryEvent[]; onHistory:()=>void; renderText:(text:string)=>ReactNode;
}) {
  const sceneKey = locationKey(room.story_location);
  const artKey = room.scene_art_key ?? sceneKey;
  const entries = events.filter(event=>["narration","action","story_power","coc_clue"].includes(event.kind));
  let boundary=-1;
  for(let i=entries.length-1;i>=0;i--) {
    const place=entries[i].story_location;
    if(place && locationKey(place)!==sceneKey) {boundary=i;break;}
  }
  const lines = (boundary>=0 ? entries.slice(boundary+1) : entries).flatMap(dialoguePages);
  const [reading,setReading] = useState<{scene:string;key:string;follow?:number}|undefined>(()=>
    lines.at(-1)?.kind==="story_power" ? {scene:sceneKey,key:lines.at(-1)!.key} : undefined);
  // A single poll can contain both the declaration and the DM reply.
  // Hold the first unread cast until the reader advances, even across later events.
  const latest=lines.at(-1)?.seq ?? 0;
  const received=useRef(latest);
  useEffect(()=>{
    const cast=lines.find(line=>line.seq>received.current && line.kind==="story_power");
    received.current=latest;
    if(cast) setReading(old=>old?.scene===sceneKey && !old.follow ? old : {scene:sceneKey,key:cast.key});
  },[latest,sceneKey]);
  const [art,setArt] = useState<{key:string;data:ImageStatus}>();
  const [displayed,setDisplayed] = useState<{room:string;url:string}>();
  const pendingImage = useRef<HTMLImageElement>(null);
  const [brokenPortraits,setBrokenPortraits] = useState<ReadonlySet<string>>(()=>new Set());
  const shown = reading?.scene===sceneKey && (!reading.follow || reading.follow===lines.at(-1)?.seq) ? lines.findIndex(line=>line.key===reading.key) : -1;
  const index = shown>=0 ? shown : lines.length-(lines.at(-1)?.count ?? 1);
  const event = lines[index];
  const location = room.story_location?.location || room.name;
  const initialized = entries.some(line=>line.kind==="narration");

  useEffect(()=>{
    if (room.story_preview || room.dm_profile==="demo" || !initialized) return;
    const controller = new AbortController();
    const endpoint = `/api/rooms/${room.id}/scene-art`;
    let timer:ReturnType<typeof setTimeout>;
    function update(data:ImageStatus) {
      setArt({key:artKey,data});
    }
    async function poll() {
      try {
        const status = await fetch(endpoint,{signal:controller.signal});
        if (!status.ok) return update({status:"failed"});
        let data:ImageStatus=await status.json();
        if(controller.signal.aborted || (room.scene_art_key && data.key && data.key!==room.scene_art_key)) return;
        if(data.status==="missing" && room.is_host) {
          const response=await fetch(data.key ? endpoint+"?expected_key="+encodeURIComponent(data.key) : endpoint,{method:"POST",signal:controller.signal});
          if (!response.ok) return update({status:"failed"});
          data=await response.json();
        }
        if(controller.signal.aborted) return;
        update(data);
        if(data.status==="generating" || (data.status==="missing" && !room.is_host)) timer=setTimeout(poll,4000);
      } catch {
        if(!controller.signal.aborted) update({status:"failed"});
      }
    }
    void poll();
    return ()=>{controller.abort();clearTimeout(timer);};
  },[room.id,room.dm_profile,room.story_preview,room.is_host,initialized,sceneKey,artKey,room.scene_art_key]);

  const artState=art?.key===artKey ? art.data : undefined;
  const image=room.story_preview ? inn : displayed?.room===room.id ? displayed.url : undefined;
  const pending=artState?.status==="ready" && artState.url!==image ? artState.url : undefined;
  async function reveal(element:HTMLImageElement,url:string) {
    try {
      await element.decode();
      // A newer scene may have replaced this pending node during decoding.
      if(pendingImage.current===element) setDisplayed({room:room.id,url});
    } catch {
      if(pendingImage.current===element) setArt({key:artKey,data:{status:"failed"}});
    }
  }
  const casting=event?.kind==="story_power";
  const actor=event?.kind==="action" || casting ? event : undefined;
  const character=actor && room.characters.find(row=>row.id===actor.character_id);
  const isCoc=room.ruleset==="coc7";
  const control=actor?.controller ?? (casting ? "human" : undefined);
  const performer=actor?.companion_id ?? (isCoc || casting ? character?.companion_id : undefined);
  const companionId=control==="ai" && companionName(performer) ? performer : undefined;
  const classId=character?.dnd?.class_id;
  const playerStyle=character?.portrait_style ?? (room.story_preview ? "female" : "male");
  const occupation=isCoc && character && investigatorPortrait(character,room.coc_catalog);
  const playerPortrait=control==="human" && occupation
    ? investigatorImage(occupation,playerStyle)
    : control==="human" && !isCoc && classId
    ? playerPortraits[`./assets/story/players/${classId}-${playerStyle}.webp`] : undefined;
  const npc=event?.npc;
  const generated=useNpcPortrait(room.id,isCoc ? undefined : npc?.art_key);
  const choices=npc ? [generated, isCoc ? keeperImage(npc.portrait)
    : npcPortraits[`./assets/story/npcs/${npc.portrait}.webp`]] : companionId ? [
    isCoc ? (occupation ? companionImage(companionId,occupation) : undefined)
      : classPortraits[`./assets/story/companions/${companionId}-${classId}.webp`],
    `/story-portraits/${encodeURIComponent(companionId)}.webp`,
  ] : [playerPortrait];
  const portrait=choices.find(url=>url && !brokenPortraits.has(url));
  const speaker=npc?.name ?? actor?.actor ?? (event?.kind==="coc_clue" ? "KP 私有线索" : room.ruleset==="coc7" ? "KP 旁白" : "DM 旁白");
  const declaration=casting && (event.power_name ?? event.text.match(/尝试使用([^：]+)：/)?.[1]);
  const copy=casting ? event.description ?? event.text.replace(/^.*?尝试使用[^：]+：/,"") : event?.text;
  const nextLabel=casting && lines[index+1]?.operation==="story_power" ? "查看裁定 ›"
    : event && (event.page+1<event.count || event.operation==="story_power" && index<lines.length-1) ? "下一段 ›" : null;
  function browse(next:number) {
    setReading({scene:sceneKey,key:lines[next].key,follow:next===lines.length-1 ? lines[next].seq : undefined});
  }

  return <section className="narrative-stage" aria-label="叙事场景">
    {/* Preserve the decoded DOM node when promoting the new backdrop. */}
    {[image,pending].map(url=>url && <img key={url} className="narrative-background" src={url} alt=""
      ref={url===pending ? pendingImage : undefined}
      style={url===pending ? {visibility:"hidden"} : undefined}
      onLoad={url===pending ? event=>void reveal(event.currentTarget,url) : undefined}
      onError={url===pending ? ()=>setArt({key:artKey,data:{status:"failed"}}) : undefined}/>)}
    <div className="narrative-light" aria-hidden="true"/>
    <header className="narrative-stage-heading">
      <span className="narrative-location"><Feather size={15}/>{location}</span>
      {(artState?.status==="generating" || pending) && <span className="narrative-art-status" role="status">绘制场景中…</span>}
      {artState?.status==="failed" && <span className="narrative-art-status" role="status">背景暂不可用</span>}
    </header>
    {(actor || (npc && portrait)) && <div className="narrative-figure" aria-hidden="true">
      {portrait ? <img className={portrait===generated ? "generated-npc" : undefined} src={portrait} alt="" onError={()=>setBrokenPortraits(previous=>new Set([...previous,portrait]))}/>
        : <Portrait name={speaker} classId={character?.dnd?.class_id} size="lg" />}
    </div>}
    <div className="narrative-dialogue">
      <strong className="narrative-speaker">{event ? speaker + (declaration ? " · " + declaration : "") : "战役背景"}</strong>
      <div key={event?.key} className="narrative-copy" tabIndex={0} aria-live="polite">
        {renderText(copy || room.premise)}
      </div>
      <nav className="narrative-controls" aria-label="阅读进度">
        <button type="button" title="冒险记录" aria-label="查看冒险记录" onClick={onHistory}><BookOpen size={16}/></button>
        <span>{event?.count>1 && `本幕 ${event.page+1} / ${event.count}`}</span>
        <button type="button" disabled={index<=0} aria-label="上一段" onClick={()=>browse(index-1)}><ChevronLeft size={18}/></button>
        <button type="button" disabled={index<0||index>=lines.length-1} aria-label="下一段" onClick={()=>browse(index+1)}>{nextLabel ?? <ChevronRight size={18}/>}</button>
        {shown>=0 && event?.seq!==lines.at(-1)?.seq && <button type="button" onClick={()=>setReading(undefined)}>回到最新</button>}
      </nav>
    </div>
  </section>;
}
