import React,{act} from 'react';
import {createRoot,Root} from 'react-dom/client';
import {test,expect,vi,beforeEach,afterEach} from 'vitest';
import {RuleDecisions} from '../src/rule-decisions';
let root:Root,node:HTMLDivElement,calls:any[],changed:any;
const window={id:'w1',name:'选择反应',can_answer:true,control_version:2,choices:['accept','decline'],decline:'decline',parameters:[],visible:{result:{total:8,dc:15}}};
beforeEach(()=>{(globalThis as any).IS_REACT_ACT_ENVIRONMENT=true;node=document.createElement('div');document.body.append(node);root=createRoot(node);calls=[];changed=vi.fn(async()=>{});vi.stubGlobal('fetch',vi.fn(async(url:string,opts:any)=>{calls.push({url,body:JSON.parse(opts.body)});return {ok:true,json:async()=>({ok:true})}}));});
afterEach(async()=>{await act(async()=>root.unmount());node.remove();vi.unstubAllGlobals();});
const render=async(w:any=window)=>{await act(async()=>root.render(<RuleDecisions room={{id:'room',revision:7,characters:[],rule_windows:[w]}} onChange={changed}/>));};
test('acceptance sends only the offered choice and current versions',async()=>{await render();expect(node.textContent).toContain('检定结果：8 / DC 15');await act(async()=>[...node.querySelectorAll('button')].find(b=>b.textContent==='使用')!.click());expect(calls[0].url).toBe('/api/rooms/room/rules/decision');expect(calls[0].body).toMatchObject({window_id:'w1',expected_revision:7,control_version:2,choice:'accept',selections:[]});expect(changed).toHaveBeenCalledOnce();});
test('observer never sees choices or previously visible result',async()=>{await render({id:'w1',name:'选择反应',can_answer:false});expect(node.querySelector('button')).toBeNull();expect(node.textContent).toContain('等待对应角色');expect(node.textContent).not.toContain('检定结果');});
test('equipment options are rendered as ordinary choices',async()=>{await render({...window,name:'变形装备',choices:['merge','drop','retain','cancel'],decline:'cancel'});expect(node.textContent).toContain('装备融入形态');await act(async()=>[...node.querySelectorAll('button')].find(b=>b.textContent==='装备融入形态')!.click());expect(calls[0].body.choice).toBe('merge');});
test('tactical shift uses an offered map position as a typed point',async()=>{
 const position={plane_id:'material',map_id:'battle',x_ft:7.5,y_ft:2.8867513459,z_ft:0};
 await render({...window,name:'战术转进',parameters:[{id:'destination',kind:'point',label:'战术转进落点',points:[{label:'格 1, 0（5尺）',position}]}]});
 const select=node.querySelector<HTMLSelectElement>('select')!;
 await act(async()=>{select.value=JSON.stringify(position);select.dispatchEvent(new Event('change',{bubbles:true}))});
 await act(async()=>[...node.querySelectorAll('button')].find(b=>b.textContent==='使用')!.click());
 expect(calls[0].body.selections).toEqual([{id:'destination',value:{kind:'point',position}}]);
});

test('ability labels are translated while the original ability is submitted',async()=>{
 await render({...window,parameters:[{id:'chosen_ability',kind:'ability'}]});
 const select=node.querySelector<HTMLSelectElement>('select')!;
 expect(select.getAttribute('aria-label')).toBe('属性');
 expect(Array.from(select.options).find(option=>option.value==='con')?.label).toBe('体质');
 await act(async()=>{select.value='con';select.dispatchEvent(new Event('change',{bubbles:true}));});
 await act(async()=>[...node.querySelectorAll('button')].find(b=>b.textContent==='使用')!.click());
 expect(calls[0].body.selections).toEqual([{id:'chosen_ability',value:{kind:'ability',value:'con'}}]);
});
