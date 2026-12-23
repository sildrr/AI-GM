import catalog from "../../../shared/battle-materials.json";
import type { RaisedMap } from "./raised-board";
import stone from "./assets/cave-stone.webp";
import rock from "./assets/cave-cliff.webp";

const images=import.meta.glob<string>("./assets/materials/*.webp",{eager:true,query:"?url",import:"default"});
export function texture(id:string) {
  return id==="stone" ? stone : id==="rock" ? rock : images[`./assets/materials/${id}.webp`];
}

type Theme=keyof typeof catalog.themes;
const hints:[Theme,RegExp][]=[
  ["interior",/室内|旅店|酒馆|大厅|卧室|客房|tavern|interior/i],
  ["dungeon",/地牢|监牢|地下城|牢房|dungeon/i],
  ["cave",/洞穴|洞窟|洞室|岩洞|矿洞|矿坑|石窟|地穴|岩台|石崖|cave|cavern/i],
  ["snow",/雪地|雪原|积雪|冰川|冰原|雪山|snow|glacier/i],
  ["ruins",/遗迹|废墟|残垣|ruins/i],
  ["forest",/森林|树林|林间|密林|林地|丛林|forest|woodland/i],
  ["town",/城镇|城门|街道|街巷|市集|广场|集市|town|street/i],
  ["wilderness",/荒野|草原|草地|旷野|山道|wilderness|grassland/i],
];

export function sceneTheme(map:RaisedMap,title=""):Theme|undefined {
  if(map.theme && Object.hasOwn(catalog.themes,map.theme)) return map.theme as Theme;
  for(const label of [...map.regions.map(r=>r.name),title,...map.obstacles.map(w=>w.name)]) {
    const match=hints.find(([,test])=>test.test(label));
    if(match) return match[0];
  }
}

export function surfaces(map:RaisedMap,theme:Theme|undefined,prefix:string) {
  // Unrecognised legacy maps keep neutral stone without the cavern rim.
  const defaults=catalog.themes[theme ?? "cave"];
  const floor=(r:RaisedMap["regions"][number])=>r.material && Object.hasOwn(catalog.floors,r.material) ? r.material : defaults.floor;
  const wall=(w:RaisedMap["obstacles"][number])=>w.material && Object.hasOwn(catalog.walls,w.material) ? w.material
    : w.kind==="door" ? (theme==="dungeon"?"iron":"timber") : w.kind==="window" ? "iron" : defaults.wall;
  const floors=new Map<string,{material:string;z:number}>();
  const floorId=(r:RaisedMap["regions"][number])=>`${prefix}-floor-${floor(r)}-${r.elevation_ft}`;
  for(const r of map.regions) floors.set(floorId(r),{material:floor(r),z:r.elevation_ft});
  const walls=new Set([defaults.riser,...map.obstacles.map(wall)]);
  if(map.regions.some(r=>floor(r)==="wood_floor" && r.elevation_ft>0)) walls.add("timber");
  const side=(material:string)=>`url(#${prefix}-side-${material})`;
  return {
    floors,walls,
    top:(r:RaisedMap["regions"][number])=>`url(#${floorId(r)})`,
    face:(w:RaisedMap["obstacles"][number])=>side(wall(w)),
    riser:side(defaults.riser),
    edge:(r:RaisedMap["regions"][number])=>side(floor(r)==="wood_floor" && r.elevation_ft>0 ? "timber" : defaults.riser),
  };
}

function Pattern({id,material,transform}:{id:string;material:string;transform?:string}) {
  const size=transform ? 230 : 156;
  // Mirror neighbouring swatches so edges meet without a visible repeating seam.
  return <pattern id={id} patternUnits="userSpaceOnUse" width={size*2} height={size*2} patternTransform={transform}>
    <rect width={size*2} height={size*2} fill={transform?"#645948":"#423a35"}/>
    {[1,-1].flatMap(x=>[1,-1].map(y=>
      <image key={x+","+y} href={texture(material)} width={size} height={size}
        transform={`translate(${x<0?size*2:0} ${y<0?size*2:0}) scale(${x} ${y})`}/>
    ))}
  </pattern>;
}

export function MaterialPatterns({paint,prefix,project}:{paint:ReturnType<typeof surfaces>;prefix:string;project:(z:number)=>string}) {
  return <>
    {[...paint.floors].map(([id,{material,z}])=><Pattern key={id} id={id} material={material} transform={project(z)}/>)}
    {[...paint.walls].map(material=><Pattern key={material} id={prefix+"-side-"+material} material={material}/>)}
  </>;
}
