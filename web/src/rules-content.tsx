import React,{useEffect,useState} from 'react';
import {requestId} from './request-id';
import './rules-content.css';
const CLASS_NAMES:Record<string,string>={barbarian:'野蛮人',bard:'吟游诗人',cleric:'牧师',druid:'德鲁伊',fighter:'战士',monk:'武僧',paladin:'圣武士',ranger:'游侠',rogue:'游荡者',sorcerer:'术士',warlock:'邪术师',wizard:'法师'};
const kinds:Record<string,string>={subclass:'子职',feat:'专长',feature:'职业特性',spell:'法术',gear:'装备与用品',magic_item:'魔法物品'};
async function api(path:string,body?:any){const r=await fetch('/api'+path,body===undefined?undefined:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});const d=await r.json();if(!r.ok)throw Error(d.detail||'规则请求失败');return d}
export function RuleText({entryId,onClose}:{entryId:string;onClose?:()=>void}){
 const [item,setItem]=useState<any>(null),[error,setError]=useState(''),[active,setActive]=useState(entryId);
 useEffect(()=>setActive(entryId),[entryId]);
 useEffect(()=>{let live=true;setItem(null);setError('');api('/dnd/content/'+encodeURIComponent(active)).then(d=>{if(live)setItem(d)}).catch(e=>{if(live)setError(e.message)});return()=>{live=false}},[active]);
 const sourceUrl=item?.source?.url||item?.source_refs?.find((s:any)=>s.url)?.url;
 const sourceLink=typeof sourceUrl==='string'&&sourceUrl.startsWith('https://5e.kiwee.top/')?sourceUrl:null;
 const spellFilter=(value:any):string=>typeof value==='string'?value.split('|')[0]:value.all?`可选列表：${value.all.split('|').map((p:string)=>p.startsWith('class=')?'职业 '+p.slice(6):p.startsWith('level=')?p.slice(6)+'环':p).join('，')}`:value.choose?`从符合条件的法术中选择：${typeof value.choose==='string'?value.choose:JSON.stringify(value.choose)}`:'附条件的法术选项，详见来源';
 return <section className="source-rule-text" aria-label="规则条目资料">
 {active!==entryId&&<button onClick={()=>setActive(entryId)}>返回原条目</button>}{onClose&&<button onClick={onClose}>关闭原文</button>}
 {error&&<p role="alert">{error}</p>}{item?<><h3>{item.name}</h3>
 <p className="rule-note">来源：{item.source.file}{item.source.pages?' · 规则书页 '+item.source.pages.join(', '):' · 第'+item.source.locator?.start_line+'行起'}</p>
 {sourceLink&&<a href={sourceLink} target="_blank" rel="noreferrer">打开来源网页完整说明 ↗</a>}
 <pre>{item.text}</pre>
 {!!item.related_entry_summaries?.length&&<details open><summary>关联特性与选项（{item.related_entry_summaries.length}）</summary><div className="rule-content-list">{item.related_entry_summaries.map((e:any)=><button key={e.id} onClick={()=>setActive(e.id)}>{e.level?e.level+'级 · ':''}{e.name}</button>)}</div></details>}
 {!!item.rule_facts?.tables?.length&&<details><summary>规则数值与法术表</summary>{item.rule_facts.tables.map((t:any,i:number)=><div key={i} className="rule-fact-table"><table><thead><tr>{t.labels.map((v:string,j:number)=><th key={j}>{v}</th>)}</tr></thead><tbody>{t.rows.map((row:string[],j:number)=><tr key={j}>{row.map((v,k)=><td key={k}>{v}</td>)}</tr>)}</tbody></table></div>)}</details>}
 {item.caster_progression&&<p>施法成长资料：{({'1/3':'三分之一施法者','1/2':'半施法者',full:'全施法者'} as any)[item.caster_progression]||item.caster_progression}</p>}
 {!!item.additional_spells?.length&&<details><summary>关联法术</summary>{item.additional_spells.flatMap((group:any,i:number)=>Object.entries(group).filter(([k])=>['prepared','expanded','known','innate'].includes(k)).flatMap(([kind,levels]:any)=>Object.entries(levels).map(([level,values]:any)=><p key={i+kind+level}>{({prepared:'始终准备',expanded:'扩展列表',known:'已知法术',innate:'额外施法'} as any)[kind]} · {level}级：{(Array.isArray(values)?values:[values]).map(spellFilter).join('、')}</p>)))}</details>}
 {!!item.optional_progression?.length&&<details><summary>可选能力数量进度</summary>{item.optional_progression.map((p:any,i:number)=><p key={i}>{p.name}：{Object.entries(p.progression||{}).map(([level,count])=>`${level}级 ${count}项`).join('；')}</p>)}</details>}
 </>:!error&&<p>正在读取资料…</p>}</section>
}
export function RulesLibrary(){
 const [kind,setKind]=useState('subclass'),[query,setQuery]=useState(''),[offset,setOffset]=useState(0),[data,setData]=useState<any>(null),[selected,setSelected]=useState(''),[error,setError]=useState('');
 useEffect(()=>{let live=true;setError('');api('/dnd/content?'+new URLSearchParams({kind,q:query,offset:String(offset)})).then(d=>{if(live)setData(d)}).catch(e=>{if(live)setError(e.message)});return()=>{live=false}},[kind,query,offset]);
 return <section className="rules-content-library"><h3>2024 规则内容目录</h3><div className="rule-content-filters"><select aria-label="规则内容分类" value={kind} onChange={e=>{setKind(e.target.value);setOffset(0);setSelected('')}}>{Object.entries(kinds).map(([id,name])=><option key={id} value={id}>{name}</option>)}</select><input aria-label="搜索内容目录" placeholder="中文名或英文原名" value={query} onChange={e=>{setQuery(e.target.value);setOffset(0)}}/></div>{error&&<p role="alert">{error}</p>}
 {data&&<><p>共 {data.total} 项 · 已接入的源文条目</p><div className="rule-content-list">{(data.items||[]).map((item:any)=><button key={item.id} onClick={()=>setSelected(item.id)}><strong>{item.name}</strong><small>{item.class_id?CLASS_NAMES[item.class_id]||item.class_id:''}{item.level!==undefined?' · '+(item.kind==='spell'?(item.level?item.level+'环':'戏法'):item.level+'级'):''}</small></button>)}</div><div className="rule-content-filters"><button disabled={!offset} onClick={()=>setOffset(Math.max(0,offset-50))}>上一页</button><button disabled={offset+50>=data.total} onClick={()=>setOffset(offset+50)}>下一页</button></div><details><summary>来源范围与缺失清单</summary>{data.report?.missing?.map((n:string)=><p key={n}>{n}</p>)}{data.report?.notes?.map((n:string)=><p key={n}>{n}</p>)}</details></>}
 {selected&&<RuleText entryId={selected} onClose={()=>setSelected('')}/>}</section>
}
export function RuleChoices({room,character:c,onChange}:{room:any;character:any;onChange:()=>Promise<unknown>}){
 const [busy,setBusy]=useState(false),[error,setError]=useState(''),[options,setOptions]=useState<any[]>([]),[selected,setSelected]=useState(''),[boosts,setBoosts]=useState<Record<string,number>>({}),[detail,setDetail]=useState('');
 const state=c.rules_content,req=state?.requirements?.[0];
 const serverOptions=req?.kind==='feat'?state?.choice_entries:null;
 const visibleOptions=serverOptions??options;
 const canEdit=c.can_confirm_level||(room.is_host&&!c.owner);
 useEffect(()=>{let live=true;setSelected('');setBoosts({});setOptions([]);if(!req||!['feat','subclass'].includes(req.kind))return;
  if(serverOptions)return;
  (async()=>{const params=new URLSearchParams({kind:req.kind,...(req.kind==='subclass'?{class_id:c.dnd.class_id}:{})});const first=await api('/dnd/content?'+params);let items=first.items;if(first.total>50){params.set('offset','50');items=items.concat((await api('/dnd/content?'+params)).items)}
   items=items.filter((e:any)=>(req.kind==='subclass'||((req.category!=='fighting'||e.category==='fighting')&&e.minimum_level<=req.level))&&(e.repeatable||!Object.values(state.selections||{}).some((v:any)=>v.entry_id===e.id)));if(live){setOptions(items);setSelected(items[0]?.id||'')}})().catch(e=>{if(live)setError(e.message)});return()=>{live=false}
 },[c.id,req?.id,state?.enabled,!!serverOptions]);
 async function run(command:any){setBusy(true);setError('');try{await api('/rooms/'+room.id+'/dnd/command',{request_id:requestId(),command:{actor_id:c.id,...command}});await onChange()}catch(e){setError((e as Error).message)}finally{setBusy(false)}}
 const current=visibleOptions.find((option:any)=>option.id===selected)||visibleOptions[0],entryId=current?.id||'';
 const labels:Record<string,string>={str:'力量',dex:'敏捷',con:'体质',int:'智力',wis:'感知',cha:'魅力'};
 const [featChoices,setFeatChoices]=useState<string[]>([]);
 useEffect(()=>{setFeatChoices([]);setBoosts({})},[entryId,req?.id]);
 const featOptions=state?.feat_choices?.[entryId];
 const locked=busy||room.busy||room.paused||room.combat?.active;
 const backgroundConfig=req?.kind==='background_feat'&&state.feat_choices?.[req.entry_id];
 const backgroundList=req?.entry_id==='feat:magic-initiate'?state.background_magic:undefined;
 const boostTotal=Object.values(boosts).reduce((sum,points)=>sum+points,0);
 return <section className="rule-choice-panel"><h3>子职、专长与职业特性</h3>{!state?.enabled?<><p>补全当前等级的子职、战斗风格与专长；保留等级、经验和资产。</p>{canEdit&&<button disabled={busy||room.busy||room.combat?.active} onClick={()=>run({op:'enable_detailed_rules'})}>补全详细规则选择</button>}</>:<>
 {req?.kind==='eldritch_spellcasting'?<p>请在下方完成本级奥法骑士法术选择。</p>:req?.kind==='battle_master'?<p>请在下方补全战技与战争学徒选择。</p>:req?.kind==='weapon_mastery'?<p>{state.mastery_training?.initial ? "请在下方选满并保存武器精通，再确认一级角色卡。" : "请在下方补齐武器精通选择后确认升级。"}</p>:req?.kind==='executor_choice'?<ExecutorChoice key={req.id} req={req} disabled={!canEdit||locked} onSave={selections=>run({op:'select_executor_choice',definition_id:req.definition_id,selections})}/>:req?.kind==='class_training'?<FeatRetraining key={req.id} config={{groups:req.groups}} choice={{name:req.label}} disabled={!canEdit||locked} legend="职业成长选项" onSave={choices=>run({op:'select_class_training',choice_id:req.id,choices})}/>:backgroundConfig?<FeatRetraining key={req.id} config={{...backgroundConfig,fixedList:backgroundList}} choice={{name:req.label}} disabled={!canEdit||locked} onSave={values=>run({op:'select_feat_choices',choice_id:req.id,feat_choices:values})}/>:req?<><h4>{req.label}</h4><select aria-label={'选择'+req.label} disabled={!canEdit||locked} value={entryId} onChange={e=>{setSelected(e.target.value);setBoosts({});setFeatChoices([])}}>{visibleOptions.map((entry:any)=><option key={entry.id} value={entry.id}>{entry.name}</option>)}</select>{entryId&&<button onClick={()=>setDetail(entryId)}>查看选择资料</button>}
 {current?.ability_points>0&&<fieldset disabled={!canEdit||locked}><legend>分配 {current.ability_points} 点属性提升（已选 {boostTotal}）</legend>{(current.ability_choices.length?current.ability_choices:Object.keys(labels)).map((key:string)=>{
  const max=Math.min(current.ability_points,(current.category==='epic'?30:20)-(c.dnd.abilities?.[key]??0));
  return <label key={key}>{labels[key]}<input aria-label={labels[key]+'提升'} type="number" min={0} max={max} value={boosts[key]||0} onChange={e=>setBoosts({...boosts,[key]:Math.max(0,Math.min(max,Math.trunc(+e.target.value)))})}/></label>
 })}</fieldset>}
 {featOptions&&<FeatOptions config={featOptions} value={featChoices} onChange={setFeatChoices} disabled={!canEdit||locked}/>}
 {canEdit?<button className="primary" disabled={locked||!entryId||boostTotal!==(current?.ability_points??0)||(featOptions&&!featComplete(featOptions,featChoices))} onClick={()=>run({op:'select_rule_choice',choice_id:req.id,entry_id:entryId,...(featOptions?{feat_choices:featChoices}:{}),ability_boosts:Object.fromEntries(Object.entries(boosts).filter(([,v])=>v>0))})}>保存此项选择</button>:<p>等待绑定账号或无主AI队友的主持者选择。</p>}</>:<p>当前等级的基础成长选择已完成。</p>}
 {state.eldritch_spellcasting&&canEdit&&<KnightSpellTraining key={c.id+":"+state.eldritch_spellcasting.level+":"+state.eldritch_spellcasting.completed+":"+state.eldritch_spellcasting.prepared.join(",")} value={state.eldritch_spellcasting} disabled={busy||room.busy||room.combat?.active} onSave={values=>run({op:"select_eldritch_knight_training",...values})}/>}
 {state.battle_master&&canEdit&&<BattleMasterTraining key={c.id+":"+state.battle_master.limit+":"+state.battle_master.known.join(",")+":"+!!state.battle_master.student} value={state.battle_master} disabled={busy||room.busy||room.combat?.active} onSave={values=>run({op:"select_battle_master_training",...values})}/>}
 {state.mastery_training&&canEdit&&<MasteryTraining key={c.id+":"+state.mastery_training.limit+":"+state.mastery_training.can_replace+":"+state.mastery_training.initial+":"+state.mastery_training.selected.join(",")} value={state.mastery_training} disabled={locked} onSave={masteries=>run({op:"select_weapon_masteries",masteries})}/>}
 {state.style_retraining&&canEdit&&<StyleRetraining key={c.id+":"+state.style_retraining.level} value={state.style_retraining} disabled={busy||room.busy||room.combat?.active} onSave={entry_id=>run({op:"replace_fighting_style",entry_id})}/>}
 {canEdit&&Object.entries(state.selections||{}).map(([key,choice]:any)=>{
  const config=state.feat_choices?.[choice.entry_id];
  const canReplaceSpell=choice.entry_id==='feat:magic-initiate'&&c.dnd.level>(choice.feat_spell_level??choice.level)
    ||choice.entry_id==='feat:ritual-caster'&&config?.spell_groups?.spells?.[0]?.count>choice.feat_choices?.length;
  if(!config||choice.feat_choices?.length&&!canReplaceSpell&&!state.feat_retraining?.includes(choice.entry_id))return null;
  return <FeatRetraining key={key+":"+choice.feat_choices?.join(",")} config={{...config,...(key==='background-magic-initiate'?{fixedList:state.background_magic}:{})}} choice={choice} disabled={locked} onSave={values=>run({op:'select_feat_choices',choice_id:key,feat_choices:values})}/>;
 })}
 {canEdit&&Object.values(state.selections||{}).some((choice:any)=>choice.entry_id==='feat:poisoner')&&
  <button disabled={busy||room.busy||room.combat?.active} onClick={()=>run({op:'craft_feat_poison'})}>制作毒药（50 金币）</button>}
 {canEdit&&Object.values(state.selections||{}).some((choice:any)=>choice.entry_id==='feat:chef')&&
  <button disabled={busy||room.busy||room.combat?.active} onClick={()=>run({op:'cook_feat_treats'})}>制作应急零嘴（1 小时）</button>}
 <div className="rule-content-list">{Object.entries(state.selections||{}).map(([key,v]:any)=><button key={key} onClick={()=>setDetail(v.entry_id)}>{v.name}</button>)}</div>
 <details><summary>当前等级已获得的职业特性（{state.features?.length||0}）</summary>{state.features?.map((e:any)=><button key={e.id} onClick={()=>setDetail(e.id)}>{e.level}级 · {e.name}</button>)}</details>
 </>}{error&&<p role="alert">{error}</p>}{detail&&<RuleText entryId={detail} onClose={()=>setDetail('')}/>}</section>
}

