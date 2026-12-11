export const center = (p: {x:number;y:number}) => ({x:25+50*(p.x+(p.y%2)/2),y:50/Math.sqrt(3)+25*Math.sqrt(3)*p.y});
export const polygon = (p: {x:number;y:number}, inset=0) => {
  const c=center(p), r=50/Math.sqrt(3)-inset;
  return Array.from({length:6},(_,i)=>{const a=(-90+i*60)*Math.PI/180;return `${c.x+r*Math.cos(a)},${c.y+r*Math.sin(a)}`}).join(' ');
};
export const extent = (m:{width:number;height:number}) => ({width:m.width*50+25,height:100/Math.sqrt(3)+25*Math.sqrt(3)*(m.height-1)});
