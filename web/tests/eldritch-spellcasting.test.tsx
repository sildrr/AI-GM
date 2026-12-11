import React,{act} from 'react';
import {createRoot,Root} from 'react-dom/client';
import {beforeEach,afterEach,test,expect,vi} from 'vitest';
import {KnightSpellTraining} from '../src/rules-content';
let root:Root,box:HTMLDivElement;
beforeEach(()=>{(globalThis as any).IS_REACT_ACT_ENVIRONMENT=true;box=document.createElement('div');document.body.append(box);root=createRoot(box)});
afterEach(()=>{act(()=>root.unmount());box.remove()});
const options=[['frost','冷冻射线',0],['grasp','电爪',0],['fire','火焰箭',0],['poison','毒气喷溅',0],['shield','护盾术',1],['armor','法师护甲',1],['hands','燃烧之手',1],['missile','魔法飞弹',1],['color','七彩喷射',1]].map(([id,name,level])=>({id,name,level,execution_ready:id!=='color'}));
const base={level:3,completed:false,cantrip_limit:2,prepared_limit:3,cantrips:[],prepared:[],can_replace:false,options};
function check(name:string){act(()=>box.querySelector<HTMLInputElement>(`input[aria-label="习得${name}"]`)!.click())}
function save(){return box.querySelector<HTMLButtonElement>('button')!}
test('checkbox choices preserve earlier picks, enforce counts and submit both lists',()=>{
 const onSave=vi.fn();act(()=>root.render(<KnightSpellTraining value={base} disabled={false} onSave={onSave}/>));
 expect(save().disabled).toBe(true);check('冷冻射线');check('电爪');
 expect(box.querySelector<HTMLInputElement>('input[aria-label="习得冷冻射线"]')!.checked).toBe(true);
 expect(box.querySelector<HTMLInputElement>('input[aria-label="习得火焰箭"]')!.disabled).toBe(true);
 check('护盾术');check('法师护甲');check('燃烧之手');expect(save().disabled).toBe(false);
 act(()=>save().click());expect(onSave).toHaveBeenCalledWith({cantrips:['frost','grasp'],spells:['shield','armor','hands']});
});
test('level growth prevents two replacements and allows one of each',()=>{
 const value={...base,level:5,can_replace:true,cantrips:['frost','grasp'],prepared:['shield','armor','hands']};
 act(()=>root.render(<KnightSpellTraining value={value} disabled={false} onSave={vi.fn()}/>));
 check('冷冻射线');check('电爪');check('火焰箭');check('毒气喷溅');expect(save().disabled).toBe(true);
 check('毒气喷溅');check('电爪');expect(save().disabled).toBe(false);
 check('护盾术');check('魔法飞弹');expect(save().disabled).toBe(false);
 check('法师护甲');check('七彩喷射');expect(save().disabled).toBe(true);
 expect(box.textContent).not.toContain('裁定');
});
test('completed growth locks choices until next level',()=>{
 act(()=>root.render(<KnightSpellTraining value={{...base,completed:true,cantrips:['frost','grasp'],prepared:['shield','armor','hands']}} disabled={false} onSave={vi.fn()}/>));
 expect(box.querySelectorAll('button')).toHaveLength(0);
 expect(Array.from(box.querySelectorAll<HTMLInputElement>('input[type="checkbox"]')).every(i=>i.disabled)).toBe(true);
 expect(box.textContent).toContain('下次战士升级');
});
