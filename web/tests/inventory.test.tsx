import React,{act} from 'react';
import {createRoot,Root} from 'react-dom/client';
import {beforeEach,afterEach,test,expect,vi} from 'vitest';
import {InventoryPanel,TradeDialog} from '../src/inventory';
let root:Root,container:HTMLDivElement,data:any,commands:any[],room:any;
const def=(id:string,name:string,kind:string,price:number,slots:string[]=[])=>({id,name,kind,base_price_cp:price,unit_weight_g:100,unit_bulk:250,stack_max:20,icon:kind==='potion'?'potion':kind==='currency'?'coins':'swords',equipment_slots:slots,tradeable:true,requires_attunement:false});
const button=(name:string)=>[...container.querySelectorAll<HTMLButtonElement>('button')].find(b=>b.textContent?.includes(name))!;
async function render(node:React.ReactNode){await act(async()=>root.render(node))}
async function click(name:string){await act(async()=>button(name).click())}
beforeEach(()=>{
 (globalThis as any).IS_REACT_ACT_ENVIRONMENT=true;
 container=document.createElement('div');document.body.append(container);root=createRoot(container);commands=[];
 room={id:'room',revision:1,busy:false,paused:false,is_host:true,characters:[{id:'pc',can_control:true,mode:'human'}]};
 data={definitions:{dagger:def('dagger','匕首','weapon',200,['main_hand','off_hand']),potion:def('potion','治疗药水','potion',5000),gold:def('gold','金币','currency',100)},slots:{main_hand:'主手',off_hand:'副手',body:'护甲'},characters:[{id:'pc',name:'艾林',mode:'human',revision:7,can_manage:true,can_transfer:true,equipment_slots:{},items:[{id:'knife',definition_id:'dagger',name:'匕首',quantity:4},{id:'heal',definition_id:'potion',name:'治疗药水',quantity:3},{id:'coins',definition_id:'gold',name:'金币',quantity:100}],balance_cp:10000,capacity:{weight_g:2000,weight_limit_g:68000,bulk:2000,bulk_limit:80000},usable_items:[{item_id:'heal',name:'治疗药水',quantity:3,cost_name:'附赠动作',available:true}]},{id:'ally',name:'米拉',mode:'ai',revision:1,can_manage:false,can_transfer:true,equipment_slots:{},items:[{id:'ally-heal',definition_id:'potion',name:'治疗药水',quantity:2}],balance_cp:0,capacity:{weight_g:100,weight_limit_g:50000,bulk:250,bulk_limit:80000},usable_items:[]}],pending_rewards:{},trade:null};
 vi.stubGlobal('fetch',vi.fn(async(url:string,options?:RequestInit)=>{
  if(url.endsWith('/inventory'))return {ok:true,json:async()=>structuredClone(data)};
  const payload=JSON.parse(options?.body as string);commands.push(payload);
  if(payload.command.op==='quote_trade')return {ok:true,json:async()=>({id:'quote-one',player_pays_cp:5000})};
  if(payload.command.op==='use_item')return {ok:true,json:async()=>({healed:6,hp_before:1,hp_after:7,rolls:[{notation:'2d4+2',rolls:[[2,2]],total:6}]})};
  return {ok:true,json:async()=>({})};
 }));
});
afterEach(async()=>{await act(async()=>root.unmount());container.remove();vi.restoreAllMocks();vi.unstubAllGlobals()});

test('new combat keeps the backpack visible and disables inventory commands',async()=>{
 room.combat={active:true,kernel:'combat-v2.1',order:['pc'],index:0};
 await render(<InventoryPanel room={room} characterId="pc" onChange={vi.fn()}/>);
 await act(async()=>container.querySelector<HTMLButtonElement>('[aria-label="治疗药水，数量3"]')!.click());
 for(const label of ['使用一件','拆分此数量','转交所选数量','整理合堆']) expect(button(label).disabled).toBe(true);
 expect(container.textContent).toContain('战斗期间可查看背包');
 expect(commands).toHaveLength(0);
});

