import React,{act} from 'react';
import {createRoot,Root} from 'react-dom/client';
import {test,expect,vi,beforeEach,afterEach} from 'vitest';
import {RulesLibrary,RuleChoices,RuleText} from '../src/rules-content';
let root:Root,node:HTMLDivElement,commands:any[];
const feat={id:'feat:ability-score-improvement',key:'ability-score-improvement',name:'属性值提升',english_name:'Ability Score Improvement',kind:'feat',category:'general',minimum_level:4,ability_points:2,ability_choices:['str','dex','con','int','wis','cha']};
beforeEach(()=>{(globalThis as any).IS_REACT_ACT_ENVIRONMENT=true;node=document.createElement('div');document.body.append(node);root=createRoot(node);commands=[];
 vi.stubGlobal('fetch',vi.fn(async(url:string,opts?:RequestInit)=>{
  let data:any;
  if(opts?.method==='POST'){commands.push(JSON.parse(opts.body as string));data={ok:true}}
  else if(url.includes('/dnd/content?'))data={items:[feat],total:1,report:{missing:['部分子职缺少本地原文'],notes:[]}};
  else data={...feat,text:'原文 <script>unsafe</script>\n选择一项属性+2或两项+1。',source:{file:'本地玩家手册.md',locator:{start_line:4916}},automation:'reference'};
  return {ok:true,json:async()=>data};
 }));
});
afterEach(async()=>{await act(async()=>root.unmount());node.remove();vi.unstubAllGlobals()});
const render=async(view:React.ReactNode)=>{await act(async()=>root.render(view))};
const button=(text:string)=>[...node.querySelectorAll<HTMLButtonElement>('button')].find(b=>b.textContent?.includes(text))!;
test('library lists full source entries and keeps missing sources visible',async()=>{
 await render(<RulesLibrary/>);expect(node.textContent).toContain('属性值提升');expect(node.textContent).toContain('部分子职缺少本地原文');
 await act(async()=>button('属性值提升').click());expect(node.textContent).toContain('选择一项属性+2');expect(node.querySelector('script')).toBeNull();expect(node.textContent).toContain('本地玩家手册.md');
});
test('growth selection sends the actual entitlement and selected ability boosts',async()=>{
 const c:any={id:'hero',can_confirm_level:true,dnd:{class_id:'fighter'},rules_content:{enabled:true,requirements:[{id:'feat-4',kind:'feat',category:'any',level:4,label:'4级专长'}],selections:{},features:[]}};
 await render(<RuleChoices room={{id:'room',is_host:true}} character={c} onChange={vi.fn(async()=>{})}/>);
 const input=node.querySelector<HTMLInputElement>('[aria-label="力量提升"]')!;
 await act(async()=>{Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value')!.set!.call(input,'2');input.dispatchEvent(new Event('input',{bubbles:true}))});
 await act(async()=>button('保存此项选择').click());
 expect(commands[0].command).toEqual({actor_id:'hero',op:'select_rule_choice',choice_id:'feat-4',entry_id:feat.id,ability_boosts:{str:2}});
});
test('read-only account sees source choices but cannot save another player character',async()=>{
 const c:any={id:'other',owner:'guest',dnd:{class_id:'fighter'},rules_content:{enabled:true,requirements:[{id:'feat-4',kind:'feat',level:4,label:'4级专长'}],selections:{},features:[]}};
 await render(<RuleChoices room={{id:'room',is_host:true}} character={c} onChange={vi.fn(async()=>{})}/>);
 expect(node.querySelector('select')?.disabled).toBe(true);expect(button('保存此项选择')).toBeUndefined();
 expect(node.textContent).toContain('等待绑定账号');
});


test('supplement source links and related features open without claiming automation',async()=>{
 vi.stubGlobal('fetch',vi.fn(async(url:string)=>({ok:true,json:async()=>url.includes('feature%3A')?{id:'feature:animal-speaker',name:'动物交谈',text:'3级特性资料索引',source:{file:'2024规则资料',url:'https://5e.kiwee.top/classes.html#barbarian_xphb',pages:[53]},documentation:'structured_index',automation:'reference'}:{id:'subclass:path-of-the-wild-heart',name:'兽心道途',text:'2024子职资料索引',source:{file:'2024规则资料',url:'https://5e.kiwee.top/classes.html#barbarian_xphb',pages:[53]},documentation:'structured_index',automation:'reference',related_entry_summaries:[{id:'feature:animal-speaker',name:'动物交谈',level:3}]}})));
 await render(<RuleText entryId="subclass:path-of-the-wild-heart"/>);
 expect(node.textContent).not.toMatch(/裁定|尚未接入|部分可执行|结构化资料索引/);
 expect(node.querySelector('a')?.href).toBe('https://5e.kiwee.top/classes.html#barbarian_xphb');
 await act(async()=>button('动物交谈').click());expect(node.textContent).toContain('3级特性资料索引');
 await act(async()=>button('返回原条目').click());expect(node.textContent).toContain('2024子职资料索引');
});
test('executor skill choice uses server eligible options and submits typed selection',async()=>{
 const c:any={id:'hero',can_confirm_level:true,dnd:{class_id:'wizard'},rules_content:{enabled:true,requirements:[{id:'executor:feature.scholar',kind:'executor_choice',definition_id:'feature.scholar',label:'学者',parameters:[{id:'skill',kind:'option',label:'专精技能',available_options:[{value:'arcana',label:'奥秘'},{value:'history',label:'历史'}]}]}],selections:{},features:[]}};
 await render(<RuleChoices room={{id:'room'}} character={c} onChange={vi.fn(async()=>{})}/>);
 expect(node.querySelectorAll('option').length).toBe(2);
 await act(async()=>button('保存能力选择').click());
 expect(commands[0].command).toEqual({actor_id:'hero',op:'select_executor_choice',definition_id:'feature.scholar',selections:[{id:'skill',value:{kind:'option',value:'arcana'}}]});
});
test('fighter level-up offers a controlled style replacement',async()=>{const c:any={id:'hero',can_confirm_level:true,dnd:{class_id:'fighter'},rules_content:{enabled:true,requirements:[],selections:{},features:[],style_retraining:{level:2,current:'防御',options:[{id:'feat:archery',name:'箭术'}]}}};await render(<RuleChoices room={{id:'room',is_host:true}} character={c} onChange={vi.fn(async()=>{})}/>);expect(node.textContent).toContain('保留原风格');await act(async()=>button('更换战斗风格').click());expect(commands[0].command).toEqual({actor_id:'hero',op:'replace_fighting_style',entry_id:'feat:archery'})});
test('fighter mastery growth sends full server entitlement selection',async()=>{
 const c:any={id:'hero',can_confirm_level:true,dnd:{class_id:'fighter'},rules_content:{enabled:true,requirements:[{id:'weapon-masteries',kind:'weapon_mastery',label:'武器精通'}],selections:{},features:[],mastery_training:{limit:2,missing:1,can_replace:false,selected:['longsword'],options:[{id:'longsword',name:'长剑',mastery:'sap'},{id:'dagger',name:'匕首',mastery:'nick'}]}}};
 await render(<RuleChoices room={{id:'room',is_host:true}} character={c} onChange={vi.fn(async()=>{})}/>);
 expect(button('保存武器精通').disabled).toBe(true);
 expect(node.querySelector<HTMLInputElement>('[aria-label="精通长剑"]')!.disabled).toBe(true);
 await act(async()=>node.querySelector<HTMLInputElement>('[aria-label="精通匕首"]')!.click());
 await act(async()=>button('保存武器精通').click());
 expect(commands[0].command).toEqual({actor_id:'hero',op:'select_weapon_masteries',masteries:['longsword','dagger']});
});
test('first-level creation can uncheck the recommended weapon and save other masteries',async()=>{
 const character={
  id:'hero',can_confirm_level:true,dnd:{class_id:'fighter',creation_training:true},
  rules_content:{
   enabled:true,requirements:[{id:'weapon-masteries',kind:'weapon_mastery'}],
   mastery_training:{initial:true,limit:3,missing:2,can_replace:false,selected:['longsword'],options:[
    {id:'longsword',name:'长剑',mastery:'sap'},{id:'dagger',name:'匕首',mastery:'nick'},
    {id:'greatsword',name:'巨剑',mastery:'graze'},{id:'longbow',name:'长弓',mastery:'slow'},
   ]},
  },
 };
 await render(<RuleChoices room={{id:'room'}} character={character} onChange={vi.fn(async()=>{})}/>);
 const toggle=async(name:string)=>await act(async()=>node.querySelector<HTMLInputElement>(`[aria-label="精通${name}"]`)!.click());
 await toggle('长剑');
 expect(node.textContent).toContain('0/3');
 expect(node.textContent).toContain('确认一级角色卡');
 await toggle('匕首');
 await toggle('巨剑');
 expect(button('保存武器精通').disabled).toBe(true);
 await toggle('长弓');
 await act(async()=>button('保存武器精通').click());
 expect(commands[0].command).toEqual({actor_id:'hero',op:'select_weapon_masteries',masteries:['dagger','greatsword','longbow']});
});
test('skill expert can specialize in the newly chosen proficiency',async()=>{
 const c={id:'hero',can_confirm_level:true,dnd:{class_id:'fighter',abilities:{wis:14}},rules_content:{
  enabled:true,requirements:[{id:'feat-4',kind:'feat',level:4,label:'4级专长'}],selections:{},features:[],
  choice_entries:[{...feat,id:'feat:skill-expert',name:'技艺专家',ability_points:1,ability_choices:['wis']}],
  feat_choices:{'feat:skill-expert':{groups:[
   {label:'技能熟练',count:1,options:{arcana:'奥秘'}},
   {label:'技能专精',count:1,options:{athletics:'运动'},include_previous:true},
  ]}},
 }};
 await render(<RuleChoices room={{id:'room'}} character={c} onChange={vi.fn(async()=>{})}/>);
 const input=node.querySelector<HTMLInputElement>('[aria-label="感知提升"]')!;
 await act(async()=>{
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value')!.set!.call(input,'1');
  input.dispatchEvent(new Event('input',{bubbles:true}));
 });
 expect(button('保存此项选择').disabled).toBe(true);
 for(const label of ['技能熟练','技能专精']){
  await act(async()=>{
   const select=node.querySelector<HTMLSelectElement>(`[aria-label="${label}"]`)!;
   select.value='arcana';select.dispatchEvent(new Event('change',{bubbles:true}));
  });
 }
 await act(async()=>button('保存此项选择').click());
 expect(commands[0].command).toEqual({actor_id:'hero',op:'select_rule_choice',choice_id:'feat-4',
  entry_id:'feat:skill-expert',ability_boosts:{wis:1},feat_choices:['arcana','arcana']});
});
