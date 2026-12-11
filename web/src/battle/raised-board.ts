import { center } from "./hex";

export type Point = {x:number; y:number};
type Region = {id:string; name:string; elevation_ft:number; runs:number[][]};
type Wall = {id:string; kind:string; name:string; from:Point; to:Point; is_open:boolean; base_elevation_ft?:number; height_ft?:number};
type Stair = {from:Point; to:Point};
export type RaisedMap = {width:number; height:number; regions:Region[]; obstacles:Wall[]; stair_edges?:Stair[]; blocked_ground?:Point[]};
const TILT = 46*Math.PI/180;
const TWIST = 15*Math.PI/180;
const SCALE_Y = Math.sin(TILT);
const SCALE_Z = 10*Math.cos(TILT);
const PAD = 27;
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
  const low = Math.min(...heights.values());
  const high = Math.max(...heights.values());
  const meanY = (z:number) => {
    const layer=tiles.filter(tile=>tile.region.elevation_ft===z);
    return layer.reduce((sum,tile)=>sum+tile.origin.y,0)/layer.length;
  };
  // Face the taller terrace from the lower floor whenever the board has two levels.
  const yaw=TWIST+(high!==low && meanY(high)>meanY(low) ? Math.PI : 0);
  const cos=Math.cos(yaw), sin=Math.sin(yaw);
  const rotate=(p:Point)=>({x:cos*p.x-sin*p.y,y:sin*p.x+cos*p.y});
  const raw=(p:Point,z:number)=>{
    const point=rotate(p);
    return {x:point.x,y:point.y*SCALE_Y-z*SCALE_Z};
  };
  const bounds=tiles.flatMap(tile=>vertices(tile.origin).flatMap(vertex=>[
    raw(vertex,tile.region.elevation_ft),raw(vertex,base-3),
  ]));
  for(const wall of map.obstacles) {
    for(const point of [wall.from,wall.to]) {
      const foot={x:point.x*10,y:point.y*10}, z=wall.base_elevation_ft ?? 0;
      bounds.push(raw(foot,z),raw(foot,z+(wall.height_ft ?? 10)));
    }
  }
  const xMin=Math.min(...bounds.map(p=>p.x)), yMin=Math.min(...bounds.map(p=>p.y));
  const width=Math.max(...bounds.map(p=>p.x))-xMin+2*PAD;
  const heightPx=Math.max(...bounds.map(p=>p.y))-yMin+2*PAD;
  const project=(p:Point,z:number)=>{
    const point=raw(p,z);
    return {x:PAD+point.x-xMin,y:PAD+point.y-yMin};
  };
  const height=(p:Point)=>heights.get(key(p)) ?? 0;
  const at=(p:Point,altitude=0)=>project(center(p),height(p)+altitude);
  const polygon=(p:Point,inset=0)=>points(vertices(center(p),inset).map(v=>project(v,height(p))));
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
      if((rotate(a).y+rotate(b).y)/2<=rotate(tile.origin).y+0.01) return [];
      const neighbor=edges.get(edgeKey(a,b))?.find(row=>row!==tile);
      if(neighbor && stairs.has(link(tile.position,neighbor.position))) return [];
      const bottom=neighbor && !gaps.has(key(neighbor.position)) ? neighbor.region.elevation_ft : base-3;
      if(bottom>=top) return [];
      const lip=[project(a,top),project(b,top)];
      return [{index:i, lip:points(lip), polygon:points([...lip,project(b,bottom),project(a,bottom)])}];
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
    const zStart=height(from), rise=height(to)-zStart;
    const rail=(t:number,side:number,z:number)=>project({
      x:a.x+dx*t+dy/length*side,y:a.y+dy*t-dx/length*side,
    },z);
    return Array.from({length:5},(_,i)=>{
      const t=.15+i*.14, next=t+.14;
      const bottom=zStart+rise*i/5, top=zStart+rise*(i+1)/5;
      const left=rail(t,-13,top), right=rail(t,13,top);
      return {
        top:points([left,right,rail(next,13,top),rail(next,-13,top)]),
        riser:points([rail(t,-13,bottom),rail(t,13,bottom),right,left]),
      };
    });
  };
  const labels=[...new Map(map.regions.map(region=>[region.elevation_ft,region])).values()].map(region=>{
    const candidates=tiles.filter(tile=>tile.region===region);
    const tile=candidates[Math.floor(candidates.length/2)];
    return {id:region.id, text:`${region.name} · ${region.elevation_ft>0?"+":""}${region.elevation_ft} 尺`,
      position:at(tile.position)};
  });
  const depth=(tile:typeof tiles[number])=>rotate(tile.origin).y*Math.cos(TILT)+tile.region.elevation_ft*10*SCALE_Y;
  tiles.sort((a,b)=>depth(a)-depth(b));
  return {width,height:heightPx, at, polygon, tiles, faces, wallQuad, stairsShape, labels, elevation:height};
}
