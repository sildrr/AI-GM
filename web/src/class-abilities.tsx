import React,{useState} from 'react';
import {SpellAllocation,allocationEntries,validAllocation,type SpellAllocations} from './spell-allocations';

type AbilityParameter={id:string;label:string;kind:string;required?:boolean;minimum?:number;maximum?:number;default?:number;options?:string[];option_labels?:Record<string,string>;points?:{position:{x:number;y:number};label:string}[]};
export type AbilityOption={id:string;name:string;cost_name:string;remaining:number|null;maximum:number|null;description:string;available:boolean;unavailable_reason:string;enabled?:boolean|null;target?:string;targets?:{id:string;name:string;hp:number;max_hp:number}[];slots?:Record<string,{max:number;remaining:number}>;allocation_max?:number;recovery_max?:number;parameters?:AbilityParameter[];spell_specs?:Record<string,{name:string;level:number;parameters:AbilityParameter[];allocation_by_slot?:Record<string,Record<string,number>>}>};
export function FeatureActions({options,canAct,pending,onUse}:{options:AbilityOption[];canAct:boolean;pending:boolean;onUse:(id:string,parameters?:Record<string,unknown>)=>unknown}){
 if(!options.length)return null;
 return <section className="feature-actions" aria-label="职业能力"><h3>职业能力</h3>{options.map(option=><Ability key={option.id} option={option} disabled={!canAct||pending||!option.available} onUse={onUse}/>)}</section>
}
function Ability({option:a,disabled,onUse}:{option:AbilityOption;disabled:boolean;onUse:(id:string,parameters?:Record<string,unknown>)=>unknown}){
 const [expanded,setExpanded]=useState(false),[target,setTarget]=useState(''),[chosen,setChosen]=useState<string[]>([]),[amounts,setAmounts]=useState<Record<string,number>>({}),[slot,setSlot]=useState(''),[restores,setRestores]=useState<Record<string,number>>({});
 const [fields,setFields]=useState<Record<string,string>>({});
 const [spellAllocations,setSpellAllocations]=useState<SpellAllocations>({});
 const spell=fields.spell??a.parameters?.find(p=>p.id==='spell')?.options?.[0]??'';
 const nested=a.spell_specs?.[spell]?.parameters||[];
 const extra=[...(a.parameters||[]).filter(p=>!a.spell_specs||p.id!=='spell_parameters'),...nested.filter(p=>p.kind!=='allocation').map(p=>({...p,id:'spell:'+p.id}))];
 const fallback=(p:AbilityParameter)=>p.default!==undefined&&p.default!==null?String(p.default):p.required===false?'':['integer','number'].includes(p.kind)?String(p.id==='slot'&&a.spell_specs?Math.max(p.minimum??1,a.spell_specs[spell]?.level??0):p.minimum??1):p.options?.[0]||'';
 const needsInput=(a.target&&a.target!=='self')||extra.length>0;
 const legalTargets=a.targets||[],legalIds=new Set(legalTargets.map(t=>t.id));
 const selected=legalIds.has(target)?target:(legalTargets[0]?.id||'');
 const slotOptions=Object.entries(a.slots||{}).filter(([,s])=>s.remaining>0),selectedSlot=slotOptions.some(([r])=>r===slot)?slot:(slotOptions[0]?.[0]||'');
 const allocation=legalTargets.filter(t=>(amounts[t.id]||0)>0).map(t=>({target_id:t.id,amount:amounts[t.id]}));
 const restoreList=Object.entries(restores).flatMap(([rank,count])=>Array.from({length:Math.max(0,Math.min(20,count||0))},()=>Number(rank)));
 const allocationTotal=allocation.reduce((sum,x)=>sum+x.amount,0),restoreTotal=restoreList.reduce((sum,x)=>sum+x,0);
 const multiple=chosen.filter(id=>legalIds.has(id));
 let invalid=false,params:Record<string,unknown>={};
 if(['single','single_other','ally'].includes(a.target||'')){invalid=!selected;params={target_id:selected}}
 if(a.target==='optional'){if(legalIds.has(target))params={target_id:target};}
 if(a.target==='multiple'){invalid=!multiple.length;params={targets:multiple}}
 if(a.target==='optional_multiple')params={targets:multiple};
 if(a.target==='allocation'){invalid=!allocation.length||allocationTotal>(a.allocation_max||0);params={allocations:allocation}}
 if(a.target==='slot'){invalid=!selectedSlot;params={slot_level:Number(selectedSlot)}}
 if(a.target==='slots'){invalid=!restoreList.length||restoreTotal>(a.recovery_max||0);params={restore_slots:restoreList}}
 const nestedValues:Record<string,unknown>={};
 for(const p of extra){const raw=fields[p.id]??fallback(p);if(p.required===false&&raw==='')continue;if(p.kind==='point'){const point=p.points?.find(o=>JSON.stringify(o.position)===raw);if(!point)invalid=true;else params={...params,target_point:point.position};continue;}const numeric=['integer','number'].includes(p.kind);const value=numeric?Number(raw):raw;if((numeric&&(!Number.isFinite(value)||(p.kind==='integer'&&!Number.isInteger(value))||Number(value)<(p.minimum??0)||Number(value)>(p.maximum??1000000)))||raw==='')invalid=true;if(p.id.startsWith('spell:'))nestedValues[p.id.slice(6)]=value;else params={...params,parameters:{...(params.parameters as any||{}),[p.id]:value}};}
 const slotParameter=a.parameters?.find(p=>p.id==='slot');
 const spellRank=fields.slot??(slotParameter?fallback(slotParameter):String(a.spell_specs?.[spell]?.level??0));
 const counts=a.spell_specs?.[spell]?.allocation_by_slot?.[spellRank]||{};
 for(const p of nested.filter(p=>p.kind==='allocation')){
  if(multiple.length>1){const entries=allocationEntries(spellAllocations,spell+':'+p.id,multiple);nestedValues[p.id]=entries;if(!validAllocation(entries,counts[p.id]||0))invalid=true;}
 }
 if(a.spell_specs)params={...params,parameters:{...(params.parameters as any||{}),spell_parameters:JSON.stringify(nestedValues)}};

 return <div className="feature-action"><button disabled={disabled} title={a.unavailable_reason||a.description} onClick={()=>needsInput?setExpanded(!expanded):onUse(a.id)}>{a.enabled!==null&&a.enabled!==undefined?(a.enabled?"关闭":"开启"):""}{a.name} · {a.cost_name}{a.remaining!==null&&a.remaining!==undefined&&` · 剩余 ${a.remaining}/${a.maximum}`}</button><small>{a.description}{a.unavailable_reason&&' · '+a.unavailable_reason}</small>
 {expanded&&<div className="ability-parameters">
 {extra.map(p=><label key={p.id}>{p.label}{p.kind==='point'?<select aria-label={`${a.name}${p.label}`} value={fields[p.id]||''} onChange={e=>setFields({...fields,[p.id]:e.target.value})}><option value="">请选择合法落点</option>{(p.points||[]).map(o=><option key={JSON.stringify(o.position)} value={JSON.stringify(o.position)}>{o.label}</option>)}</select>:p.kind==='text'&&p.options===undefined?<input aria-label={`${a.name}${p.label}`} value={fields[p.id]||''} onChange={e=>setFields({...fields,[p.id]:e.target.value})}/>:['integer','number'].includes(p.kind)?<input aria-label={`${a.name}${p.label}`} type="number" step={p.kind==='number'?'any':1} min={p.minimum} max={p.maximum} value={fields[p.id]??fallback(p)} onChange={e=>setFields({...fields,[p.id]:e.target.value})}/>:<select aria-label={`${a.name}${p.label}`} value={fields[p.id]??fallback(p)} onChange={e=>setFields({...fields,[p.id]:e.target.value})}>{p.required===false&&<option value="">不指定</option>}{(p.options||[]).map(o=><option key={o} value={o}>{p.option_labels?.[o]||({creature:'生物',object:'物件',move:'移动',take:'取回微型物件',give:'送出微型物件',open:'打开',close:'关闭',pour:'倾倒容器',prone:'倒地',ritual:'一小时仪式',short:'作为短休的一部分',main_hand:'主手',off_hand:'副手'} as Record<string,string>)[o]||o}</option>)}</select>}</label>)}
 {a.target==='optional'&&<label>生物目标（选择物件时可留空）<select aria-label={`${a.name}可选目标`} value={legalIds.has(target)?target:''} onChange={e=>setTarget(e.target.value)}><option value="">不指定生物</option>{legalTargets.map(t=><option key={t.id} value={t.id}>{t.name} · {t.hp}/{t.max_hp} HP</option>)}</select></label>}
 {['single','single_other','ally'].includes(a.target||'')&&<label>能力目标<select aria-label={`${a.name}目标`} value={selected} onChange={e=>setTarget(e.target.value)}>{legalTargets.map(t=><option key={t.id} value={t.id}>{t.name} · {t.hp}/{t.max_hp} HP</option>)}</select></label>}
 {['multiple','optional_multiple'].includes(a.target||'')&&legalTargets.map(t=><label key={t.id}><input type="checkbox" checked={multiple.includes(t.id)} onChange={e=>setChosen(e.target.checked?[...multiple,t.id]:multiple.filter(id=>id!==t.id))}/>{t.name} · {t.hp}/{t.max_hp} HP</label>)}
 {multiple.length>1&&nested.filter(p=>p.kind==='allocation').map(p=><SpellAllocation key={spell+':'+p.id} parameter={{...p,id:spell+':'+p.id}} targets={legalTargets.filter(t=>multiple.includes(t.id))} total={counts[p.id]||0} values={spellAllocations} onChange={setSpellAllocations}/>)}
 {a.target==='allocation'&&<><p>分配治疗：{allocationTotal}/{a.allocation_max}</p>{legalTargets.map(t=><label key={t.id}>{t.name} · {t.hp}/{t.max_hp} HP<input aria-label={`${t.name}治疗量`} type="number" min="0" max={Math.floor(t.max_hp/2)-t.hp} value={amounts[t.id]||0} onChange={e=>setAmounts({...amounts,[t.id]:Math.max(0,Math.min(Math.floor(t.max_hp/2)-t.hp,Math.floor(Number(e.target.value)||0)))})}/></label>)}</>}
 {a.target==='slot'&&<label>消耗法术位<select aria-label="消耗法术位" value={selectedSlot} onChange={e=>setSlot(e.target.value)}>{slotOptions.map(([r,s])=><option key={r} value={r}>{r}环 · 剩余{s.remaining}/{s.max}</option>)}</select></label>}
 {a.target==='slots'&&<><p>恢复总环阶：{restoreTotal}/{a.recovery_max}</p>{Object.entries(a.slots||{}).filter(([r,s])=>Number(r)<=5&&s.remaining<s.max).map(([r,s])=><label key={r}>{r}环 · 可恢复{s.max-s.remaining}个<input aria-label={`恢复${r}环法术位数量`} type="number" min="0" max={s.max-s.remaining} value={restores[r]||0} onChange={e=>setRestores({...restores,[r]:Math.max(0,Math.min(s.max-s.remaining,Math.floor(Number(e.target.value)||0)))})}/></label>)}</>}
 <button disabled={disabled||invalid} onClick={()=>onUse(a.id,params)}>确认使用{a.name}</button><button onClick={()=>setExpanded(false)}>收起</button>
 </div>}
 </div>
}
