import React,{act} from 'react';
import {createRoot,Root} from 'react-dom/client';
import {test,expect,vi,beforeEach,afterEach} from 'vitest';
import {RuleState} from '../src/rule-state';
let root:Root,node:HTMLDivElement,calls:any[],changed:any;
beforeEach(()=>{(globalThis as any).IS_REACT_ACT_ENVIRONMENT=true;node=document.createElement('div');document.body.append(node);root=createRoot(node);calls=[];changed=vi.fn(async()=>{});vi.stubGlobal('fetch',vi.fn(async(url:string,opts:any)=>{calls.push({url,body:JSON.parse(opts.body)});return {ok:true,json:async()=>({ok:true})}}));});
afterEach(async()=>{await act(async()=>root.unmount());node.remove();vi.unstubAllGlobals();});
test('growth shows ability names and confirms the current proposal',async()=>{await act(async()=>root.render(<RuleState room={{id:'r',characters:[{id:'c',name:'法师',can_confirm_level:true,dnd:{rule_growth_pending:{id:'g',definitions:['secret.internal.id'],names:['机制测试能力']}}}]}} onChange={changed}/>));expect(node.textContent).toContain('机制测试能力');expect(node.textContent).not.toContain('secret.internal.id');await act(async()=>node.querySelector('button')!.click());expect(calls[0].body.command).toMatchObject({op:'confirm_rule_growth',actor_id:'c',confirmation_id:'g'});expect(changed).toHaveBeenCalledOnce();});
test('observer sees task status without control buttons or internal phase id',async()=>{await act(async()=>root.render(<RuleState room={{id:'r',rule_tasks:[{id:'t',phase:'internal_phase',name:'维持中',can_act:false,can_observe:false}]}} onChange={changed}/>));expect(node.textContent).toContain('维持中');expect(node.textContent).not.toContain('internal_phase');expect(node.querySelector('button')).toBeNull();});
