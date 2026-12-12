import { expect, test } from "vitest";
import { raisedBoard, type RaisedMap } from "../src/battle/raised-board";

test("uses the cliff surface for buried cave walls and preserves separate obstacles", () => {
  const map:RaisedMap = {
    width:9,height:9,
    regions:[
      {id:"floor",name:"低地",elevation_ft:0,runs:Array.from({length:6},(_,y)=>[y,0,9])},
      {id:"ledge",name:"高台",elevation_ft:10,runs:[[6,0,9],[7,0,9],[8,0,9]]},
    ],
    obstacles:[
      {id:"shelf",name:"岩台石崖",kind:"wall",from:{x:0,y:26.7},to:{x:28.8,y:26.7},height_ft:10,is_open:false},
      {id:"mouth",name:"窄口西壁",kind:"wall",from:{x:0,y:13.6},to:{x:18.8,y:13.6},height_ft:20,is_open:false},
      {id:"parapet",name:"顶层围栏",kind:"wall",from:{x:5,y:26.7},to:{x:15,y:26.7},height_ft:13,is_open:false},
      {id:"door",name:"岩台门",kind:"door",from:{x:28.8,y:26.7},to:{x:35.2,y:26.7},height_ft:10,is_open:true},
    ],
    stair_edges:[{from:{x:5,y:5},to:{x:6,y:6}}],
  };

  const board=raisedBoard(map,true);
  expect(board.walls.map(row=>row.wall.id)).toEqual(["mouth","parapet","door"]);
  expect(board.walls[0].crest.length).toBeGreaterThan(2);
  expect(board.walls[2].wall.is_open).toBe(true);
  expect(board.stairways).toHaveLength(1);
  expect(map.obstacles).toHaveLength(4);
  expect(raisedBoard(map).walls).toHaveLength(4);
});

test("cuts only the portion of a full-height wall that covers a visible anchor", () => {
  const board=raisedBoard({
    width:9,height:6,
    regions:[{id:"floor",name:"地面",elevation_ft:0,runs:Array.from({length:6},(_,y)=>[y,0,9])}],
    obstacles:[{id:"wall",name:"墙",kind:"wall",from:{x:2.5,y:13},to:{x:42.5,y:13},height_ft:18,is_open:false}],
  });
  const full=board.walls[0];
  const middle=Math.floor(full.crest.length/2);
  const covered={x:full.crest[middle].x,y:full.crest[middle].y+25};
  const [cut]=board.drawWalls([covered]);
  expect(full.cut).toBe(false);
  expect(full.cap).toBeTruthy();
  expect(full.end).toBeTruthy();
  expect(cut.cut).toBe(true);
  expect(cut.crest[middle].y).toBeGreaterThan(full.crest[middle].y+50);
  expect(cut.crest[0]).toEqual(full.crest[0]);
  expect(cut.crest.at(-1)).toEqual(full.crest.at(-1));
  expect(board.drawWalls([{x:covered.x+1000,y:covered.y}])[0]).toEqual(full);
});

test("horizontal rotation preserves the camera pitch and altitude scale", () => {
  const map:RaisedMap={
    width:4,height:4,
    regions:[{id:"floor",name:"地面",elevation_ft:0,runs:[[0,0,4],[1,0,4],[2,0,4],[3,0,4]]}],
    obstacles:[],
  };
  const original=raisedBoard(map);
  const rotated=raisedBoard(map,false,90);
  const cell={x:1,y:1};
  const offset=(board:ReturnType<typeof raisedBoard>)=>board.at(cell).y-board.at(cell,10).y;
  expect(offset(rotated)).toBeCloseTo(offset(original));
  expect(rotated.at(cell,10).x).toBeCloseTo(rotated.at(cell).x);
  expect(rotated.polygon(cell)).not.toEqual(original.polygon(cell));
});