type OptionGroup={count:number;options:Record<string,string>;label?:string;include_previous?:boolean};
type FeatOptionsConfig={options?:Record<string,string>;count?:number;groups?:OptionGroup[];spell_groups?:Record<string,OptionGroup[]>;fixedList?:string};
function featSlots(config:FeatOptionsConfig,value:string[]){
 const lists=config.spell_groups;
 const magic=!!lists&&!lists.spells;
 const cls=config.fixedList||value[0]||'';
 const groups=lists?(lists.spells||lists[cls]||[]):config.groups||[{count:config.count||0,options:config.options||{}}];
 return {magic,cls,slots:groups.flatMap(group=>Array.from({length:group.count},()=>group))};
}
function featComplete(config:FeatOptionsConfig,value:string[]){
 const {magic,cls,slots}=featSlots(config,value);
 return (!magic||!!cls&&!!value[1]&&slots.length>0)&&value.length===slots.length+(magic?2:0)&&slots.every((group,slot)=>{
  const selected=value[slot+(magic?2:0)];
  return !!group.options[selected]||!!group.include_previous&&!!selected&&selected===value[slot-1];
 });
}
function FeatOptions({config,value,onChange,disabled,legend="专长选项"}:{config:FeatOptionsConfig;value:string[];onChange:(values:string[])=>void;disabled:boolean;legend?:string}){
 const {magic,cls,slots}=featSlots(config,value);
 return <fieldset disabled={disabled}><legend>{legend}</legend>
 {magic&&<><label>法术列表<select value={cls} disabled={!!config.fixedList} onChange={event=>onChange([event.target.value,''])}>
 <option value="">请选择</option>{Object.entries({cleric:'牧师',druid:'德鲁伊',wizard:'法师'}).filter(([key])=>config.spell_groups?.[key]||key===cls).map(([key,label])=><option key={key} value={key}>{label}</option>)}</select></label>
 <label>施法属性<select value={value[1]||''} onChange={event=>onChange([cls,event.target.value,...value.slice(2)])}>
 <option value="">请选择</option>{Object.entries({int:'智力',wis:'感知',cha:'魅力'}).map(([key,label])=><option key={key} value={key}>{label}</option>)}</select></label></>}
 {slots.map((group,slot)=>{
  const index=slot+(magic?2:0),previous=value[index-1];
  const options=group.include_previous&&previous?{...group.options,[previous]:slots[slot-1].options[previous]}:group.options;
  const label=group.label||`${legend} ${slot+1}`;
  return <label key={slot}>{label}<select aria-label={label} value={options[value[index]]?value[index]:""} onChange={event=>{
   const next=Array.from({length:Math.max(value.length,index+1)},(_,position)=>value[position]||'');
   next[index]=event.target.value;
   if(slots[slot+1]?.include_previous&&!slots[slot+1].options[next[index+1]])next[index+1]='';
   onChange(next);
  }}><option value="">请选择</option>{Object.entries(options).filter(([key])=>group.include_previous||slots[slot+1]?.include_previous||!value.includes(key)||value[index]===key).map(([key,name])=><option key={key} value={key}>{name}</option>)}</select></label>
 })}
 </fieldset>;
}

