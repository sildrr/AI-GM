import { center } from "./hex";

export type Point = {x:number; y:number};
type Region = {material?:string; id:string; name:string; elevation_ft:number; runs:number[][]};
type Wall = {material?:string; id:string; kind:string; name:string; from:Point; to:Point; is_open:boolean; base_elevation_ft?:number; height_ft?:number};
type ProjectedWall = {wall:Wall; depth:number; bottom:Point[]; crest:Point[]; face:string; cap?:string; end?:string; cut?:boolean};
type Stair = {from:Point; to:Point};
export type RaisedMap = {theme?:string; width:number; height:number; regions:Region[]; obstacles:Wall[]; stair_edges?:Stair[]; blocked_ground?:Point[]};
const radians = Math.PI/180;
const PAD = 24;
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

export function raisedBoard(map:RaisedMap, cave = false, rotationDegrees = 0) {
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
  const tilt=(cave ? 40 : 46)*radians;
  const scaleY=Math.sin(tilt), scaleZ=10*Math.cos(tilt);
  const yaw=((cave ? 7 : 15)+rotationDegrees)*radians+(high!==low && meanY(high)>meanY(low) ? Math.PI : 0);
  const cos=Math.cos(yaw), sin=Math.sin(yaw);
  const rotate=(p:Point)=>({x:cos*p.x-sin*p.y,y:sin*p.x+cos*p.y});
  const raw=(p:Point,z:number)=>{
    const point=rotate(p);
    return {x:point.x,y:point.y*scaleY-z*scaleZ};
  };
  const cameraDepth=(p:Point)=>rotate(p).y;
  const middleDepth=tiles.reduce((sum,tile)=>sum+cameraDepth(tile.origin),0)/tiles.length;
  const bounds=tiles.flatMap(tile=>vertices(tile.origin).flatMap(vertex=>[
    raw(vertex,tile.region.elevation_ft),raw(vertex,base-1.5),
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
  const floorTransform=(z:number)=>{
    const offset=project({x:0,y:0},z);
    return `matrix(${cos} ${sin*scaleY} ${-sin} ${cos*scaleY} ${offset.x} ${offset.y})`;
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
      if((cameraDepth(a)+cameraDepth(b))/2<=cameraDepth(tile.origin)+0.01) return [];
      const neighbor=edges.get(edgeKey(a,b))?.find(row=>row!==tile);
      if(neighbor && stairs.has(link(tile.position,neighbor.position))) return [];
      const bottom=neighbor && !gaps.has(key(neighbor.position)) ? neighbor.region.elevation_ft : base-1.5;
      if(bottom>=top) return [];
      const lip=[project(a,top),project(b,top)];
      return [{index:i, lip:points(lip), polygon:points([...lip,project(b,bottom),project(a,bottom)]), lower:neighbor?.position}];
    });
  };
  const rim=(tile:typeof tiles[number])=>{
    if(!cave || gaps.has(key(tile.position))) return [];
    const corners=vertices(tile.origin);
    return corners.flatMap((a,i)=>{
      const b=corners[(i+1)%6];
      if(edges.get(edgeKey(a,b))?.length!==1) return [];
      const front=(cameraDepth(a)+cameraDepth(b))/2>cameraDepth(tile.origin);
      const z=tile.region.elevation_ft;
      const top=z+(front?0.8:2.6)+((tile.position.x*3+tile.position.y*7+i)%5)*0.32;
      const outward=(p:Point)=>({x:p.x+(p.x-tile.origin.x)*.24,y:p.y+(p.y-tile.origin.y)*.24});
      return [{
        index:i, front,
        face:points([project(a,z-.65),project(b,z-.65),project(b,top),project(a,top)]),
        cap:points([project(a,top),project(b,top),project(outward(b),top-.6),project(outward(a),top-.9)]),
      }];
    });
  };
  function groundAt(point:Point) {
    const row=Math.round((point.y-RADIUS)/(25*Math.sqrt(3)));
    let bestDistance=RADIUS+0.01;
    let elevation:number|undefined;
    for(let y=Math.max(0,row-1);y<=Math.min(map.height-1,row+1);y++) {
      const col=Math.round((point.x-25)/50-(y%2)/2);
      for(let x=Math.max(0,col-1);x<=Math.min(map.width-1,col+1);x++) {
        const cellKey=key({x,y});
        if(gaps.has(cellKey)||!heights.has(cellKey)) continue;
        const origin=center({x,y});
        const distance=Math.hypot(origin.x-point.x,origin.y-point.y);
        if(distance>=bestDistance) continue;
        bestDistance=distance;
        elevation=heights.get(cellKey);
      }
    }
    return elevation;
  }

  const wallGeometry=map.obstacles.flatMap(wall=>{
    const a={x:wall.from.x*10,y:wall.from.y*10}, b={x:wall.to.x*10,y:wall.to.y*10};
    const dx=b.x-a.x, dy=b.y-a.y, length=Math.hypot(dx,dy);
    const normal=length ? {x:-dy/length,y:dx/length} : {x:0,y:0};
    const z=wall.base_elevation_ft ?? 0, top=z+(wall.height_ft ?? 10);
    const along=(t:number,offset=0)=>({x:a.x+t*dx+offset*normal.x,y:a.y+t*dy+offset*normal.y});
    const solid=wall.kind==="wall"&&length>0;
    const count=Math.max(2,Math.ceil(length/18));

    if(cave && solid && (!wall.material || wall.material==="rock")) {
      // The raised surface already draws this wall if the whole segment hugs a cliff
      // and sits within its vertical span. Keep doors, windows and protruding walls.
      const samples=Array.from({length:count},(_,i)=>{
        const t=(i+.5)/count;
        const left=groundAt(along(t,22)), right=groundAt(along(t,-22));
        if(left===undefined||right===undefined) return undefined;
        if(Math.abs(left-right)<0.1||z<Math.min(left,right)-0.1||
          z+(wall.height_ft ?? 10)>Math.max(left,right)+0.1) return 0;
        return Math.sign(left-right);
      }).filter(value=>value!==undefined);
      if(samples.length>=2 && samples[0]!==0 && samples.every(sign=>sign===samples[0])) return [];
    }

    const depth=(cameraDepth(a)+cameraDepth(b))/2;
    const bottom=[project(a,z),project(b,z)];
    const seed=[...wall.id].reduce((sum,char)=>sum+char.charCodeAt(0),0);
    const thickness=cave?11:8;
    const front=cameraDepth(along(.5,thickness))>depth;
    const near=front ? thickness/2 : -thickness/2;
    const cutHeight=Math.min(top-z,cave?4:3.5);
    const faceAt=(t:number)=>project(along(t,near),z);
    const profile=Array.from({length:count+1},(_,i)=>{
      const t=i/count;
      const chip=cave ? [.05,.62,.18,.8,.38,.11,.52][(seed+i*5)%7] : 0;
      return {t,fullHeight:Math.max(z,top-chip),foot:faceAt(t)};
    });
    const nearEnd=cameraDepth(b)>cameraDepth(a) ? 1 : 0;

    return [{wall, draw(anchors:Point[]):ProjectedWall {
      if(!solid) {
        const crest=[project(a,top),project(b,top)];
        return {wall,depth,bottom,crest,face:points([...bottom,crest[1],crest[0]])};
      }

      // Keep the near rim low enough to read the room behind it. A second,
      // deeper cut follows the covered token or tactical point along the wall.
      const nearRim=anchors.length>0 && depth>middleDepth;
      let cut=false;
      const levels=profile.map(({t,fullHeight,foot})=>{
        const shoulder=Math.abs(t-.5)*2;
        const ordinary=nearRim ? Math.min(fullHeight,z+6.5+shoulder*1.8) : fullHeight;
        const crown=project(along(t,near),ordinary);
        let amount=0;
        for(const point of anchors) {
          if(point.y>foot.y+2||point.y<crown.y-5) continue;
          const proximity=Math.max(0,Math.min(1,(53-Math.abs(point.x-foot.x))/25));
          amount=Math.max(amount,proximity*proximity*(3-2*proximity));
        }
        cut ||= amount>.01 || ordinary<fullHeight;
        return ordinary + amount*(Math.min(ordinary,z+cutHeight)-ordinary);
      });
      const crest=profile.map(({t},i)=>project(along(t,near),levels[i]));
      const back=profile.map(({t},i)=>project(along(t,-near),levels[i]));
      const face=points([faceAt(0),faceAt(1),...[...crest].reverse()]);
      const endIndex=nearEnd===1 ? crest.length-1 : 0;
      const end=points([faceAt(nearEnd),project(along(nearEnd,-near),z),back[endIndex],crest[endIndex]]);
      return {wall,depth,bottom,crest,face,cap:points([...crest,...back.reverse()]),end,cut};
    }}];
  });
  const drawWalls=(anchors:Point[]=[])=>wallGeometry.map(({draw})=>draw(anchors));
  const walls=drawWalls();
  const sharedCorners=({from,to}:Stair)=>{
    const upperCorners=new Set(vertices(center(to)).map(cornerKey));
    return vertices(center(from)).filter(vertex=>upperCorners.has(cornerKey(vertex)));
  };
  const sameLevels=(a:Stair,b:Stair)=>height(a.from)===height(b.from)&&height(a.to)===height(b.to);
  const pending=(map.stair_edges ?? []).map(edge=>({edge,corners:sharedCorners(edge)}));
  const stairways=[];
  while(pending.length) {
    const first=pending.shift()!;
    const group=[first];
    for(const {corners} of group) {
      const ends=new Set(corners.map(cornerKey));
      for(let i=pending.length-1;i>=0;i--) {
        if(sameLevels(first.edge,pending[i].edge) && pending[i].corners.some(vertex=>ends.has(cornerKey(vertex)))) {
          group.push(...pending.splice(i,1));
        }
      }
    }
    const average=(end:"from"|"to")=>group.reduce((sum,{edge})=>{
      const p=center(edge[end]);
      return {x:sum.x+p.x/group.length,y:sum.y+p.y/group.length};
    },{x:0,y:0});
    const a=average("from"), b=average("to");
    const dx=b.x-a.x, dy=b.y-a.y, length=Math.hypot(dx,dy);
    const zStart=height(first.edge.from), zEnd=height(first.edge.to);
    const offsets=group.flatMap(row=>row.corners.map(p=>((p.x-a.x)*dy-(p.y-a.y)*dx)/length));
    const left=Math.min(-10,...offsets), right=Math.max(10,...offsets);
    const rail=(t:number,side:number,z:number)=>project({
      x:a.x+dx*t+dy/length*side,y:a.y+dy*t-dx/length*side,
    },z);
    const count=Math.max(3,Math.min(10,Math.ceil((zEnd-zStart)/1.35)));
    const steps=Array.from({length:count},(_,i)=>{
      const t=-.28+i*1.3/count, next=t+1.3/count;
      const bottom=zStart+(zEnd-zStart)*i/count, top=zStart+(zEnd-zStart)*(i+1)/count;
      return {
        top:points([rail(t,left,top),rail(t,right,top),rail(next,right,top),rail(next,left,top)]),
        riser:points([rail(t,left,bottom),rail(t,right,bottom),rail(t,right,top),rail(t,left,top)]),
      };
    });
    const region=tiles.find(t=>key(t.position)===key(first.edge.from))!.region;
    stairways.push({region,id:link(first.edge.from,first.edge.to),zStart,zEnd,steps});
  }
  const labels=[...new Map(map.regions.map(region=>[region.elevation_ft,region])).values()].map(region=>{
    const candidates=tiles.filter(tile=>tile.region===region).map(tile=>at(tile.position));
    const xs=candidates.map(p=>p.x), ys=candidates.map(p=>p.y);
    const minX=Math.min(...xs), minY=Math.min(...ys);
    const targetX=minX+(Math.max(...xs)-minX)*(region.elevation_ft>base ? .23 : .76);
    const targetY=minY+(Math.max(...ys)-minY)*.52;
    const position=candidates.reduce((best,p)=>
      Math.hypot(p.x-targetX,p.y-targetY)<Math.hypot(best.x-targetX,best.y-targetY) ? p : best);
    return {id:region.id, text:`${region.name} · ${region.elevation_ft>0?"+":""}${region.elevation_ft} 尺`,position};
  });
  const depth=(tile:typeof tiles[number])=>rotate(tile.origin).y*Math.cos(tilt)+tile.region.elevation_ft*10*scaleY;
  tiles.sort((a,b)=>depth(a)-depth(b));
  const surfaces = tiles.map(tile=>({
    ...tile,
    top:polygon(tile.position),
    faces:faces(tile),
    rim:rim(tile),
  }));
  return {width,height:heightPx, at, polygon, tiles:surfaces, walls, drawWalls, stairways, labels, floorTransform, depth: (p:Point)=>cameraDepth(center(p)), elevation:height};
}
