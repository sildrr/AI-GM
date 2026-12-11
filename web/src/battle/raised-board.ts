import { center, extent } from "./hex";

export type Point = {x:number; y:number};
type Region = {id:string; name:string; elevation_ft:number; runs:number[][]};
type Wall = {id:string; kind:string; name:string; from:Point; to:Point; is_open:boolean; base_elevation_ft?:number; height_ft?:number};
type Stair = {from:Point; to:Point};
export type RaisedMap = {width:number; height:number; regions:Region[]; obstacles:Wall[]; stair_edges?:Stair[]; blocked_ground?:Point[]};
const TILT = 58*Math.PI/180;
const SCALE_Y = Math.sin(TILT);
const SCALE_Z = 10*Math.cos(TILT);
const PAD = 36;
const RADIUS = 50/Math.sqrt(3);
const key = (p:Point) => `${p.x},${p.y}`;
const link = (a:Point, b:Point) => [key(a),key(b)].sort().join(";");
const cornerKey = (p:Point) => `${Math.round(p.x*10000)},${Math.round(p.y*10000)}`;
const edgeKey = (a:Point, b:Point) => [cornerKey(a),cornerKey(b)].sort().join(";");
export const points = (vertices:Point[]) => vertices.map(p=>`${p.x},${p.y}`).join(" ");

function vertices(origin:Point, inset=0) {
  return Array.from({length:6},(_,i)=>{
    const angle=(i*60-90)*Math.PI/180, radius=RADIUS-inset;
    return {x:origin.x+radius*Math.cos(angle), y:origin.y+radius*Math.sin(angle)};
  });
}

export function raisedBoard(map:RaisedMap) {
  const tiles=map.regions.flatMap((region,index)=>region.runs.flatMap(([y,x,n])=>
    Array.from({length:n},(_,offset)=>{
      const position={x:x+offset,y};
      return {position, region, index, origin:center(position)};
    }),
  ));
  const base=Math.min(0,...map.regions.map(r=>r.elevation_ft));
  const heights=new Map(tiles.map(tile=>[key(tile.position),tile.region.elevation_ft]));
  const gaps=new Set(map.blocked_ground?.map(key));
  const highest=Math.max(0,...heights.values(),...map.obstacles.map(w=>(w.base_elevation_ft ?? 0)+(w.height_ft ?? 10)));
  const shift=highest*SCALE_Z+PAD;
  const project=(p:Point,z:number)=>({x:PAD+p.x,y:shift+p.y*SCALE_Y-z*SCALE_Z});
  const height=(p:Point)=>heights.get(key(p)) ?? 0;
  const at=(p:Point,altitude=0)=>project(center(p),height(p)+altitude);
  const polygon=(p:Point,inset=0)=>points(vertices(center(p),inset).map(v=>project(v,height(p))));
  const rawSize=extent(map);
  const width=rawSize.width+2*PAD, heightPx=project({x:0,y:rawSize.height},base-3).y+PAD;
  const stairs=new Set(map.stair_edges?.map(({from,to})=>link(from,to)));
  const edges=new Map<string,typeof tiles>();
  for(const tile of tiles) {
    const corners=vertices(tile.origin);
    corners.forEach((a,i)=>{
      const edge=edgeKey(a,corners[(i+1)%6]);
      const neighbors=edges.get(edge);
      if(neighbors) neighbors.push(tile);
      else edges.set(edge,[tile]);
    });
  }
  const faces=(tile:typeof tiles[number])=>{
    if(gaps.has(key(tile.position))) return [];
    const corners=vertices(tile.origin), top=tile.region.elevation_ft;
    return corners.flatMap((a,i)=>{
      const b=corners[(i+1)%6];
      if((a.y+b.y)/2<=tile.origin.y+0.01) return [];
      const neighbor=edges.get(edgeKey(a,b))?.find(row=>row!==tile);
      if(neighbor && stairs.has(link(tile.position,neighbor.position))) return [];
      const bottom=neighbor && !gaps.has(key(neighbor.position)) ? neighbor.region.elevation_ft : base-3;
      if(bottom>=top) return [];
      return [{index:i, polygon:points([project(a,top),project(b,top),project(b,bottom),project(a,bottom)])}];
    });
  };
  const wallQuad=(w:Wall)=>{
    const a={x:w.from.x*10,y:w.from.y*10}, b={x:w.to.x*10,y:w.to.y*10};
    const z=w.base_elevation_ft ?? 0, top=z+(w.height_ft ?? 10);
    return {bottom:[project(a,z),project(b,z)], top:[project(a,top),project(b,top)]};
  };
  const stairsShape=({from,to}:Stair)=>{
    const a=center(from), b=center(to);
    const dx=b.x-a.x, dy=b.y-a.y, length=Math.hypot(dx,dy);
    const rail=(t:number,side:number)=>{
      const p={x:a.x+dx*t+dy/length*side,y:a.y+dy*t-dx/length*side};
      const progress=Math.max(0,Math.min(1,(t-.28)/.44));
      return project(p,height(from)+(height(to)-height(from))*progress);
    };
    return {body:points([rail(.28,-11),rail(.72,-11),rail(.72,11),rail(.28,11)]),
      steps:Array.from({length:5},(_,i)=>points([rail(.30+i*.1,-11),rail(.30+i*.1,11)]))};
  };
  const labels=[...new Map(map.regions.map(region=>[region.elevation_ft,region])).values()].map(region=>{
    const candidates=tiles.filter(tile=>tile.region===region);
    const tile=candidates[Math.floor(candidates.length/2)];
    return {id:region.id, text:`${region.name} · ${region.elevation_ft>0?"+":""}${region.elevation_ft} 尺`,
      position:at(tile.position)};
  });
  const depth=(tile:typeof tiles[number])=>tile.origin.y*Math.cos(TILT)+tile.region.elevation_ft*10*SCALE_Y;
  tiles.sort((a,b)=>depth(a)-depth(b));
  return {width,height:heightPx, at, polygon, tiles, faces, wallQuad, stairsShape, labels, elevation:height};
}