function FeatRetraining({config,choice,disabled,onSave,legend="专长选项"}:{config:FeatOptionsConfig;choice:{name:string;feat_choices?:string[]};disabled:boolean;onSave:(values:string[])=>void;legend?:string}){
 const [values,setValues]=useState(choice.feat_choices||(config.fixedList?[config.fixedList,'']:[]));
 return <section><h4>{choice.name}</h4><FeatOptions config={config} value={values} onChange={setValues} disabled={disabled} legend={legend}/>
 <button
  type="button"
  className="primary"
  disabled={disabled||!featComplete(config,values)||JSON.stringify(values)===JSON.stringify(choice.feat_choices)}
  onClick={()=>onSave(values)}
 >保存{legend}</button></section>;
}

export function SpellAcquisition({room,character:c,onChange}:{room:any;character:any;onChange:()=>Promise<unknown>}){
 const [data,setData]=useState<any>(null),[selected,setSelected]=useState(''),[reason,setReason]=useState(''),[error,setError]=useState(''),[busy,setBusy]=useState(false),[detail,setDetail]=useState('');
 useEffect(()=>{let live=true;api('/dnd/catalog').then(d=>{if(live)setData(d)}).catch(e=>{if(live)setError(e.message)});return()=>{live=false}},[]);
 const rank=Math.max(0,...Object.keys(c.dnd.slots||{}).map(Number));
 const options=(data?.spells||[]).filter((s:any)=>s.level<=rank&&(!s.classes_verified||s.classes?.includes(c.dnd.class_id))&&!(c.dnd.prepared||[]).includes(s.id)&&!(c.dnd.known_spells||[]).includes(s.id));
 const spell=options.find((s:any)=>s.id===selected)||options[0];
 if(c.dnd.class_id==='fighter'&&c.dnd.subclass==='eldritch-knight')return <p className="rule-note">奥法骑士的法术在“子职、专长与职业特性”中选择。每次战士升级可替换一道戏法与一道准备法术；长休恢复法术位。</p>;
 return <section className="rule-choice-panel"><h3>登记已学法术</h3><select aria-label="新增法术" value={spell?.id||''} onChange={e=>setSelected(e.target.value)}>{options.map((s:any)=><option key={s.id} value={s.id}>{s.level?s.level+'环':'戏法'} · {s.name_zh||s.name}</option>)}</select>{spell?.rules_id&&<button onClick={()=>setDetail(spell.rules_id)}>查看法术完整原文</button>}{room.is_host&&spell&&<><textarea aria-label="法术获得与核验理由" value={reason} onChange={e=>setReason(e.target.value)} placeholder="记录法术获得来源，并核对职业列表与材料要求"/><button disabled={busy||room.busy||room.paused||room.combat?.active||room.phase==="battle"||room.table_rest?.vote||room.story_power||reason.trim().length<5} onClick={async()=>{setBusy(true);setError('');try{await api('/rooms/'+room.id+'/dnd/command',{request_id:requestId(),command:{op:'approve_spell',actor_id:c.id,spell_id:spell.id,reason}});setReason('');await onChange()}catch(e){setError((e as Error).message)}finally{setBusy(false)}}}>{room.table_rest ? "核验并登记" : "核验并加入准备"}</button></>}{error&&<p role="alert">{error}</p>}{detail&&<RuleText entryId={detail} onClose={()=>setDetail('')}/>}</section>
}

