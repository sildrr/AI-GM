import { useLayoutEffect, useRef, useState, type PointerEvent, type ReactNode } from "react";
import { Grid2X2, Layers, LocateFixed, Maximize, Minus, Plus, RotateCcw, RotateCw } from "lucide-react";

type Point = {x:number; y:number};
const zoomSteps = [1, 1.5, 2, 3, 4, 6, 8, 12];

export function BattleMapViewport({width,height,focus,showGrid,onToggleGrid,cutWalls,onToggleWalls,rotation,rotationFocus,onRotate,onLeave,children}:{
  width:number; height:number; focus?:Point; showGrid:boolean; onToggleGrid:()=>void; cutWalls:boolean; onToggleWalls?:()=>void; onLeave:()=>void; children:ReactNode;
  rotation:number; rotationFocus?:Point; onRotate:(degrees:number)=>void;
}) {
  const viewport = useRef<HTMLDivElement>(null);
  const svg = useRef<SVGSVGElement>(null);
  const drag = useRef<{id:number; x:number; y:number; left:number; top:number; moved:boolean} | null>(null);
  const suppressClick = useRef(false);
  const nextCenter = useRef<Point | undefined>(undefined);
  const followRotation = useRef(false);
  const [zoomIndex,setZoomIndex] = useState(0);
  const [fit,setFit] = useState(0);
  const [dragging,setDragging] = useState(false);
  const zoom = zoomSteps[zoomIndex];

  useLayoutEffect(() => {
    const element = viewport.current!;
    const measure = () => setFit(Math.min(element.clientWidth / width, element.clientHeight / height));
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  },[width,height]);

  function panTo(point:Point) {
    const element = viewport.current!;
    const rect = svg.current!.getBoundingClientRect(), frame = element.getBoundingClientRect();
    element.scrollLeft += rect.left - frame.left + point.x * rect.width / width - element.clientWidth / 2;
    element.scrollTop += rect.top - frame.top + point.y * rect.height / height - element.clientHeight / 2;
  }

  useLayoutEffect(() => {
    if (!nextCenter.current) return;
    panTo(nextCenter.current);
    nextCenter.current = undefined;
  },[zoom]);

  useLayoutEffect(() => {
    if (!followRotation.current) return;
    const element = viewport.current!;
    const resizedFit = Math.min(element.clientWidth / width, element.clientHeight / height);
    if (resizedFit !== fit) return;
    followRotation.current = false;
    if (zoomIndex > 0) panTo(rotationFocus ?? focus ?? {x:width/2,y:height/2});
  },[rotation,fit,width,height,zoomIndex,rotationFocus,focus]);

  function rotateTo(degrees:number) {
    followRotation.current = true;
    onLeave();
    onRotate((degrees+360)%360);
  }

  function changeZoom(index:number, center?:Point) {
    if (index === zoomIndex) return;
    const element = viewport.current!;
    const rect = svg.current!.getBoundingClientRect(), frame = element.getBoundingClientRect();
    if (center) nextCenter.current = center;
    else if (rect.width && rect.height) nextCenter.current = {
      x:(frame.left + element.clientWidth / 2 - rect.left) * width / rect.width,
      y:(frame.top + element.clientHeight / 2 - rect.top) * height / rect.height,
    };
    onLeave();
    setZoomIndex(index);
  }

  function startDrag(event:PointerEvent<HTMLDivElement>) {
    if (!event.isPrimary || event.button !== 0) return;
    suppressClick.current = false;
    const element = event.currentTarget;
    if (event.pointerType === "touch" || zoomIndex === 0) return;
    drag.current = {id:event.pointerId,x:event.clientX,y:event.clientY,
      left:element.scrollLeft,top:element.scrollTop,moved:false};
  }

  function moveDrag(event:PointerEvent<HTMLDivElement>) {
    const start = drag.current;
    if (!start || start.id !== event.pointerId) return;
    const dx = event.clientX - start.x, dy = event.clientY - start.y;
    if (!start.moved) {
      if (Math.hypot(dx,dy) < 5) return;
      start.moved = true;
      suppressClick.current = true;
      event.currentTarget.setPointerCapture(event.pointerId);
      setDragging(true);
      onLeave();
    }
    event.currentTarget.scrollLeft = start.left - dx;
    event.currentTarget.scrollTop = start.top - dy;
  }

  function endDrag(event:PointerEvent<HTMLDivElement>) {
    if (drag.current?.id !== event.pointerId) return;
    drag.current = null;
    setDragging(false);
  }

  return <>
    <div className="combat-map-toolbar" role="group" aria-label="地图视图">
      <button type="button" aria-label="缩小地图" title="缩小地图" disabled={zoomIndex===0} onClick={()=>changeZoom(zoomIndex-1)}><Minus size={16}/></button>
      <output aria-label="地图缩放比例">{Math.round(zoom*100)}%</output>
      <button type="button" aria-label="放大地图" title="放大地图" disabled={zoomIndex===zoomSteps.length-1} onClick={()=>changeZoom(zoomIndex+1)}><Plus size={16}/></button>
      <button type="button" title="适应窗口" disabled={zoomIndex===0} onClick={()=>changeZoom(0)}><Maximize size={15}/>全图</button>
      <button type="button" aria-label="显示地格与标高" aria-pressed={showGrid} onClick={onToggleGrid}><Grid2X2 size={15}/></button>
      {onToggleWalls && <button type="button" aria-label="自动剖切墙体" aria-pressed={cutWalls}
        title={cutWalls?"显示完整墙体":"自动剖切挡住棋子与路线的墙体"}
        onClick={onToggleWalls}><Layers size={15}/><span>{cutWalls?"剖切":"全高"}</span></button>}
      <div className="combat-camera-rotation" role="group" aria-label="水平旋转视角">
        <button type="button" aria-label="向左旋转视角" title="向左旋转 45°" onClick={()=>rotateTo(rotation-45)}><RotateCcw size={15}/></button>
        <button type="button" aria-label="重置视角" title="恢复初始朝向" disabled={rotation===0} onClick={()=>rotateTo(0)}>{rotation}°</button>
        <button type="button" aria-label="向右旋转视角" title="向右旋转 45°" onClick={()=>rotateTo(rotation+45)}><RotateCw size={15}/></button>
      </div>
      {focus && <button type="button" onClick={()=>{
        if (zoomIndex===0) changeZoom(2,focus);
        else panTo(focus);
      }}><LocateFixed size={15}/>定位当前单位</button>}
    </div>
    <div ref={viewport} className={"combat-map-viewport"+(zoomIndex ? " zoomed" : "")+(dragging ? " dragging" : "")}
      style={{aspectRatio:`${width} / ${height}`}} role="region" aria-label="战场视口" tabIndex={0}
      onPointerDown={startDrag} onPointerMove={moveDrag} onPointerUp={endDrag} onPointerCancel={endDrag}
      onLostPointerCapture={endDrag} onPointerLeave={event=>{if (!drag.current?.moved) endDrag(event); onLeave();}}
      onClickCapture={event=>{
        if (!suppressClick.current || event.detail===0) return;
        suppressClick.current = false;
        event.stopPropagation();
        event.preventDefault();
      }} onScroll={onLeave}>
      <div className="combat-map-surface" style={fit ? {width:width*fit*zoom,height:height*fit*zoom} : undefined}>
        <svg ref={svg} className={`combat-board ${showGrid?"":"hide-grid"}`} viewBox={`0 0 ${width} ${height}`}
          style={fit ? {width:width*fit*zoom,height:height*fit*zoom} : {width:"100%"}}
          role="group" aria-label="六边形战场">
          {children}
        </svg>
      </div>
    </div>
  </>;
}
