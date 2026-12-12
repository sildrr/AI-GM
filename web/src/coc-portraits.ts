export type OccupationCatalog = {occupations:{id:string;name:string}[]};
export function investigatorPortrait(actor:{role?:string;portrait_occupation?:string}, catalog?:OccupationCatalog) {
  const presets=catalog?.occupations ?? [];
  return presets.find(p=>p.id===actor.portrait_occupation)?.id ?? presets.find(p=>p.name===actor.role)?.id;
}

const cocPortraits = import.meta.glob<string>("./assets/story/coc/*/*.webp", {
  eager:true, query:"?url", import:"default",
});

export function investigatorImage(id:string, style:"male"|"female") {
  return cocPortraits[`./assets/story/coc/players/${id}-${style}.webp`];
}

export function keeperImage(id:string) {
  return cocPortraits[`./assets/story/coc/npcs/${id}.webp`];
}

export function companionImage(companion:string, occupation:string) {
  return cocPortraits[`./assets/story/coc/companions/${companion}-${occupation}.webp`];
}