export function KnightSpellTraining({value,disabled,onSave}:{value:any;disabled:boolean;onSave:(v:any)=>unknown}){
 const [cantrips,setCantrips]=useState<string[]>(value.cantrips),[spells,setSpells]=useState<string[]>(value.prepared),[query,setQuery]=useState('');
 const removed=(old:string[],selected:string[])=>old.filter(k=>!selected.includes(k)).length;
 const valid=cantrips.length===value.cantrip_limit&&spells.length===value.prepared_limit&&(!value.can_replace||(removed(value.cantrips,cantrips)<=1&&removed(value.prepared,spells)<=1));
 const locked=disabled||value.completed;
 return <fieldset><legend>奥法骑士：{value.level}级法术</legend><p>智力施法，使用法师法术表。戏法 {cantrips.length}/{value.cantrip_limit}；准备法术 {spells.length}/{value.prepared_limit}。每次战士升级最多替换各一道，长休不更换法术。</p>
 {value.completed?<p>本级选择已完成，下次战士升级时可调整。</p>:<input aria-label="搜索奥法骑士法术" placeholder="搜索法术" value={query} onChange={e=>setQuery(e.target.value)}/>}
 {[0,1].map(group=><fieldset key={group}><legend>{group===0?'戏法':'准备法术'}</legend>{value.options.filter((o:any)=>(o.level===0)===(group===0)&&(!query||o.name.includes(query)||o.id.includes(query))).map((o:any)=>{
 const selected=group===0?cantrips:spells,set=group===0?setCantrips:setSpells,limit=group===0?value.cantrip_limit:value.prepared_limit;
 return <label key={o.id}><input type="checkbox" aria-label={'习得'+o.name} checked={selected.includes(o.id)} disabled={locked||(!selected.includes(o.id)&&selected.length>=limit)} onChange={e=>set(e.target.checked?[...selected,o.id]:selected.filter(k=>k!==o.id))}/>{o.level?o.level+'环 · ':''}{o.name}</label>
 })}</fieldset>)}
 {!value.completed&&<button disabled={disabled||!valid} onClick={()=>onSave({cantrips,spells})}>保存奥法骑士法术选择</button>}</fieldset>
}

