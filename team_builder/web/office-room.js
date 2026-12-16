"use strict";

window.OfficeRoom = (() => {
const stageW=1100, stageH=664;
const project=(x,y,z=0)=>[454+(x-y)*.875,154+(x+y)*.435-z];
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
function face(ctx,pts,fill,stroke){
 polygon(ctx,pts.map(p=>project(...p)),fill,stroke);
}
function cuboid(ctx,x,y,z,w,d,h, colors){
 const x2=x+w,y2=y+d,top=z+h;
 face(ctx,[[x,y2,z],[x2,y2,z],[x2,y2,top],[x,y2,top]],colors[1]);
 face(ctx,[[x2,y,z],[x2,y2,z],[x2,y2,top],[x2,y,top]],colors[2]);
 face(ctx,[[x,y,top],[x2,y,top],[x2,y2,top],[x,y2,top]],colors[0]);
}
const wood=['#e8c396','#caa27b','#b68c69'], lightWood=['#f2d4a5','#d3ad84','#b99172'], white=['#f1edf5','#ccc2d9','#b3a6c8'], dark=['#674b83','#4e3965','#382948'], violet=['#c8b1e5','#a389c9','#8b71ae'];
function rng(i){return ((Math.sin(i*144.23+15.36)*10937.073)%1+1)%1}
function desk(ctx,x,y,colors=lightWood){
 const [sx,sy]=project(x+51,y+21);
 ellipse(ctx,sx,sy+7,70,20,'#4e2d651b');
 const legs=[[5,3],[88,5],[6,39],[88,39]];
 for(const [dx,dy] of legs) cuboid(ctx,x+dx,y+dy,0,7,7,49,dark);
 cuboid(ctx,x,y,47,101,54,10,colors);
 cuboid(ctx,x+17,y+11,57,25,15,2,white);
 cuboid(ctx,x+19,y+12,59,24,2,13,dark);
 face(ctx,[[x+20,y+14,60],[x+41,y+14,60],[x+41,y+14,70],[x+20,y+14,70]],'#a8b7de');
 face(ctx,[[x+23,y+14.4,63],[x+37,y+14.4,63],[x+37,y+14.4,64.5],[x+23,y+14.4,64.5]],'#f7f2db');
 cuboid(ctx,x+68,y+22,57,17,12,2,['#f7eee5','#d1bbc1','#c8b1b4']);
 cuboid(ctx,x+74,y+10,57,6,6,9,['#e99075','#d07161','#ab564b']);
}
function chair(ctx,x,y){
 const [px,py]=project(x,y);
 ellipse(ctx,px,py,23,9,'#3c27662b');
 cuboid(ctx,x-5,y-5,0,10,11,20,dark);
 cuboid(ctx,x-15,y-15,18,30,29,8,violet);
 cuboid(ctx,x-15,y+10,24,30,4,29,dark);
}
function plant(ctx,x,y,s=1){
 const [px,py]=project(x,y);
 ellipse(ctx,px,py+2,15*s,6*s,'#684e6728');
 const g=ctx.createLinearGradient(px-12*s,py,px+12*s,py);
 g.addColorStop(0,'#d37e70');g.addColorStop(1,'#eeb39b');
 polygon(ctx,[[px-11*s,py-19*s],[px+11*s,py-19*s],[px+8*s,py],[px-8*s,py]],g);
 ellipse(ctx,px,py-19*s,11*s,4*s,'#efc4a7');
 ellipse(ctx,px,py-20*s,8*s,2.7*s,'#765761');
 for(const [dx,dy,rot] of [[-9,-32,-.5],[8,-33,.85],[0,-43,.08],[-10,-47,-.51],[10,-45,.52]]){
  ctx.save();ctx.translate(px+dx*s,py+dy*s);ctx.rotate(rot);ellipse(ctx,0,0,5*s,13*s,'#706a92');ctx.restore();
 }
 line(ctx,[[px,py-21*s],[px,py-53*s]],'#6e648d',1.1*s)
}
function rug(ctx,x,y,w,d,fill,edge){
 face(ctx,[[x,y,1],[x+w,y,1],[x+w,y+d,1],[x,y+d,1]],fill,edge);
 face(ctx,[[x+7,y+7,1.4],[x+w-7,y+7,1.4],[x+w-7,y+d-7,1.4],[x+7,y+d-7,1.4]],null,edge);
}
let floorLayer;
function drawFloor(ctx){
 const walls=ctx.createLinearGradient(230,60,890,440);walls.addColorStop(0,'#cfc0e4');walls.addColorStop(1,'#9b86b4');
 const rightWall=ctx.createLinearGradient(450,0,940,290);rightWall.addColorStop(0,'#f2e3eb');rightWall.addColorStop(1,'#ddcce8');
 const floor=ctx.createLinearGradient(170,140,960,590);floor.addColorStop(0,'#eee3e8');floor.addColorStop(.50,'#e8d4d9');floor.addColorStop(1,'#c6b0cf');
 const shadow=ctx.createRadialGradient(558,471,36,565,467,490);
 shadow.addColorStop(0,'#49306346');shadow.addColorStop(.62,'#49306330');shadow.addColorStop(1,'#49306300');
 ctx.save();ctx.translate(0,68);ctx.fillStyle=shadow;ctx.beginPath();ctx.ellipse(568,421,493,173,.01,0,Math.PI*2);ctx.fill();ctx.restore();
 cuboid(ctx,0,0,-22,650,433,22,[floor,'#9f81b6','#776697']);
 face(ctx,[[0,0,0],[0,432,0],[0,432,133],[0,0,150]],walls);
 face(ctx,[[0,0,0],[650,0,0],[650,0,135],[0,0,150]],rightWall);
 face(ctx,[[0,0,150],[650,0,135],[650,4,135],[1,4,150]],'#fff6eb');
 face(ctx,[[0,0,150],[0,432,133],[4,432,133],[4,0,150]],'#e9d7e9');
 face(ctx,[[0,0,0],[650,0,0],[650,0,8],[0,0,8]],'#b295b4');
 face(ctx,[[0,0,0],[0,432,0],[0,432,9],[0,0,9]],'#a286b5');
 for(let y=19;y<420;y+=25) face(ctx,[[1,y,0],[649,y,0],[649,y+.8,0],[1,y+.8,0]],'#8065922f');
 for(let y=19;y<420;y+=25)for(let x=(y%3)*30+12;x<635;x+=123) face(ctx,[[x,y,0],[x+.9,y,0],[x+.9,y+25,0],[x,y+25,0]],'#80659222');
 for(let i=0;i<460;i++){const x=rng(i+1300)*650,y=rng(i+32)*430;const [p,q]=project(x,y);ellipse(ctx,p,q,.6+rng(i+4)*.7,.4,'#fff6ea65')}
 face(ctx,[[34,1,26],[281,1,26],[281,1,118],[34,1,122]],'#a991b8');
 const window=ctx.createLinearGradient(457,54,653,212);window.addColorStop(0,'#f9e1c7');window.addColorStop(.53,'#e8d1e2');window.addColorStop(1,'#aab9df');
 face(ctx,[[39,2,32],[276,2,32],[276,2,113],[39,2,117]],window);
 face(ctx,[[42,2.3,33],[54,2.3,33],[197,2.3,114],[170,2.3,115]],'#faf3e258');
 face(ctx,[[116,2.4,33],[136,2.4,33],[244,2.4,114],[214,2.4,114]],'#fff5e459');
 for(const x of [94,155,216])face(ctx,[[x,3,31],[x+3.5,3,31],[x+3.5,3,118],[x,3,118]],'#9985b3');
 cuboid(ctx,36,0,23,245,11,6,['#fff0e8','#c9afca','#ac95b5']);
 face(ctx,[[40,4,.2],[257,4,.2],[440,251,.2],[220,233,.2]],'#fff0be3c');
 face(ctx,[[64,4,.3],[98,4,.3],[281,233,.3],[240,231,.3]],'#fff5d830');
 // Right pinboard and work labels.
 face(ctx,[[334,2,48],[439,2,48],[439,2,106],[334,2,108]],'#a487b0');
 face(ctx,[[339,3,52],[434,3,52],[434,3,102],[339,3,104]],'#f0d4bb');
 face(ctx,[[347,4,67],[374,4,67],[374,4,94],[347,4,95]],'#faf0d8');
 face(ctx,[[381,4,64],[426,4,64],[426,4,93],[381,4,94]],'#e39297');
 for(const y of [75,81,86])face(ctx,[[387,5,y],[419,5,y],[419,5,y+1.2],[387,5,y+1.2]],'#ac6372');
 // Left wall acoustic panels.
 for(const y of [92,149,204]) {
    face(ctx,[[2,y,36],[2,y+43,36],[2,y+43,109],[2,y,112]],'#836c9f');
    face(ctx,[[3,y+3,40],[3,y+40,40],[3,y+40,105],[3,y+3,108]],'#b297bf');
    for(let k=8;k<40;k+=6) face(ctx,[[4,y+k,42],[4,y+k+1,42],[4,y+k+1,104],[4,y+k,104]],'#886e9d52');
 }
 rug(ctx,47,54,181,126,'#b1a6d13e','#827caa59');
 rug(ctx,135,249,175,132,'#d8b6d26e','#ac7eac52');
 rug(ctx,405,51,158,174,'#e3b89755','#bc817960');
 rug(ctx,405,245,201,143,'#e7a89531','#ad708052');
 cuboid(ctx,15,250,0,61,84,49,white);
 cuboid(ctx,20,260,50,9,35,23,['#c29abb','#aa7f9e','#996f93']);
 cuboid(ctx,32,258,50,11,39,30,['#ebc9a3','#d9ac89','#c49a7e']);
 cuboid(ctx,45,263,50,9,42,25,violet);
 cuboid(ctx,60,262,50,7,39,17,dark);
 cuboid(ctx,588,24,0,44,77,54,wood);
 cuboid(ctx,595,29,56,31,22,10,white);
 cuboid(ctx,596,29,67,28,19,3,['#f6dfba','#cab397','#bda88d']);
 plant(ctx,598,74,1.02);plant(ctx,74,36,1.08);plant(ctx,95,379,1.0);
 // Two quiet glass partitions with tinted faces and purple metal rails.
 face(ctx,[[582,52,0],[582,199,0],[582,199,90],[582,52,90]],'#ddd1ed4d','#8d75ab');
 face(ctx,[[585,56,4],[585,193,4],[585,193,85],[585,56,85]],'#f5e7f447');
 face(ctx,[[586,103,7],[586,132,7],[586,185,87],[586,160,87]],'#faf1f668');
 for(let y of [52,125,198])cuboid(ctx,580,y,0,5,4,92,dark);
 cuboid(ctx,580,52,88,5,151,5,dark);
 plant(ctx,630,197,.88);
}
function setFloor(){
 if(floorLayer)return floorLayer;
 const layer=document.createElement('canvas');
 layer.width=stageW;layer.height=stageH;
 const context=layer.getContext('2d');
 if(!context)return null;
 drawFloor(context);
 floorLayer=layer;
 return floorLayer;
}

const stations = [
  {desk: [222, 222], stand: [210, 303], mark: "✳"},
  {desk: [84, 92], stand: [132, 106], chair: [188, 122], mark: "▲"},
  {desk: [490, 219], stand: [495, 302], chair: [551, 319], mark: "▦"},
  {desk: [430, 86], stand: [474, 106], chair: [530, 118], mark: "✦"},
];
const stationKeys = ["mira", "atlas", "rook", "vega"];
const center = [348, 207];
const mobile = matchMedia("(max-width:480px)");
const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");

function poses(seats) {
  const unassigned = new Set(stations);
  const positions = new Map();
  for (const seat of seats) {
    const station = stations[stationKeys.indexOf(ApolloCast.styleFor(seat))];
    if (unassigned.delete(station)) positions.set(seat.id, station);
  }
  for (const seat of seats) {
    if (positions.has(seat.id)) continue;
    const station = unassigned.values().next().value;
    if (station) {
      unassigned.delete(station);
      positions.set(seat.id, station);
    }
  }
  return positions;
}

function create(canvas, markers, onSelect) {
  const context = canvas.getContext("2d");
  if (!context) return null;
  let seats = [], signature = "", statusSignature = "", positions = new Map(), buttons = new Map();
  let selection, moving = new Map(), statuses = new Map(), frame;

  function paint(now = performance.now()) {
    context.clearRect(0, 0, stageW, stageH);
    const floor = setFloor();
    if (floor) context.drawImage(floor, 0, 0);
    else drawFloor(context);
    const objects = [];
    // Use the stable layout for this page, without drawing empty workstations.
    for (const station of positions.values()) {
      const [x, y] = station.desk;
      objects.push({depth: x + y + 72, paint: () => desk(context, x, y, station === stations[2] ? wood : lightWood)});
      if (station.chair) {
        const [cx, cy] = station.chair;
        objects.push({depth: cx + cy, paint: () => chair(context, cx, cy)});
      }
    }
    for (const seat of seats) {
      const station = positions.get(seat.id);
      const [x, y] = station.stand;
      const transition = moving.get(seat.id);
      let progress = transition && !reducedMotion.matches ? Math.min(1, (now - transition.at) / 1260) : 1;
      progress = Math.max(0, progress);
      if (progress === 1) moving.delete(seat.id);
      const start = transition?.from || center;
      const path = progress < .46 ?
        [start, center, progress / .46] : [center, station.stand, (progress - .46) / .54];
      const route = Math.max(0, path[2]);
      const cx = progress === 1 ? x : path[0][0] + (path[1][0] - path[0][0]) * route;
      const cy = progress === 1 ? y : path[0][1] + (path[1][1] - path[0][1]) * route;
      const [px, py] = project(cx, cy);
      const scale = station === stations[2] ? 1.13 : 1.02;
      const button = buttons.get(seat.id);
      button.style.left = 100 * px / stageW + "%";
      button.style.top = ((mobile.matches ? 8 : 5) + 100 * (py - 110 * scale) / 692) + "%";
      button.style.zIndex = selection === seat.id ? "4" : "2";
      objects.push({depth: cx + cy + 18, paint: () => {
        if (selection === seat.id || progress < 1) {
          const glow = context.createRadialGradient(px, py, 5, px, py, 47);
          glow.addColorStop(0, "#fff1c29c");
          glow.addColorStop(1, "#fff1c200");
          ellipse(context, px, py, 48, 19, glow);
          ellipse(context, px, py, 31, 13, null, "#713baf", 2);
        }
        ApolloCast.draw(context, seat, px, py, scale, progress < 1 ? progress * 4.7 : 0,
          progress === 1 && statuses.get(seat.id)?.state === "running");
      }});
    }
    objects.sort((a, b) => a.depth - b.depth).forEach(item => item.paint());
    cuboid(context, 465, 164, 0, 23, 29, 11, violet);
    cuboid(context, 468, 166, 12, 18, 24, 2, ["#fff0d4", "#e4c4aa", "#d5b098"]);
    plant(context, 604, 337, .92);
    frame = moving.size ? requestAnimationFrame(paint) : undefined;
  }

  function redraw() {
    if (frame !== undefined) cancelAnimationFrame(frame);
    paint();
  }

  mobile.addEventListener("change", redraw);
  reducedMotion.addEventListener("change", redraw);

  return {
    show(next, selected, nextStatuses) {
      const key = JSON.stringify(next.map(seat => [seat.id, seat.name, seat.role]));
      const statusKey = JSON.stringify([...nextStatuses]);
      if (key === signature && selected === selection && statusKey === statusSignature) return;
      selection = selected;
      statuses = nextStatuses;
      statusSignature = statusKey;
      if (key !== signature) {
        const focused = [...buttons].find(([, button]) => button === document.activeElement)?.[0];
        seats = next;
        signature = key;
        positions = poses(seats);
        moving.clear();
        buttons = new Map(seats.map(seat => {
          const button = document.createElement("button");
          button.type = "button";
          button.className = "seat";
          button.dataset.seat = seat.id;
          const mark = document.createElement("span");
          mark.setAttribute("aria-hidden", "true");
          mark.textContent = positions.get(seat.id).mark;
          const label = document.createElement("span");
          label.className = "seat-name";
          label.textContent = seat.name;
          button.append(mark, label);
          button.addEventListener("click", () => onSelect(seat.id, button));
          return [seat.id, button];
        }));
        markers.replaceChildren(...buttons.values());
        buttons.get(focused)?.focus({preventScroll: true});
      }
      for (const seat of seats) {
        const button = buttons.get(seat.id);
        const status = statuses.get(seat.id);
        const label = [seat.name, status?.label, status?.returned && "Returned for changes"].filter(Boolean).join(" · ");
        button.dataset.state = status?.state || "";
        button.toggleAttribute("data-returned", Boolean(status?.returned));
        button.title = label;
        button.setAttribute("aria-label", label);
        button.setAttribute("aria-pressed", seat.id === selection);
      }
      redraw();
    },
    walk(receiver, sender) {
      if (reducedMotion.matches || !positions.has(receiver)) return;
      moving.set(receiver, {at: performance.now(), from: positions.get(sender)?.stand});
      redraw();
    },
    stop() {
      moving.clear();
      redraw();
    },
  };
}

return {create};
})();
