import {useState, type ReactNode} from "react";
import {ChevronUp, Dices, X} from "lucide-react";

type RollEvent = {
  seq:number; actor:string; text:string; operation?:string; label?:string; power_name?:string;
  result?:{
    rolls?:unknown; natural?:number; total?:number; dc?:number; success?:boolean;
    advantage?:boolean; disadvantage?:boolean; original_natural?:number; notation?:string;
    guidance_bonus?:number; pass_without_trace_bonus?:number; check_adjustments?:{name:string;roll:{total:number}}[];
    slot?:{rank:number;remaining:number}; resource?:{remaining:number}; allowed?:boolean;
    check_effect?:{option?:string;targets?:string[]};
  };
};

function Outcome({event:e}:{event:RollEvent}) {
  const r=e.result;
  if(!r) return null;
  if(e.operation==="story_power_ruling") return <div className="roll-receipt">
    <b>{e.text}</b>
    {r.slot && <span>{r.slot.rank} 环法术位 −1 · 剩余 {r.slot.remaining}</span>}
    {r.resource && <span>可用次数 −1 · 剩余 {r.resource.remaining}</span>}
    {r.check_effect && <span>{[r.check_effect.targets?.join("、"),r.check_effect.option].filter(Boolean).join(" · ")}</span>}
  </div>;
  const rolls=Array.isArray(r.rolls) ? r.rolls.flat().join("、") : "";
  if(e.operation==="story_power_healing") return <div className="roll-receipt">
    <b>{e.text}</b><span>{r.notation} [{rolls}] = {r.total}</span>
  </div>;
  const mod=typeof r.total==="number" && typeof r.natural==="number" ? r.total-r.natural : undefined;
  return <div className="roll-receipt">
    <b>{[e.actor,e.power_name,e.label || r.notation].filter(Boolean).join(" · ")}</b>
    {typeof r.total==="number" && <div className="roll-sum">
      <span>{r.advantage?"优势":r.disadvantage?"劣势":""} d20 [{rolls || r.natural}]</span>
      {mod!==undefined && <span>{mod<0?"−":"+"} {Math.abs(mod)} =</span>}
      <strong>{r.total}</strong><span>/ DC {r.dc}</span>
    </div>}
    <strong className={r.success?"roll-pass":"roll-fail"}>{r.success?"成功":r.total==null?"自动失败":"失败"}</strong>
    {r.original_natural!==undefined && <small>重掷前 {r.original_natural}</small>}
    {r.guidance_bonus && <small>含神导术 1d4 +{r.guidance_bonus}</small>}
    {r.pass_without_trace_bonus && <small>含行动无踪 +{r.pass_without_trace_bonus}</small>}
    {r.check_adjustments?.map(row=><small key={row.name}>含{row.name} +{row.roll.total}</small>)}
  </div>;
}

export function StoryRolls({events, children, pendingKey}:{events:RollEvent[]; children:ReactNode; pendingKey?:string}) {
  // Do not replay the campaign's entire dice history on entry.
  const [seen,setSeen]=useState(()=>events.at(-1)?.seq ?? 0);
  const [collapsed,setCollapsed]=useState<string>();
  const fresh=events.filter(e=>e.seq>seen && e.result &&
    (e.operation==="check" || e.operation==="story_power_healing" || e.operation==="story_power_ruling"));
  if(!children && !fresh.length) return null;
  if(children && pendingKey && collapsed===pendingKey && !fresh.length) {
    return <button className="roll-reopen" onClick={()=>setCollapsed(undefined)}><Dices size={16}/>展开检定</button>;
  }
  return <aside aria-label="剧情检定与结算" className="story-rolls">
    <header><Dices size={19}/>{children?"剧情检定":"结算结果"}
      {children && !fresh.length && <button aria-label="收起待处理检定" onClick={()=>setCollapsed(pendingKey)}><ChevronUp size={18}/></button>}
      {!!fresh.length && <button aria-label="收起结算结果" onClick={()=>setSeen(fresh.at(-1)!.seq)}><X size={17}/></button>}
    </header>
    {children}
    {!!fresh.length && <div className="roll-results" aria-live="polite">
      {[...fresh].reverse().map(e=><Outcome key={e.seq} event={e}/>)}
    </div>}
  </aside>;
}