function ExecutorChoice({req,disabled,onSave}:{req:any;disabled:boolean;onSave:(selections:any[])=>unknown}){
 const [values,setValues]=useState<Record<string,string>>({});
 const rows=req.parameters||[];
 const selected=(p:any)=>values[p.id]??p.available_options?.[0]?.value??'';
 return <fieldset><legend>{req.label}</legend>{rows.map((p:any)=><label key={p.id}>{p.label}<select aria-label={p.label} disabled={disabled} value={selected(p)} onChange={e=>setValues({...values,[p.id]:e.target.value})}>{(p.available_options||[]).map((o:any)=><option key={o.value} value={o.value}>{o.label}</option>)}</select></label>)}<button disabled={disabled||rows.some((p:any)=>!selected(p))} onClick={()=>onSave(rows.map((p:any)=>({id:p.id,value:{kind:p.kind,value:selected(p)}})))}>保存能力选择</button></fieldset>;
}

function StyleRetraining({value,disabled,onSave}:{value:any;disabled:boolean;onSave:(id:string)=>unknown}){const [selected,setSelected]=useState("");const id=value.options.some((o:any)=>o.id===selected)?selected:value.options[0]?.id||"";return <fieldset><legend>战士升级：可更换一次战斗风格</legend><p>当前：{value.current}。也可以保留原风格并直接确认升级。</p><select aria-label="更换战斗风格" value={id} disabled={disabled} onChange={e=>setSelected(e.target.value)}>{value.options.map((o:any)=><option key={o.id} value={o.id}>{o.name}</option>)}</select><button disabled={disabled||!id} onClick={()=>onSave(id)}>更换战斗风格</button></fieldset>};

