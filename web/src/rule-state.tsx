import {useState} from "react";
import {requestId} from "./request-id";
export function RuleState({room,onChange}:{room:any;onChange:()=>Promise<unknown>}) {
 const [busy,setBusy]=useState(false),[error,setError]=useState("");
 const growth=(room.characters||[]).filter((c:any)=>c.dnd?.rule_growth_pending);
 const tasks=room.rule_tasks||[];
 if(!growth.length&&!tasks.length)return null;
 async function command(cmd:any){setBusy(true);setError("");try{const r=await fetch(`/api/rooms/${room.id}/dnd/command`,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({request_id:requestId(),command:{...cmd,turn_id:room.combat?.turn_id}})});const data=await r.json();if(!r.ok)throw new Error(data.detail||"操作未完成");await onChange();}catch(e:any){setError(e.message);}finally{setBusy(false);}}
 return <section className="panel rule-state" aria-label="规则状态">
 {growth.map((c:any)=><div key={c.id}><h3>{c.name}：确认能力成长</h3><p>{(c.dnd.rule_growth_pending.names || c.dnd.rule_growth_pending.definitions).join("、")}</p><button disabled={busy||!c.can_confirm_level} onClick={()=>command({op:"confirm_rule_growth",actor_id:c.id,confirmation_id:c.dnd.rule_growth_pending.id})}>确认成长内容</button></div>)}
 {tasks.map((t:any)=><div key={t.id}><p>持续任务 · {t.name || "进行中"}</p>{t.can_act&&<><button disabled={busy} onClick={()=>command({op:"task_maintain",actor_id:t.source,task_id:t.id})}>投入维持动作</button><button disabled={busy} onClick={()=>command({op:"task_release",actor_id:t.source,task_id:t.id})}>释放</button><button disabled={busy} onClick={()=>command({op:"task_cancel",actor_id:t.source,task_id:t.id})}>取消任务</button></>}{t.can_observe&&<button disabled={busy} onClick={()=>command({op:"task_observe",actor_id:t.source,task_id:t.id})}>主持者确认触发</button>}</div>)}
 {error&&<p role="alert">{error}</p>}</section>;
}