test('inventory displays icon stacks, wallet, capacity and quantity transfer',async()=>{
 await render(<InventoryPanel room={room} characterId="pc" onChange={vi.fn()}/>);
 expect(container.querySelectorAll('.goods-item svg')).toHaveLength(3);
 expect(container.textContent).toContain('100 金');expect(container.textContent).toContain('容量 2.0/80');
 await act(async()=>container.querySelector<HTMLButtonElement>('[aria-label="匕首，数量4"]')!.click());
 const input=container.querySelector<HTMLInputElement>('[aria-label="物品操作数量"]')!;
 await act(async()=>{Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value')!.set!.call(input,'2');input.dispatchEvent(new Event('input',{bubbles:true}))});
 const target=container.querySelector<HTMLSelectElement>('[aria-label="物品目标角色"]')!;
 await act(async()=>{target.value='ally';target.dispatchEvent(new Event('change',{bubbles:true}))});
 await click('转交所选数量');
 expect(commands[0].command).toMatchObject({op:'transfer_item',actor_id:'pc',target_id:'ally',item_id:'knife',quantity:2,inventory_revision:7});
});

test('dragging sends an owned instance and revision to its compatible slot',async()=>{
 await render(<InventoryPanel room={room} characterId="pc" onChange={vi.fn()}/>);
 const store=new Map<string,string>(),transfer={setData:(k:string,v:string)=>store.set(k,v),getData:(k:string)=>store.get(k),effectAllowed:''};
 const start=new Event('dragstart',{bubbles:true});Object.defineProperty(start,'dataTransfer',{value:transfer});
 await act(async()=>container.querySelector('[aria-label="匕首，数量4"]')!.dispatchEvent(start));
 const drop=new Event('drop',{bubbles:true,cancelable:true});Object.defineProperty(drop,'dataTransfer',{value:transfer});
 await act(async()=>container.querySelector('[aria-label="装备槽 主手"]')!.dispatchEvent(drop));
 expect(commands[0].command).toMatchObject({op:'equip_item',item_id:'knife',slot:'main_hand',inventory_revision:7});
});

test('noncombat consumable use selects a real item and shows actual healing dice',async()=>{
 await render(<InventoryPanel room={room} characterId="pc" onChange={vi.fn()}/>);
 await act(async()=>container.querySelector<HTMLButtonElement>('[aria-label="治疗药水，数量3"]')!.click());
 await click('使用一件');
 expect(commands[0].command).toMatchObject({op:'use_item',item_id:'heal',actor_id:'pc'});
 expect(container.textContent).toContain('恢复 6 HP');expect(container.textContent).toContain('2d4+2');
});

test('other human character cannot be pulled from while AI backpack can be redistributed',async()=>{
 data.characters[1].mode='human';data.characters[1].can_transfer=false;
 await render(<InventoryPanel room={room} characterId="ally" onChange={vi.fn()}/>);
 await act(async()=>container.querySelector<HTMLButtonElement>('[aria-label="治疗药水，数量2"]')!.click());
 expect(button('转交所选数量')).toBeUndefined();expect(button('使用一件')).toBeUndefined();
 expect(container.textContent).toContain('其他真人控制');
});

test('trade requires a server quote and submits a stable settlement request',async()=>{
 room.pending_trade={id:'offer-one',actor_id:'pc',status:'open'};
 data.trade={id:'offer-one',merchant:{name:'药剂师',items:[{id:'stock-heal',definition_id:'potion',quantity:3}]},merchant_balance_cp:20000};
 await render(<TradeDialog room={room} onChange={vi.fn()}/>);
 const input=container.querySelector<HTMLInputElement>('[aria-label="商人出售 治疗药水数量"]')!;
 await act(async()=>{Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value')!.set!.call(input,'1');input.dispatchEvent(new Event('input',{bubbles:true}))});
 await click('核对服务器报价');
 expect(commands[0].command).toMatchObject({op:'quote_trade',trade_id:'offer-one',buy:[{item_id:'stock-heal',quantity:1}]});
 expect(container.textContent).toContain('服务器报价：我方支付 50 金');
 await click('确认成交');await click('确认成交');
 expect(commands[1].command).toMatchObject({op:'commit_trade',quote_id:'quote-one'});
 expect(commands[1].request_id).toBe(commands[2].request_id);
});

test('async initial load selects the visible first recipient without toggling the dropdown',async()=>{
 await render(<InventoryPanel room={room} characterId="ally" onChange={vi.fn()}/>);
 await act(async()=>container.querySelector<HTMLButtonElement>('[aria-label="治疗药水，数量2"]')!.click());
 const recipients=container.querySelector<HTMLSelectElement>('[aria-label="物品目标角色"]')!;
 expect(recipients.value).toBe('pc');
 expect([...recipients.options].some(o=>o.value==='ally')).toBe(false);
 expect(button('转交所选数量').disabled).toBe(false);
 await click('转交所选数量');
 expect(commands[0].command).toMatchObject({actor_id:'ally',target_id:'pc',op:'transfer_item',quantity:1});
});

test('self use and transfer have independent valid default targets',async()=>{
 await render(<InventoryPanel room={room} characterId="pc" onChange={vi.fn()}/>);
 await act(async()=>container.querySelector<HTMLButtonElement>('[aria-label="治疗药水，数量3"]')!.click());
 expect(container.querySelector<HTMLSelectElement>('[aria-label="物品使用目标"]')!.value).toBe('pc');
 expect(container.querySelector<HTMLSelectElement>('[aria-label="物品目标角色"]')!.value).toBe('ally');
 expect(button('转交所选数量').disabled).toBe(false);
 await click('使用一件');
 expect(commands[0].command.target_id).toBe('pc');
});
