"use strict";

// Cast from the Apollo Cast Live Office study. Clothes and accessories encode identity;
// a view may change the pose without changing the counterpart in the roster.
window.ApolloCast = (() => {
const characters = {
  mira: {cloth:"#9279cc", light:"#bda8ee", shade:"#584082", skin:"#c68868", hair:"#4f304b", background:"#dfd4f4"},
  atlas: {cloth:"#618bc3", light:"#9ac4eb", shade:"#3a578a", skin:"#ecad83", hair:"#9c543b", background:"#d7e4f3"},
  rook: {cloth:"#ed7859", light:"#ffaf8b", shade:"#a34347", skin:"#b16d4c", hair:"#2e253b", background:"#f3d7cb"},
  vega: {cloth:"#d4a958", light:"#f0d189", shade:"#8b6935", skin:"#d89c77", hair:"#4a3149", background:"#f2e3bc"},
};
const delivery = {"coordinator-1":"mira", "worker-2":"atlas", "worker-3":"rook", "reviewer-4":"vega"};
const roleLooks = {coordinator:["mira"], "sub-orchestrator":["mira","atlas"], worker:["atlas","rook"], reviewer:["vega"]};
const alternateCoats = [
  {cloth:"#815ea2", light:"#c2a1dd", shade:"#56406e", background:"#e9d9f2"},
  {cloth:"#a24d68", light:"#d88da3", shade:"#682e48", background:"#f1d9e6"},
  {cloth:"#6d68ae", light:"#aba5ed", shade:"#453e7f", background:"#e2dcf6"},
  {cloth:"#4c7c9d", light:"#8fc2df", shade:"#325473", background:"#d9e9ef"},
  {cloth:"#ab6748", light:"#df9f79", shade:"#70432f", background:"#f3dfd1"},
  {cloth:"#685a7e", light:"#b2a0cd", shade:"#423852", background:"#e7e0ed"},
];
function signature(id) {
  let hash = 2166136261;
  for (const char of id) hash = Math.imul(hash ^ char.codePointAt(0), 16777619);
  return hash >>> 0;
}
function styleFor(seat) {
  if (Object.hasOwn(delivery, seat.id)) return delivery[seat.id];
  const options = roleLooks[seat.role] || roleLooks.worker;
  return options[signature(seat.id || "") % options.length];
}
function lookFor(seat) {
  const base = characters[styleFor(seat)];
  if (Object.hasOwn(delivery, seat.id)) return {...base};
  return {...base, ...alternateCoats[signature(seat.id || "") % alternateCoats.length]};
}
function polygon(ctx, points, fill, stroke, width=1){
 ctx.beginPath();points.forEach(([x,y],i)=>i?ctx.lineTo(x,y):ctx.moveTo(x,y));ctx.closePath();
 if(fill){ctx.fillStyle=fill;ctx.fill()}
 if(stroke){ctx.lineWidth=width;ctx.strokeStyle=stroke;ctx.stroke()}
}
function ellipse(ctx,x,y,rx,ry,fill,stroke,line=1){
 ctx.beginPath();ctx.ellipse(x,y,rx,ry,0,0,Math.PI*2);
 if(fill){ctx.fillStyle=fill;ctx.fill()}
 if(stroke){ctx.strokeStyle=stroke;ctx.lineWidth=line;ctx.stroke()}
}
function round(ctx,x,y,w,h,r,fill,stroke,width=1){
 ctx.beginPath();ctx.roundRect(x,y,w,h,r);
 if(fill){ctx.fillStyle=fill;ctx.fill()}
 if(stroke){ctx.strokeStyle=stroke;ctx.lineWidth=width;ctx.stroke()}
}
function line(ctx,pts,color,width=1){
 ctx.beginPath();pts.forEach(([x,y],i)=>i?ctx.lineTo(x,y):ctx.moveTo(x,y));
 ctx.strokeStyle=color;ctx.lineWidth=width;ctx.lineCap='round';ctx.lineJoin='round';ctx.stroke()
}
function draw(ctx, seat, px, py, s = 1, step = 0, task = false) {
 const id = styleFor(seat);
 const a = lookFor(seat);
 ctx.save();ctx.translate(px,py);ctx.scale(s,s);
 const hop=step?Math.sin(step*Math.PI*2)*2:0;
 ellipse(ctx,0,0,23,7,'#4e2e6235');
 ctx.translate(0,hop);
 const swing=step?Math.sin(step*Math.PI*2)*5:0;
 line(ctx,[[-8,-26],[-8-swing,-8]],'#49394f',8);line(ctx,[[8,-26],[8+swing,-8]],'#49394f',8);
 ellipse(ctx,-8-swing,-3,7,4,'#342642');ellipse(ctx,8+swing,-3,7,4,'#342642');
 const body=ctx.createLinearGradient(-22,-40,17,-20);body.addColorStop(0,a.light);body.addColorStop(.43,a.cloth);body.addColorStop(1,a.shade);
 round(ctx,-19,-52,38,31,10,body,'#4b30454a',1);
 round(ctx,-15,-48,28,14,[6,5,2,2],a.cloth);
 line(ctx,[[-16,-46],[-20-swing/2,-30],[-14-swing,-25]],a.shade,7);
 line(ctx,[[17,-46],[21+swing/2,-31],[16+swing,-27]],a.shade,7);
 ellipse(ctx,-14-swing,-25,4.5,4.5,a.skin);ellipse(ctx,16+swing,-27,4.5,4.5,a.skin);
 if(id==='rook'){
    polygon(ctx,[[-9,-52],[-3,-46],[3,-46],[9,-52],[12,-45],[7,-41],[-7,-41],[-12,-45]],'#ffcea1');
    round(ctx,5,-39,8,4,1,'#ffdcac');
 }else if(id==='mira'){
    line(ctx,[[-8,-51],[-2,-44],[6,-44],[11,-52]],'#e5c9ed',2.7);
    ellipse(ctx,9,-39,2.5,2.5,'#f6cbb0');
 }else if(id==='atlas'){
    line(ctx,[[2,-50],[-1,-38]],'#c1dff2',2);
    round(ctx,-11,-41,7,4,1,'#d6e5ec');
 }else{
    line(ctx,[[-11,-50],[-4,-42],[0,-45],[4,-42],[11,-50]],'#f9ddb1',3);
    round(ctx,-2,-45,4,13,1,'#865773');
 }
 round(ctx,-5,-57,10,8,3,a.skin);
 if(id==='mira'){ellipse(ctx,-12,-87,11,11,a.hair);ellipse(ctx,9,-87,11,10,a.hair)}
 ellipse(ctx,-18,-69,4,5,a.skin);ellipse(ctx,18,-69,4,5,a.skin);
 const faceGradient=ctx.createLinearGradient(-14,-90,20,-61);
 faceGradient.addColorStop(0,a.skin);faceGradient.addColorStop(.38,a.skin);faceGradient.addColorStop(1,'#8b4b413d');
 round(ctx,-18,-91,36,35,[14,13,14,15],a.skin,'#4f30473d',1);
 round(ctx,-18,-91,36,35,[14,13,14,15],faceGradient);
 if(id==='rook'){
    round(ctx,-19,-94,38,19,[14,13,4,3],a.hair);
    polygon(ctx,[[-18,-80],[-15,-69],[-11,-83],[1,-81],[13,-85],[16,-71],[20,-80],[18,-90]],a.hair);
    line(ctx,[[-13,-87],[-7,-89],[.5,-89]],'#65526e',2);
 }else if(id==='mira'){
    polygon(ctx,[[-19,-83],[-12,-93],[5,-94],[15,-89],[20,-78],[15,-72],[10,-80],[0,-84],[-8,-80],[-17,-74]],a.hair);
    ellipse(ctx,-13,-81,3.3,4.5,'#f2bf95');
    ellipse(ctx,13,-65,2.4,2.4,'#f3cf9a');
 }else if(id==='atlas'){
    round(ctx,-18,-94,35,17,[13,13,4,3],a.hair);
    polygon(ctx,[[-18,-84],[-13,-74],[-10,-83],[4,-79],[14,-83],[18,-79],[18,-88]],a.hair);
    for(let i=0;i<4;i++) ellipse(ctx,-12+i*6,-88+i*.3,4.5,4.3,'#b36c4b');
 }else{
    round(ctx,-17,-94,34,17,[13,10,4,4],a.hair);
    ellipse(ctx,4,-88,14,7,'#674052');
    polygon(ctx,[[-18,-87],[-16,-73],[-9,-82],[13,-86],[18,-81],[18,-89]],a.hair);
 }
 if(id==='vega'||id==='atlas'){
   round(ctx,-14,-75,13,10,3,null,id==='vega'?'#4b314d':'#6d5368',1.7);
   round(ctx,1,-75,13,10,3,null,id==='vega'?'#4b314d':'#6d5368',1.7);
   line(ctx,[[-1,-71],[1,-71]],'#4b314d',1.5);
 }
 ellipse(ctx,-7,-70,1.7,2.2,'#342537');ellipse(ctx,7,-70,1.7,2.2,'#342537');
 line(ctx,[[-3,-63],[0,-62],[3,-63]],'#754643',1.3);
 if(task){
    ctx.save();ctx.translate(id==='vega'?6:4,-31);ctx.rotate(id==='atlas'?-.23:-.14);
    const material=id==='atlas'?'#fff2d5':id==='mira'?'#bfacd3':'#f3deba';
    round(ctx,-10,-9,22,17,2,material,'#756083',1.1);
    if(id==='atlas'){
      line(ctx,[[-9,-7],[1,-.3],[11,-7]],'#b99583',1);
    }else{
      if(id!=='mira')round(ctx,-3,-10,8,4,1,'#b48993');
      line(ctx,[[-5,-1],[7,-1]],'#998499',1);
      line(ctx,[[-5,2],[5,2]],'#998499',1);
    }
    ellipse(ctx,-10,4,3.1,3.2,a.skin);ellipse(ctx,11,3,3.1,3.2,a.skin);
    ctx.restore()
 }
 ellipse(ctx,-11,-65,2.3,1.4,'#e98b7d8f');ellipse(ctx,11,-65,2.3,1.4,'#e98b7d8f');
 ctx.restore();
}

function portrait(seat) {
  const mark = document.createElement("span");
  mark.className = "identity";
  mark.dataset.cast = styleFor(seat);
  mark.setAttribute("aria-hidden", "true");

  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = 128;
  const ctx = canvas.getContext("2d");
  if (ctx) {
    const background = ctx.createLinearGradient(6, 0, 122, 128);
    background.addColorStop(0, "#fff4e7");
    background.addColorStop(1, lookFor(seat).background);
    ctx.fillStyle = background;
    ctx.fillRect(0, 0, 128, 128);
    ellipse(ctx, 85, 38, 46, 46, "#ffffff50");
    draw(ctx, seat, 64, 205, 2.02);
    mark.append(canvas);
  }
  return mark;
}
return Object.freeze({styleFor, lookFor, draw, portrait});
})();
