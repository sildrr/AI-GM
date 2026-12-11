import {useState} from "react";
import {requestId} from "./request-id";

const ABILITY_NAMES:Record<string,string> = {
  str:"力量", dex:"敏捷", con:"体质", int:"智力", wis:"感知", cha:"魅力",
};
const PARAMETER_NAMES:Record<string,string> = {
  ability:"属性", point:"落点", actor:"目标", token:"预存骰", option:"选项", integer:"数值",
};
const OPTION_NAMES:Record<string,string> = {prone:"倒地",move:"水平移动",...ABILITY_NAMES};

export function RuleDecisions({room,onChange}:{room:any;onChange:()=>Promise<unknown>}) {
  const [values,setValues]=useState<Record<string,string>>({});
  const [busy,setBusy]=useState(false),[error,setError]=useState("");
  const windows=room.rule_windows || [];
  if(!windows.length)return null;
  const w=windows[0];
  const storyCheck = !!w.check_id;
  const actorName = room.characters.find((c: any) => c.id === w.actor_id)?.name;
  const luckyLabels: Record<string, string> = w.definition_id === "story-check.lucky"
    ? {accept: "使用幸运", decline: "不使用"} : {};
  async function answer(choice:string){
    setBusy(true);setError("");
    try{
      const selections=choice===w.decline?[]:(w.parameters||[]).filter((p:any)=>values[p.id]!==undefined && values[p.id]!=="").map((p:any)=>({id:p.id,value:p.kind==="actor"?{kind:"actor",actor_ids:values[p.id].split(",")}:p.kind==="point"?{kind:"point",position:JSON.parse(values[p.id])}:{kind:p.kind,value:p.kind==="integer"?Number(values[p.id]):values[p.id]}}));
      const response=await fetch(`/api/rooms/${room.id}/rules/decision`,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({request_id:requestId(),window_id:w.id,expected_revision:room.revision,control_version:w.control_version,choice,selections})});
      const data=await response.json();if(!response.ok)throw new Error(data.detail || "选择未完成");
      setValues({});await onChange();
    }catch(e:any){setError(e.message);}finally{setBusy(false);}
  }
  return <section className={"panel rule-decisions" + (storyCheck ? " story-rule-decision" : "")} aria-label="待决规则选择" role="region"><h3>{w.name}</h3>
    <p>{!w.can_answer ? (actorName ? `等待 ${actorName} 的控制者选择。` : "正在等待对应角色的控制者作出选择。") : w.authority === "gm" ? "由 AI DM 裁定，主持者也可在此选择。" : "完成选择后继续结算。"}</p>
    {w.can_answer && w.visible?.result?.total!==undefined && <p>检定结果：{w.visible.result.total}{w.visible.result.dc!==undefined?` / DC ${w.visible.result.dc}`:""}</p>}
    {w.can_answer && (w.parameters||[]).map((p:any)=><label key={p.id}>{p.label || PARAMETER_NAMES[p.kind] || "参数"}{p.kind==="point"?<select aria-label={p.label || PARAMETER_NAMES[p.kind] || "参数"} value={values[p.id]||""} onChange={e=>setValues({...values,[p.id]:e.target.value})}><option value="">请选择合法落点</option>{(p.points||[]).map((o:any)=><option key={JSON.stringify(o.position)} value={JSON.stringify(o.position)}>{o.label}</option>)}</select>:p.kind==="option"||p.kind==="ability"||p.kind==="actor"||p.kind==="token"?<select aria-label={p.label || PARAMETER_NAMES[p.kind] || "参数"} value={values[p.id]||""} onChange={e=>setValues({...values,[p.id]:e.target.value})}><option value="">请选择</option>{(p.kind==="actor"?[...room.characters,...(room.rule_entities||[]),...(room.combat?.enemies||[])].filter((c:any)=>!p.options?.length||p.options.includes(c.id)).map((c:any)=>({value:c.id,label:c.name})):p.kind==="ability"?Object.entries(ABILITY_NAMES).map(([value,label])=>({value,label})):p.kind==="token"?(room.rule_tokens||[]).filter((t:any)=>t.holder===w.actor_id).map((t:any)=>({value:t.id,label:`预存骰 ${t.value}`})):(p.options||[]).map((x:string,index:number)=>({value:x,label:OPTION_NAMES[x]||`选项 ${index+1}`}))).map((o:any)=><option key={o.value} value={o.value}>{o.label}</option>)}</select>:<input aria-label={p.label || PARAMETER_NAMES[p.kind] || "参数"} type={p.kind==="integer"?"number":"text"} min={p.minimum} max={p.maximum} value={values[p.id]||""} onChange={e=>setValues({...values,[p.id]:e.target.value})}/>}</label>)}
    {w.can_answer && <div className="rule-choice-actions">{w.choices.map((choice:string,index:number)=><button key={choice} className={storyCheck ? (choice === w.decline || w.choices.length > 2 ? "secondary" : "primary") : undefined} disabled={busy||room.paused||(storyCheck&&room.busy)} onClick={()=>answer(choice)}>{(w.choice_labels?.[choice]||luckyLabels[choice]||({now:"现在传送",later:"本回合稍后传送",relentless:"坚韧：免费d8",superiority:"消耗卓越骰",...ABILITY_NAMES,ft0:"不推离",ft5:"推离5尺",ft10:"推离10尺",ft15:"推离15尺",accept:"使用",use:"使用",decline:"放弃",merge:"装备融入形态",drop:"装备落在原地",retain:"继续穿戴",cancel:"取消",dc_5:"DC 5（非常容易）",dc_10:"DC 10（容易）",dc_15:"DC 15（中等）",dc_20:"DC 20（困难）",dc_25:"DC 25（非常困难）",dc_30:"DC 30（几乎不可能）",automatic_success:"无需检定，成功",impossible:"不可能／不允许",possible:"可行",willing:"愿意",hesitant:"犹豫，进行检定",unwilling:"不愿意"} as Record<string,string>)[choice]||[...room.characters,...(room.combat?.enemies||[])].find((c:any)=>c.id===choice)?.name||`选项 ${index+1}`)}</button>)}</div>}
    {error && <p role="alert">{error}</p>}
  </section>;
}