type MasteryOptions = {
  limit: number;
  selected: string[];
  missing: number;
  initial?: boolean;
  can_replace: boolean;
  options: { id: string; name: string; mastery: string }[];
};

function MasteryTraining({ value, disabled, onSave }: {
  value: MasteryOptions;
  disabled: boolean;
  onSave: (ids: string[]) => unknown;
}) {
  const [selected, setSelected] = useState(value.selected);
  const replaceable = value.initial || value.can_replace;
  const changed = selected.some(id => !value.selected.includes(id));
  const names: Record<string, string> = {
    push: '推离', sap: '削弱', slow: '缓速', nick: '迅击',
    cleave: '顺劈', graze: '擦伤', topple: '倒地', vex: '侵扰',
  };

  return <fieldset disabled={disabled}>
    <legend>武器精通（{selected.length}/{value.limit}）</legend>
    <p>{value.initial
      ? '可调整预选武器，选满后保存。'
      : value.can_replace
        ? '本次长休后可更换一种已选武器精通。'
        : value.missing
          ? `还可补选 ${value.missing} 种武器精通。更换已选种类需先完成长休。`
          : '精通已选满。更换已选种类需先完成长休。'}</p>
    {value.options.map(option => <label key={option.id}>
      <input
        type="checkbox"
        aria-label={'精通' + option.name}
        checked={selected.includes(option.id)}
        disabled={!replaceable && (!value.missing || value.selected.includes(option.id))}
        onChange={event => {
          const checked = event.target.checked;
          setSelected(previous => checked
            ? [...previous, option.id]
            : previous.filter(id => id !== option.id));
        }}
      />
      {option.name} · {names[option.mastery] || option.mastery}
    </label>)}
    <button type="button" className="primary" disabled={selected.length !== value.limit || !changed} onClick={() => onSave(selected)}>
      保存武器精通
    </button>
  </fieldset>;
}

