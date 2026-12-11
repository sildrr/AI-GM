import React from 'react';

export type SpellAllocations = Record<string, Record<string, number>>;
export function allocationEntries(values: SpellAllocations, parameter: string, targets: string[]) {
  return targets.map(actor_id => ({actor_id, amount: values[parameter]?.[actor_id] || 0}));
}
export function validAllocation(entries: {amount:number}[], total:number) {
  return entries.length > 0 && entries.every(e => Number.isInteger(e.amount) && e.amount > 0) && entries.reduce((sum,e) => sum+e.amount,0) === total;
}
export function SpellAllocation({parameter,targets,total,values,onChange}:{parameter:{id:string;label:string};targets:{id:string;name:string}[];total:number;values:SpellAllocations;onChange:(values:SpellAllocations)=>void}) {
  const used=allocationEntries(values,parameter.id,targets.map(t=>t.id)).reduce((sum,e)=>sum+e.amount,0);
  return <fieldset><legend>{parameter.label} · 已分配 {used}/{total}</legend>{targets.map(t=><label key={t.id}>{t.name}<input aria-label={`${parameter.label}${t.name}`} type="number" min="1" max={total} value={values[parameter.id]?.[t.id] ?? ''} onChange={e=>onChange({...values,[parameter.id]:{...values[parameter.id],[t.id]:Number(e.target.value)}})}/></label>)}</fieldset>;
}
