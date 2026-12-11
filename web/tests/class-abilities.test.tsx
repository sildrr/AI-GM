import React,{act} from 'react';
import {createRoot,Root} from 'react-dom/client';
import {beforeEach,afterEach,test,expect,vi} from 'vitest';
import {FeatureActions,AbilityOption} from '../src/class-abilities';
let root:Root,box:HTMLDivElement;
beforeEach(()=>{(globalThis as any).IS_REACT_ACT_ENVIRONMENT=true;box=document.createElement('div');document.body.append(box);root=createRoot(box)});
afterEach(()=>{act(()=>root.unmount());box.remove()});
const base:AbilityOption={id:'divine_spark_heal',name:'神圣火花·治疗',cost_name:'动作',remaining:2,maximum:2,description:'治疗目标',available:true,unavailable_reason:'',target:'single_other',targets:[{id:'first',name:'一号队友',hp:0,max_hp:20},{id:'second',name:'二号队友',hp:2,max_hp:20}]};
test('zone relocation requires a legal offered point and sends a map target',()=>{
 const use=vi.fn(),a:AbilityOption={...base,id:'cloud_of_daggers_move',name:'匕首之云：传送区域',target:'self',parameters:[{id:'point',label:'传送落点',kind:'point',points:[{position:{x:8,y:1},label:'(8, 1)'}]}]};
 act(()=>root.render(<FeatureActions options={[a]} canAct pending={false} onUse={use}/>));click(a.name);
 const confirm=()=>Array.from(box.querySelectorAll('button')).find(b=>b.textContent==='确认使用'+a.name)!;
 expect(confirm().disabled).toBe(true);
 const select=box.querySelector<HTMLSelectElement>('select')!;
 act(()=>{select.value=JSON.stringify({x:8,y:1});select.dispatchEvent(new Event('change',{bubbles:true}))});
 click('确认使用'+a.name);
 expect(use).toHaveBeenCalledWith(a.id,{target_point:{x:8,y:1}});
 act(()=>root.render(<FeatureActions options={[{...a,parameters:[{...a.parameters![0],points:[]}]}]} canAct pending={false} onUse={use}/>));
 expect(confirm().disabled).toBe(true);
});
function click(label:string){const button=Array.from(box.querySelectorAll('button')).find(b=>b.textContent===label||b.textContent?.startsWith(label));expect(button).toBeTruthy();act(()=>button!.click())}
function input(label:string,value:number){const el=box.querySelector<HTMLInputElement>(`input[aria-label="${label}"]`)!;act(()=>{Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value')!.set!.call(el,String(value));el.dispatchEvent(new Event('input',{bubbles:true}))})}
test('first legal target is usable without toggling away and back',()=>{const use=vi.fn();act(()=>root.render(<FeatureActions options={[base]} canAct pending={false} onUse={use}/>));click('神圣火花·治疗');click('确认使用神圣火花·治疗');expect(use).toHaveBeenCalledWith(base.id,{target_id:'first'})});
test('changed target options discard a stale selection',()=>{const use=vi.fn();act(()=>root.render(<FeatureActions options={[base]} canAct pending={false} onUse={use}/>));click('神圣火花·治疗');act(()=>root.render(<FeatureActions options={[{...base,targets:base.targets!.slice(1)}]} canAct pending={false} onUse={use}/>));click('确认使用神圣火花·治疗');expect(use).toHaveBeenCalledWith(base.id,{target_id:'second'})});
test('healing allocation sends explicit amounts and prevents an excessive total',()=>{const use=vi.fn(),a={...base,id:'preserve_life',name:'维持生命',target:'allocation',allocation_max:15};act(()=>root.render(<FeatureActions options={[a]} canAct pending={false} onUse={use}/>));click('维持生命');input('一号队友治疗量',10);input('二号队友治疗量',8);expect((Array.from(box.querySelectorAll('button')).find(b=>b.textContent==='确认使用维持生命'))!.disabled).toBe(true);input('二号队友治疗量',5);click('确认使用维持生命');expect(use).toHaveBeenCalledWith(a.id,{allocations:[{target_id:'first',amount:10},{target_id:'second',amount:5}]})});
test('arcane recovery sends exact ranks and enforces total rank budget',()=>{const use=vi.fn(),a={...base,id:'arcane_recovery',name:'奥术回想',target:'slots',slots:{'1':{max:4,remaining:1},'2':{max:3,remaining:0}},recovery_max:3};act(()=>root.render(<FeatureActions options={[a]} canAct pending={false} onUse={use}/>));click('奥术回想');input('恢复2环法术位数量',2);expect((Array.from(box.querySelectorAll('button')).find(b=>b.textContent==='确认使用奥术回想'))!.disabled).toBe(true);input('恢复2环法术位数量',1);input('恢复1环法术位数量',1);click('确认使用奥术回想');expect(use).toHaveBeenCalledWith(a.id,{restore_slots:[1,2]})});
test('exhausted ability stays disabled even if actor can act',()=>{act(()=>root.render(<FeatureActions options={[{...base,available:false,unavailable_reason:'引导神力次数已用完'}]} canAct pending={false} onUse={vi.fn()}/>));expect(box.querySelector('button')!.disabled).toBe(true);expect(box.textContent).toContain('引导神力次数已用完')});
test('template ability submits typed amount with the default legal target',()=>{const use=vi.fn(),a:AbilityOption={...base,id:'lay_on_hands',name:'圣疗',parameters:[{id:'amount',kind:'integer',label:'治疗量',minimum:1,maximum:15}]};act(()=>root.render(<FeatureActions options={[a]} canAct pending={false} onUse={use}/>));click('圣疗');input('圣疗治疗量',7);click('确认使用圣疗');expect(use).toHaveBeenCalledWith('lay_on_hands',{target_id:'first',parameters:{amount:7}})});
test('war magic chooses targets and omits unused optional area coordinates',()=>{const use=vi.fn(),a:AbilityOption={...base,id:'war_magic',name:'战争魔法',target:'optional_multiple',parameters:[{id:'spell',kind:'text',label:'法术',options:['fire-bolt'],option_labels:{'fire-bolt':'火焰箭'}},{id:'x',kind:'integer',label:'区域X',minimum:0,required:false},{id:'spell_parameters',kind:'text',label:'法术选项',required:false}],spell_specs:{'fire-bolt':{name:'火焰箭',level:0,parameters:[]}}};act(()=>root.render(<FeatureActions options={[a]} canAct pending={false} onUse={use}/>));click('战争魔法');expect(box.textContent).toContain('火焰箭');act(()=>box.querySelector<HTMLInputElement>('input[type="checkbox"]')!.click());click('确认使用战争魔法');expect(use).toHaveBeenCalledWith('war_magic',{targets:['first'],parameters:{spell:'fire-bolt',spell_parameters:'{}'}});expect(box.querySelector('[aria-label="战争魔法法术选项"]')).toBeNull()});
test('empty item choices disable confirmation instead of accepting a raw identifier',()=>{const use=vi.fn(),a:AbilityOption={...base,id:'summon',name:'召回武器',target:'self',parameters:[{id:'item',kind:'text',label:'武器',options:[]}]};act(()=>root.render(<FeatureActions options={[a]} canAct pending={false} onUse={use}/>));click('召回武器');expect(box.querySelector('select')).toBeTruthy();expect(Array.from(box.querySelectorAll('button')).find(b=>b.textContent==='确认使用召回武器')!.disabled).toBe(true)});
test('selected spell renders structured choices without exposing JSON',()=>{const use=vi.fn(),a:AbilityOption={...base,id:'war_magic',name:'战争魔法',target:'optional_multiple',parameters:[{id:'spell',kind:'text',label:'法术',options:['minor']},{id:'spell_parameters',kind:'text',label:'法术选项',required:false}],spell_specs:{minor:{name:'戏法',level:0,parameters:[{id:'mode',kind:'option',label:'效果',options:['light','sound']}]}}};act(()=>root.render(<FeatureActions options={[a]} canAct pending={false} onUse={use}/>));click('战争魔法');click('确认使用战争魔法');expect(use).toHaveBeenCalledWith('war_magic',{targets:[],parameters:{spell:'minor',spell_parameters:'{"mode":"light"}'}})});

test('war magic allocates all rays and omits the optional allocation for a single target',()=>{
 const use=vi.fn(),a:AbilityOption={...base,id:'improved_war_magic',name:'精通战争魔法',target:'optional_multiple',parameters:[{id:'spell',kind:'text',label:'法术',options:['scorching-ray']},{id:'slot',kind:'integer',label:'环阶',minimum:1,maximum:2}],spell_specs:{'scorching-ray':{name:'灼热射线',level:2,parameters:[{id:'rays',kind:'allocation',label:'射线数量',required:false}],allocation_by_slot:{'2':{rays:3}}}}};
 act(()=>root.render(<FeatureActions options={[a]} canAct pending={false} onUse={use}/>));
 click('精通战争魔法');
 const checks=box.querySelectorAll<HTMLInputElement>('input[type="checkbox"]');
 act(()=>checks[0].click());
 click('确认使用精通战争魔法');
 expect(use.mock.calls[0][1].parameters.spell_parameters).toBe('{}');
 expect(use.mock.calls[0][1].parameters.slot).toBe(2);
 act(()=>checks[1].click());
 const confirm=()=>Array.from(box.querySelectorAll('button')).find(b=>b.textContent==='确认使用精通战争魔法')!;
 expect(confirm().disabled).toBe(true);
 input('射线数量一号队友',2);input('射线数量二号队友',2);
 expect(confirm().disabled).toBe(true);
 input('射线数量二号队友',1);
 click('确认使用精通战争魔法');
 expect(JSON.parse(use.mock.calls[1][1].parameters.spell_parameters)).toEqual({rays:[{actor_id:'first',amount:2},{actor_id:'second',amount:1}]});
});