function BattleMasterTraining({value,disabled,onSave}:{value:any;disabled:boolean;onSave:(v:any)=>unknown}){
 const [chosen,setChosen]=useState<string[]>(value.known),[skill,setSkill]=useState(value.student?.skill||value.student_skills[0]?.id||''),[tool,setTool]=useState(value.student?.tool||value.tools[0]?.id||'');
 return <fieldset><legend>战斗大师：战技（{chosen.length}/{value.limit}）</legend><p>3／7／10／15级掌握3／5／7／9项战技，每次新增时可额外替换一项。每次攻击最多应用一项战技。</p>{value.options.map((o:any)=><label key={o.id}><input aria-label={'习得'+o.name} type="checkbox" disabled={disabled} checked={chosen.includes(o.id)} onChange={e=>setChosen(e.target.checked?[...chosen,o.id]:chosen.filter(k=>k!==o.id))}/>{o.name}</label>)}{value.student&&<p>战争学徒：{value.student.skill_name}熟练、{value.student.tool_name}熟练。</p>}{!value.student&&<><label>战争学徒：战士技能<select value={skill} disabled={disabled} onChange={e=>setSkill(e.target.value)}>{value.student_skills.map((o:any)=><option key={o.id} value={o.id}>{o.name}</option>)}</select></label><label>战争学徒：工匠工具<select value={tool} disabled={disabled} onChange={e=>setTool(e.target.value)}>{value.tools.map((o:any)=><option key={o.id} value={o.id}>{o.name}</option>)}</select></label></>}<button disabled={disabled||chosen.length!==value.limit||(!value.student&&(!skill||!tool))} onClick={()=>onSave({maneuvers:chosen,skill,tool})}>保存战斗大师成长</button></fieldset>
}
