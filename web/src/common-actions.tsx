import React, {useState} from 'react';
export const actionLabels: Record<string,string> = {ft10:'10尺',ft5:'5尺',none:'不推离',push:'推离',sap:'削弱',slow:'缓速',weapon:'武器攻击',light_extra:'轻型武器额外攻击',main_hand:'主手',off_hand:'副手',auto:'自动选择',native:'原有徒手伤害',style:'徒手战斗风格',melee:'近战',ranged:'远程／投掷',unarmed:'徒手打击',grapple:'擒抱',shove:'推撞',on:'使用',off:'不使用',attack:'攻击',check:'技能检定',move:'移动',damage:'受到伤害',spell:'施法',door_open:'开门',door_close:'关门',item:'使用物品',scene:'其他物件交互',perception:'察觉',insight:'洞悉',medicine:'医药',survival:'求生',arcana:'奥秘',history:'历史',investigation:'调查',nature:'自然',religion:'宗教',persuasion:'游说',deception:'欺瞒',intimidation:'威吓',performance:'表演','animal-handling':'驯兽',athletics:'运动',acrobatics:'特技',stealth:'隐匿','sleight-of-hand':'巧手',blinded:'目盲',deafened:'耳聋',paralyzed:'麻痹',poisoned:'中毒'};
export function CommonActions({options,disabled,onUse}:{options:any[];disabled:boolean;onUse:(action:string,values:any)=>unknown}) {
 const [opened,setOpened] = useState('');
 return <section aria-label="通用动作">{options.map(o=><React.Fragment key={o.id}>
  <button disabled={disabled||!o.available} title={o.description} onClick={()=>o.parameters?.length?setOpened(opened===o.id?'':o.id):onUse(o.id,{})}>{o.name}</button>
  {opened===o.id&&<ActionForm key={o.actor_id+':'+o.id} option={o} disabled={disabled||!o.available} onUse={values=>onUse(o.id,values)} onClose={()=>setOpened('')}/>}
 </React.Fragment>)}</section>;
}
function ActionForm({option:o,disabled,onUse,onClose}:{option:any;disabled:boolean;onUse:(values:any)=>unknown;onClose:()=>void}) {
 const [fields,setFields] = useState<Record<string,string>>({});
 const get = (id:string):string => {
  if(id==='attack_kind'&&o.attack_modes&&!o.attack_modes.includes(fields[id]))return o.attack_modes[0]||'';
  if(fields[id]!==undefined){const offered=id==='object_id'?(get('mode')==='item'?o.items:o.objects):id==='weapon'?o.weapons:null;if(offered){if(offered.some((x:any)=>x.id===fields[id]))return fields[id];}else if(id!=='spell'||o.spells?.[fields[id]])return fields[id];}
  const p=o.parameters.find((x:any)=>x.id===id);
  if(!p)return '';
  if(p.kind==='actor'){if(!p.required)return '';const relation=(o.id==='help'&&get('mode')==='check')?'ally':'enemy';return o.targets?.find((t:any)=>t.id!==o.actor_id&&t.relation===relation)?.id||o.targets?.find((t:any)=>t.id!==o.actor_id)?.id||o.targets?.[0]?.id||'';}
  if(['hand','mastery_choice'].includes(p.id))return '';
  if(p.kind==='option')return p.options?.[0]||'';
  if(id==='weapon')return o.weapons?.[0]?.id||'';
  if(id==='spell')return Object.keys(o.spells||{})[0]||'';
  if(id==='object_id')return (get('mode')==='item'?o.items:o.objects)?.[0]?.id||'';
  if(id==='slot')return String(o.spells?.[get('spell')]?.level||0);
  return p.kind==='integer'?'0':'';
 };
 const spellInfo=o.spells?.[get('spell')];
 const extra=spellInfo?.parameters||[];
 const spellValue=(p:any)=>fields['spell:'+p.id]??(p.kind==='integer'?String(p.minimum??0):p.options?.[0]||'');
 const visible=(p:any)=>{
  if(o.id==='attack'){if(p.id==='push_distance')return get('mastery')==='on'&&['weapon','light_extra'].includes(get('attack_kind'));if(p.id==='mastery_choice')return get('mastery')==='on'&&['weapon','light_extra'].includes(get('attack_kind'))&&!!o.mastery_replacements?.length;if(p.id==='hand'&&!o.hand_slots)return false;if(['distance','cover','advantage','disadvantage'].includes(p.id))return !o.map_based;if(['weapon','mastery','versatile','hand','attack_mode'].includes(p.id))return ['weapon','light_extra'].includes(get('attack_kind'));if(p.id==='unarmed_damage')return get('attack_kind')==='unarmed';}
  if(p.id==='spell_parameters')return false;
  if(o.id==='help'&&['skill','request'].includes(p.id))return get('mode')==='check';
  if(o.id==='utilize'){
   if(p.id==='object_id')return get('mode')!=='scene';
   if(p.id==='request')return get('mode')==='scene';
   if(p.id==='target')return get('mode')==='item';
  }
  if(o.id==='ready'){
   if(p.id==='weapon')return get('response')==='attack';
   if(['spell','slot'].includes(p.id))return get('response')==='spell';
   if(['x','y'].includes(p.id))return get('response')==='move'||(get('response')==='spell'&&spellInfo?.requires_point);
  }
  return true;
 };
 const rows=o.parameters.filter(visible);
 const required=(p:any)=>p.required||(o.id==='help'&&p.id==='skill')||(o.id==='utilize'&&['object_id','request'].includes(p.id))||(o.id==='ready'&&p.id==='spell');
 const invalid=rows.some((p:any)=>(required(p)&&!get(p.id).trim())||(p.kind==='integer'&&(!Number.isInteger(Number(get(p.id)))||Number(get(p.id))<(p.minimum??0)||Number(get(p.id))>(p.maximum??100000))))||(o.id==='ready'&&get('response')==='spell'&&extra.some((p:any)=>!spellValue(p)));
 const submit=()=>{
  const parameters:Record<string,unknown>={};let target_id='';
  for(const p of rows){const raw=get(p.id);if(p.kind==='actor'){if(raw)target_id=raw;}else if(raw!=='')parameters[p.id]=p.kind==='integer'?Number(raw):raw;}
  if(o.id==='ready'&&get('response')==='spell'&&extra.length)parameters.spell_parameters=JSON.stringify(Object.fromEntries(extra.map((p:any)=>[p.id,p.kind==='integer'?Number(spellValue(p)):spellValue(p)])));
  onUse({...target_id?{target_id}:{},...Object.keys(parameters).length?{parameters}:{}});
 };
 const choices=(p:any):{value:string;label:string}[]|null=>{
  if(p.kind==='actor')return [...(!p.required?[{value:'',label:'场景／无指定生物'}]:[]),...(o.targets||[]).map((t:any)=>({value:t.id,label:t.name}))];
  if(p.kind==='option')return (['hand','mastery_choice'].includes(p.id)?['',...p.options]:p.id==='attack_kind'&&o.attack_modes?o.attack_modes:p.options).map((v:string)=>({value:v,label:v===''?'自动选择':actionLabels[v]||v}));
  if(p.id==='weapon')return (o.weapons||[]).map((w:any)=>({value:w.id,label:w.name}));
  if(p.id==='spell')return Object.entries(o.spells||{}).map(([key,s]:any)=>({value:key,label:s.name}));
  if(p.id==='object_id')return (get('mode')==='item'?o.items||[]:o.objects||[]).map((x:any)=>({value:x.id,label:x.name}));
  return null;
 };
 return <fieldset><legend>{o.name}</legend>
  {o.id==='help'&&<p>协助攻击：选择5英尺内要分散注意力的敌人；下一名友方对其攻击获得优势。</p>}
  {o.id==='ready'&&<p>触发后可选择是否消耗反应。预备法术现在消耗法术位并保持专注；未触发或专注中断不返还。</p>}
  {rows.map((p:any)=>{const opts=choices(p);return <label key={p.id}>{p.label}{opts?<select aria-label={o.name+p.label} value={get(p.id)} onChange={e=>setFields({...fields,[p.id]:e.target.value})}>{opts.map(x=><option key={x.value} value={x.value}>{x.label}</option>)}</select>:<input aria-label={o.name+p.label} type={p.kind==='integer'?'number':'text'} min={p.minimum} max={p.maximum} maxLength={160} value={get(p.id)} onChange={e=>setFields({...fields,[p.id]:e.target.value})}/>}</label>})}
  {o.id==='ready'&&get('response')==='spell'&&extra.map((p:any)=><label key={'spell:'+p.id}>{p.label}{p.options?.length?<select aria-label={o.name+'法术'+p.label} value={spellValue(p)} onChange={e=>setFields({...fields,['spell:'+p.id]:e.target.value})}>{p.options.map((x:string)=><option key={x} value={x}>{actionLabels[x]||x}</option>)}</select>:<input aria-label={o.name+'法术'+p.label} type="number" min={p.minimum} max={p.maximum} value={spellValue(p)} onChange={e=>setFields({...fields,['spell:'+p.id]:e.target.value})}/>}</label>)}
  <button disabled={disabled||invalid} onClick={submit}>确认{o.name}</button><button onClick={onClose}>收起</button>
 </fieldset>;
}
