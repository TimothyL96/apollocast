/* Typed architecture draft editor. Server preview validates every semantic edit. */
(function (root) {
  "use strict";
  const kinds = ["share", "request", "reply", "delegate", "observe"];
  const behaviors = ["report", "edit", "check", "observe"];
  const events = ["attempt-started", "attempt-dispatched", "attempt-passed", "attempt-failed", "attempt-cancelled",
    "attempt-interrupted", "attempt-lease-unconfirmed", "attempt-deferred", "job-blocked", "job-skipped"];
  const copy = value => JSON.parse(JSON.stringify(value));
  const initial = () => ({version:1, groups:[], edges:[]});
  function nextId(items, prefix) {
    let i = 1;
    const used = new Set(items.map(item => item.id));
    while (used.has(prefix + i)) i++;
    return prefix + i;
  }
  function appendSeat(team, role, parent=null) {
    const used=new Set([...team.nodes,...(team.architecture?.groups || [])].map(item=>item.id));
    let id;
    do { id=role+"-"+team.next_id++; } while(used.has(id));
    team.nodes.push({id,role,parent,name_mode:"id",name:"",instructions:"",note:"",scope:"",needs:[],tools:[],settings:{}});
    return id;
  }
  function connection(architecture, source, target, kind, pass_on) {
    if (!source || !target || source === target) throw Error("Choose different source and target endpoints.");
    const result = copy(architecture);
    const add = (a, b, k, p) => result.edges.push({id:nextId(result.edges,"edge-"), source:a, target:b, kind:k, pass_on:p});
    if (kind === "both") { add(source,target,"share",pass_on); add(target,source,"share",pass_on); }
    else if (kind === "exchange") { add(source,target,"request",pass_on); add(target,source,"reply",pass_on); }
    else if (kinds.includes(kind)) add(source,target,kind,kind === "observe" ? "none" : pass_on);
    else throw Error("Unknown connection type");
    return result;
  }
  function references(team, id) {
    const a = team.architecture;
    return !!a && (a.edges.some(e => e.source === id || e.target === id) || a.groups.some(g => g.members.includes(id)) ||
      (a.observers || []).some(o => o.seat === id));
  }
  // Positions are deliberately derived, never an authority or configuration field.
  function observerChannels(architecture, seat) {
    const groups=new Set();
    let group=architecture.groups.find(item=>item.members.includes(seat));
    while (group && !groups.has(group.id)) {
      groups.add(group.id);
      group=architecture.groups.find(item=>item.id===group.parent);
    }
    return architecture.edges.filter(edge=>edge.kind==="observe" && (edge.target===seat || groups.has(edge.target)));
  }
  function layoutOrder(ids, order = []) {
    const remaining = new Set(ids);
    const retained = order.filter(id => remaining.delete(id));
    return retained.concat([...remaining]);
  }
  function positions(ids, columns = 3) {
    return ids.map((id,i) => ({id,x:90 + 180*(i%columns),y:45+90*Math.floor(i/columns)}));
  }
  // A bounded diagram is only a projection. All endpoint selectors and the
  // complete connection list retain their original identities and semantics.
  function diagramPage(endpoints, lines, query = "", page = 0, limit = 18) {
    const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
    const matched = endpoints.filter(([id,label]) => words.every(word => `${id} ${label}`.toLowerCase().includes(word)));
    const pages = Math.max(1, Math.ceil(matched.length / limit));
    const index = Math.max(0, Math.min(pages - 1, page));
    const visible = matched.slice(index * limit, (index + 1) * limit);
    const ids = new Set(visible.map(([id]) => id));
    const shown = lines.filter(e => ids.has(e.source) && ids.has(e.target));
    return {visible, matched:matched.length, pages, index, shown, omitted:lines.length-shown.length};
  }
  function relationships(team) {
    return [...team.nodes.filter(n=>n.parent).map(n=>({source:n.parent,target:n.id,kind:"organization"})),
      ...team.nodes.flatMap(n=>(n.needs||[]).map(id=>({source:id,target:n.id,kind:"dependencies"}))),
      ...team.architecture.groups.flatMap(g=>[...(g.parent?[{source:g.parent,target:g.id,kind:"membership"}]:[]),
        ...g.members.map(id=>({source:g.id,target:id,kind:"membership"}))]), ...team.architecture.edges];
  }
  function history() {
    let past = [], future = [], expected = null, key = null;
    const signature = team => JSON.stringify(team);
    function sync(id, team) {
      if (id !== key || expected !== signature(team)) { past = []; future = []; }
      key = id; expected = signature(team);
    }
    return {sync, record(before, after) { past.push(copy(before)); if(past.length>30)past.shift(); future=[]; expected=signature(after); },
      canUndo:() => !!past.length, canRedo:() => !!future.length,
      async move(direction, current, apply) {
        const from = direction === "undo" ? past : future, to = direction === "undo" ? future : past;
        if (!from.length || signature(current) !== expected) return false;
        const result = await apply(copy(from[from.length-1]));
        if (!result) return false;
        from.pop(); to.push(copy(current)); expected = signature(result); return true;
      }};
  }
  const element = (tag,text,cls) => { const el=document.createElement(tag); if(text!==undefined) el.textContent=text; if(cls) el.className=cls; return el; };
  const button = (text,fn) => {const el=element("button",text); el.type="button"; el.onclick=fn; return el;};
  function field(host,label,control) {const row=element("label",label,"field");row.append(control);host.append(row);return control;}
  function select(host,label,items,value) {const el=element("select");for(const [key,name] of items)el.add(new Option(name,key));el.value=value;return field(host,label,el);}
  function text(host,label,value,max=80) {const el=element("input");el.value=value;el.maxLength=max;return field(host,label,el);}
  function checks(host,title,items,values) {
    const box=element("fieldset",undefined,"graph-checks");box.append(element("legend",title));
    const inputs=items.map(([id,label])=>{const el=element("input");el.type="checkbox";el.value=id;el.checked=values.includes(id);const row=element("label");row.append(el,document.createTextNode(" "+label));box.append(row);return el;});
    host.append(box);return ()=>inputs.filter(el=>el.checked).map(el=>el.value);
  }
  function panel(title) {const el=element("section",undefined,"graph-panel");el.append(element("h4",title));return el;}
  function roleRules(host, role = {}) {
    const details = element("details");
    details.append(element("summary", "Required input and limits"),
      element("p", "These rules can reject a plan. File access and tools still need separate approval.", "hint"));
    const required = select(details, "Required input for each task", [
      ["","No extra requirement"], ["source","Committed source"], ["dependency_outputs","Disclosed task results"],
      ["targeted_retrieval","Targeted retrieval"], ["observer_metadata","Observer metadata"],
      ["acceptance_observations","Blind acceptance evidence"]
    ], role.required_input || "");
    required.dataset.roleInput = "";
    const tool = text(details, "Required tool version for check-only roles", role.check_tool || "", 64);
    tool.placeholder = "scope-check@1.0.0";
    const jobs = text(details, "Maximum tasks per seat", role.max_jobs ?? "");
    const attempts = text(details, "Maximum attempts per task", role.max_attempts_per_job ?? "");
    jobs.dataset.roleJobs = "";
    attempts.dataset.roleAttempts = "";
    for (const input of [jobs, attempts]) {
      input.type = "number";
      input.min = 1;
      input.max = input === jobs ? 500 : 3;
    }
    details.open = Boolean(required.value || tool.value || jobs.value || attempts.value);
    host.append(details);
    return () => ({
      ...(required.value ? {required_input:required.value} : {}),
      ...(tool.value.trim() ? {check_tool:tool.value.trim()} : {}),
      ...(jobs.value ? {max_jobs:Number(jobs.value)} : {}),
      ...(attempts.value ? {max_attempts_per_job:Number(attempts.value)} : {})
    });
  }
  function render(host, team, options) {
    const {apply, name, selected, choose, report, undo, redo, canUndo, canRedo} = options;
    const state=options.state;
    host.replaceChildren();
    const a=team.architecture;
    if (!a) {
      host.append(element("p","Enable typed architecture to allow multiple roots, independent groups and explicit directed exchanges. Existing organization and dependencies are retained; cross-seat content becomes opt-in. Review all affected plans again."),
        button("Enable typed architecture",()=>apply({...copy(team),architecture:initial()})));
      if(canRedo)host.append(button("Redo graph edit",redo));
      return;
    }
    const endpoints=[...team.nodes.map(n=>[n.id,name(n)]),...a.groups.map(g=>[g.id,"Group: "+g.label])];
    const label=id=>endpoints.find(e=>e[0]===id)?.[1]||id;
    function edit(fn) {try {const next=copy(team);fn(next.architecture,next);apply(next);}catch(err){report(err.message);}}
    const toolbar=element("div",undefined,"graph-tools");
    const back=button("Undo graph edit",undo),forward=button("Redo graph edit",redo);back.disabled=!canUndo;forward.disabled=!canRedo;
    const layer=select(toolbar,"Diagram layer",[["all","All"],["organization","Reporting"],["dependencies","Seat prerequisites"],["membership","Group membership"],["channels","Channels"],["observe","Observation"]],state.layer||"all");
    layer.onchange=()=>{state.layer=layer.value;render(host,team,options);host.querySelector("[data-graph-layer]")?.focus();};layer.dataset.graphLayer="";
    toolbar.append(back,forward,button("Auto-arrange",()=>{
      state.order = [];
      state.compact = !state.compact;
      redraw();
    }));
    host.append(toolbar);
    host.append(element("p","Planned relationships only. Reporting, prerequisites and directed channels are independent. Connections do not grant tools, access or execution authority.","hint"));
    const shown=state.layer||"all", ids=endpoints.map(([id])=>id);
    const lines=relationships(team).filter(e=>shown==="all"||(shown==="channels"?kinds.includes(e.kind)&&e.kind!=="observe":shown===e.kind));
    const page=diagramPage(endpoints,lines,state.query||"",state.page||0);
    const search=element("form",undefined,"graph-tools"), query=text(search,"Find diagram endpoint",state.query||"",160);
    query.type="search";query.dataset.graphQuery="";
    const submit=button("Filter diagram",()=>{});submit.type="submit";search.append(submit);
    search.onsubmit=e=>{e.preventDefault();state.query=query.value;state.page=0;render(host,team,options);host.querySelector("[data-graph-query]")?.focus();};
    const prev=button("Previous endpoints",()=>{state.page=page.index-1;render(host,team,options);host.querySelector("[data-graph-query]")?.focus();});prev.disabled=page.index===0;
    const next=button("Next endpoints",()=>{state.page=page.index+1;render(host,team,options);host.querySelector("[data-graph-query]")?.focus();});next.disabled=page.index+1>=page.pages;
    search.append(prev,next);host.append(search,element("p",`${page.visible.length} visible of ${page.matched} matching / ${ids.length} total endpoints · Page ${page.index+1} of ${page.pages} · ${page.omitted} relationships outside this diagram. All channels remain in the connection list.`,"hint"));
    const svg=(tag,attrs)=>{const n=document.createElementNS("http://www.w3.org/2000/svg",tag);for(const [k,v] of Object.entries(attrs))n.setAttribute(k,String(v));return n;};
    const drawing=svg("svg",{role:"group","aria-label":"Planned architecture. Choose two endpoints to prepare a connection."});
    const layout=element("div",undefined,"graph-tools");
    const visibleIds=page.visible.map(([id])=>id);
    const moving=select(layout,"Diagram position",page.visible,visibleIds[0] || "");
    moving.dataset.diagramPosition="";
    const previous=button("Move earlier",()=>move(-1));
    const later=button("Move later",()=>move(1));
    const notice=element("span",undefined,"hint");
    notice.setAttribute("role","status");
    layout.append(previous,later,notice);
    host.append(layout);
    let first=null;
    function order() { return layoutOrder(visibleIds,state.order); }
    function refreshMovement() {
      const index=order().indexOf(moving.value);
      previous.disabled=index<1;
      later.disabled=index<0 || index===visibleIds.length-1;
      notice.textContent=index<0 ? "No endpoints" : "Position "+(index+1)+" of "+visibleIds.length+" in this view";
    }
    moving.onchange=refreshMovement;
    function move(delta) {
      const visible=order(), here=visible.indexOf(moving.value), other=visible[here+delta];
      if (here<0 || !other) return;
      const sequence=layoutOrder(ids,state.order);
      const i=sequence.indexOf(moving.value), j=sequence.indexOf(other);
      [sequence[i],sequence[j]]=[sequence[j],sequence[i]];
      state.order=sequence;
      redraw();
      moving.focus();
    }
    function connect(id) {
      if (selectedEdge) { notice.textContent="Choose New connection before selecting endpoints."; return; }
      if (!first || first===id) {
        first=first ? null : id;
        for (const item of drawing.querySelectorAll("g")) item.setAttribute("aria-pressed",String(item.dataset.endpoint===first));
        notice.textContent=first ? "From "+label(id)+". Choose a destination." : "Connection cancelled.";
        return;
      }
      source.value=first;
      target.value=id;
      first=null;
      for (const item of drawing.querySelectorAll("g")) item.setAttribute("aria-pressed","false");
      notice.textContent="Review the channel and content before adding.";
      source.focus();
    }
    function redraw() {
      const cols=state.compact?2:3;
      const pos=positions(order(),cols), lookup=new Map(pos.map(p=>[p.id,p]));
      drawing.replaceChildren();
      drawing.setAttribute("viewBox",`0 0 ${cols*180} ${Math.max(90,Math.ceil(pos.length/cols)*90)}`);
      const defs=svg("defs",{});const mark=svg("marker",{id:"graph-arrow",viewBox:"0 0 10 10",refX:9,refY:5,markerWidth:6,markerHeight:6,orient:"auto-start-reverse"});mark.append(svg("path",{d:"M0 0 L10 5 L0 10 Z",fill:"context-stroke"}));defs.append(mark);drawing.append(defs);
      for(const [i,e] of page.shown.entries()) {
        const p=lookup.get(e.source),q=lookup.get(e.target);if(!p||!q)continue;
        const dx=q.x-p.x,dy=q.y-p.y,d=Math.hypot(dx,dy)||1,ux=dx/d,uy=dy/d;
        const start=[p.x+ux*35,p.y+uy*25],end=[q.x-ux*39,q.y-uy*28],bend=12+(i%4)*5;
        const path=svg("path",{d:`M${start.join(" ")} Q${(p.x+q.x)/2-uy*bend} ${(p.y+q.y)/2+ux*bend} ${end.join(" ")}`,class:`graph-line graph-${e.kind}`,"marker-end":"url(#graph-arrow)"});const title=svg("title",{});title.textContent=`${label(e.source)} -> ${label(e.target)}: ${e.kind}`;path.append(title);drawing.append(path);
      }
      for(const p of pos) {
        const group=svg("g",{role:"button",tabindex:0,"aria-label":"Connect "+label(p.id),
          "aria-pressed":p.id===first,"data-endpoint":p.id});
        group.append(svg("rect",{x:p.x-56,y:p.y-18,width:112,height:36,rx:7,class:"graph-node"}));
        const title=svg("text",{x:p.x,y:p.y+4,"text-anchor":"middle"});
        title.textContent=label(p.id).slice(0,17);
        group.append(title);
        group.onclick=()=>connect(p.id);
        group.onkeydown=e=>{
          if ((e.key==="Enter" || e.key===" ") && !e.repeat) { e.preventDefault(); connect(p.id); }
        };
        drawing.append(group);
      }
      refreshMovement();
    }
    redraw();
    const palette=element("div",undefined,"graph-tools");
    const roleType="application/x-apollo-role";
    const addRole=role=>{
      if (options.roles?.includes(role)) edit((_,draft)=>appendSeat(draft,role));
    };
    for (const role of options.roles || []) {
      const add=button("Add "+options.labels[role],()=>addRole(role));
      add.draggable=true;
      add.ondragstart=event=>{
        event.dataTransfer.setData(roleType,role);
        event.dataTransfer.effectAllowed="copy";
      };
      palette.append(add);
    }
    drawing.ondragover=event=>{
      if (event.dataTransfer.types.includes(roleType)) event.preventDefault();
    };
    drawing.ondrop=event=>{
      if (!event.dataTransfer.types.includes(roleType)) return;
      event.preventDefault();
      addRole(event.dataTransfer.getData(roleType));
    };
    host.append(palette,element("p","Select a role or drag it onto the diagram to add an independent seat. Set its reporting parent and group separately.","hint"),drawing);
    const seats=panel("Endpoints");const tiles=element("div",undefined,"graph-endpoints");
    for(const [id,title] of page.visible) {
      const tile=button(title,()=>{if(team.nodes.some(n=>n.id===id))choose(id);else {state.group=id;render(host,team,options);}});tile.setAttribute("aria-label","Inspect "+title);tile.setAttribute("aria-pressed",String(id===selected||id===state.group));
      tile.draggable=true;tile.ondragstart=e=>{e.dataTransfer.setData("application/x-apollo-endpoint",id);e.dataTransfer.effectAllowed="link";};
      tile.ondragover=e=>{if(e.dataTransfer.types.includes("application/x-apollo-endpoint"))e.preventDefault();};
      tile.ondrop=e=>{const source=e.dataTransfer.getData("application/x-apollo-endpoint");if(!ids.includes(source)||source===id)return;e.preventDefault();state.source=source;state.target=id;state.edge="";render(host,team,options);host.querySelector("[data-graph-source]")?.focus();};tiles.append(tile);
    }
    seats.append(tiles,element("p","Choose two diagram nodes, drag between endpoint buttons, or fill in Source and Target. Review the connection before adding it. Moving nodes changes only this view.","hint"));host.append(seats);
    const node=team.nodes.find(n=>n.id===selected);
    if(node){const role=panel("Custom role · "+name(node));const title=text(role,"Role label",node.custom_role?.label||node.role);const pick=checks(role,"Allowed job behaviors (not permissions)",behaviors.map(k=>[k,k]),node.custom_role?.behaviors||["report","edit","check"]);
      const binding=select(role,"Job restriction",[
        ["","Use allowed behaviors"],["investigate","Investigate without earlier findings"],
        ["implement","Implement changes"],["verify","Run deterministic checks"],
        ["observe","Observe metadata"],["consolidate","Combine two or more reports"],
        ["adjudicate","Assess without source access"],["delegate","Request bounded replies"],
        ["preserve-context","Retain handoff context"], ["seek-information","Ask questions and read typed replies"],
        ["answer-request","Answer an addressed question"]
      ],node.custom_role?.binding||"");
      binding.dataset.roleBinding="";
      const rules = roleRules(role, node.custom_role);
      role.append(button("Set custom role",()=>edit((_,t)=>{t.nodes.find(n=>n.id===selected).custom_role={label:title.value,behaviors:pick(),...rules(),...(binding.value?{binding:binding.value}:{})};})),button("Use base role",()=>edit((_,t)=>{delete t.nodes.find(n=>n.id===selected).custom_role;})),button("Duplicate seat configuration",()=>edit((d,t)=>{
        const used=new Set([...t.nodes,...d.groups].map(item=>item.id));let id;do{id=node.role+"-"+t.next_id++;}while(used.has(id));
        const duplicate={...copy(node),id,name_mode:"id",name:"",parent:null,needs:[],note:"",scope:"",tools:[]};t.nodes.push(duplicate);
      })));host.append(role);}
    const groups=panel("Nested groups");const groupChoice=select(groups,"Group",[["","New group"],...a.groups.map(g=>[g.id,g.label])],state.group||"");groupChoice.onchange=()=>{state.group=groupChoice.value;render(host,team,options);};const current=a.groups.find(g=>g.id===groupChoice.value);const groupLabel=text(groups,"Group label",current?.label||"");const parent=select(groups,"Parent group",[["","No parent"],...a.groups.filter(g=>g.id!==current?.id).map(g=>[g.id,g.label])],current?.parent||"");const members=checks(groups,"Direct members",team.nodes.map(n=>[n.id,name(n)]),current?.members||[]);
    const requireSession = checks(groups,"Report evidence",
      [["required","Require a distinct reported session reference for each Codex report, including child groups"]],
      current?.require_session_ref ? ["required"] : []);
    const bounds = {};
    for (const [key,label] of [["max_members","Maximum seats including child groups"],["max_jobs","Maximum jobs including child groups"]]) {
      const control = text(groups,label,current?.[key] ?? "");
      control.type="number"; control.min=1; control.max=500;
      control.placeholder="No group limit"; control.dataset.groupLimit=key;
      bounds[key]=control;
    }
    groups.append(button(current?"Update group":"Create group",()=>edit((d)=>{const item={id:current?.id||nextId([...d.groups,...team.nodes],"group-"),label:groupLabel.value,parent:parent.value||null,members:members()};
      if (requireSession().length) item.require_session_ref=true;
      for (const [key,control] of Object.entries(bounds)) {
        if (!control.checkValidity()) throw Error("Use a whole number from 1 to 500.");
        if (control.value !== "") item[key]=Number(control.value);
      }
      if(current)d.groups=d.groups.map(g=>g.id===current.id?item:g);else d.groups.push(item);})));if(current)groups.append(button("Remove empty, unconnected group",()=>edit(d=>{if(current.members.length||d.groups.some(g=>g.parent===current.id)||d.edges.some(e=>e.source===current.id||e.target===current.id))throw Error("Remove group members, child groups and channels first.");d.groups=d.groups.filter(g=>g.id!==current.id);state.group="";})));host.append(groups);
    const channels=panel("Directional connections");const list=element("ul",undefined,"graph-connections");for(const e of a.edges){const row=element("li");row.append(button(`${label(e.source)} → ${label(e.target)} · ${e.kind} · ${e.pass_on}`,()=>{state.edge=e.id;render(host,team,options);}));list.append(row);}channels.append(list);
    const selectedEdge=a.edges.find(e=>e.id===state.edge);
    const source=select(channels,"Source",[["","Choose source"],...endpoints],selectedEdge?.source||state.source||"");source.dataset.graphSource="";
    const target=select(channels,"Target",[["","Choose target"],...endpoints],selectedEdge?.target||state.target||"");
    const kind=select(channels,"Channel type",[...kinds.map(k=>[k,k]),...(!selectedEdge?[["both","Two-way sharing"],["exchange","Request + reply-only"]]:[])],selectedEdge?.kind||"share");
    const pass=select(channels,"Content policy",[["none","No content"],["assignment-only","Assignment only"],["minimal","Passing status only"],["custom","Named report fields"],["targeted","Targeted approved excerpts"],["full-authorized","Full authorized report"]],selectedEdge?.pass_on||"full-authorized");
    const names=text(channels,"Shared text fields (comma separated)",(selectedEdge?.report_fields||[]).join(", "),1056);
    function refreshPolicy(){
      pass.disabled=kind.value==="observe";
      names.parentElement.hidden=pass.disabled||pass.value!=="custom";
    }
    kind.onchange=pass.onchange=refreshPolicy;
    refreshPolicy();
    channels.append(button(selectedEdge?"Update connection":"Add connection",()=>edit(d=>{
      const policy=kind.value==="observe"?"none":pass.value;
      const first=d.edges.length;
      if(selectedEdge){
        const edge=d.edges.find(e=>e.id===selectedEdge.id);
        Object.assign(edge,{source:source.value,target:target.value,kind:kind.value,pass_on:policy});
      }else Object.assign(d,connection(d,source.value,target.value,kind.value,policy));
      for(const edge of selectedEdge?[d.edges.find(e=>e.id===selectedEdge.id)]:d.edges.slice(first)){
        if(policy==="custom")edge.report_fields=names.value.split(",").map(name=>name.trim());
        else delete edge.report_fields;
      }
    })),button("Swap direction in form",()=>{const prev=source.value;source.value=target.value;target.value=prev;}));
    if(selectedEdge)channels.append(button("New connection",()=>{state.edge="";render(host,team,options);}),button("Remove connection",()=>edit(d=>{d.edges=d.edges.filter(e=>e.id!==selectedEdge.id);state.edge="";})));
    host.append(channels);
    const observerSeats=team.nodes.filter(n=>n.custom_role?.behaviors.includes("observe"));
    const obs=panel("Observer subscriptions");obs.append(element("p","Create observe channels from subjects to observer seats first. These subscriptions expose recorded metadata, not native steering or automatic advice execution.","hint"));
    const observer=select(obs,"Observer seat",[["","Choose observer"],...observerSeats.map(n=>[n.id,name(n)])],state.observer||"");observer.onchange=()=>{state.observer=observer.value;render(host,team,options);};
    if (observer.value) {
      const old=(a.observers||[]).find(o=>o.seat===observer.value);
      const mode=select(obs,"Mode",[["passive","Passive"],["advisory","Advisory"]],old?.mode||"passive");
      const cadence=select(obs,"Cadence",[["live","Live metadata"],["final","Final only"]],old?.cadence||"live");
      const incoming=observerChannels(a,observer.value);
      const scope=select(obs,"Observe via",[["all","All incoming observation channels"],["selected","Selected channels only"]],
        old?.edge_ids ? "selected" : "all");
      const subset=element("div");
      const chosen=checks(subset,"Incoming channels",incoming.map(e=>[e.id,label(e.source)+" · "+e.id]),old?.edge_ids||[]);
      obs.append(subset);
      scope.onchange=()=>{subset.hidden=scope.value!=="selected";};
      scope.onchange();
      const chooseEvents=checks(obs,"Lifecycle events",events.map(e=>[e,e]),old?.events||events);
      const decisions=checks(obs,"Operator view",[["show","Include conditional decisions on start or skip"]],old?.decisions?["show"]:[]);
      const limit=element("input");
      limit.type="number";limit.min=1;limit.max=100;limit.value=old?.limit||50;
      field(obs,"Maximum events per inspection",limit);
      const grant = old?.controls;
      const scopeMode = select(obs,"Observer permissions",[["default","Use subscription defaults"],
        ["explicit","Set audience and action limits"]],grant ? "explicit" : "default");
      const authority = element("fieldset");
      authority.append(element("legend","Observer limits"));
      const audience = select(authority,"Metadata audience",[["operator","Operator only"],
        ["isolated-observer","Operator and approved isolated observer jobs"]],grant?.audience || "operator");
      const actions = checks(authority,"Advisory actions",[["vote","Council vote on one approved action"],
        ["retry","Propose retry after a failed attempt"],["cancel-slot","Propose cancellation after an optional slot starts"]],
        grant?.actions || []);
      const numberLimit = (label,value,max) => {
        const input=element("input");
        input.type="number"; input.min=0; input.max=max; input.value=value;
        field(authority,label,input);
        return input;
      };
      const claims = numberLimit("Observer activations per run (0 for operator only)",grant?.max_activations ?? 0,32);
      const interventions = numberLimit("Confirmed retries and cancellations per run",grant?.max_interventions ?? 0,8);
      authority.append(element("p","Votes need live isolated jobs. Retries and cancellations require the corresponding lifecycle events, a positive limit and exact operator confirmation.","hint"));
      obs.append(authority);
      const defaults = element("p","Advisory defaults allow council voting on approved live jobs and proposals for an eligible failed retry. Cancellation always needs explicit permission.","hint");
      obs.append(defaults);
      scopeMode.onchange=()=>{authority.hidden=scopeMode.value!=="explicit";defaults.hidden=!authority.hidden;};
      scopeMode.onchange();
      obs.append(button("Set subscription",()=>edit(d=>{
        const item={seat:observer.value,mode:mode.value,cadence:cadence.value,events:chooseEvents(),limit:Number(limit.value)};
        if (scope.value==="selected") item.edge_ids=chosen();
        if (decisions().length) item.decisions=true;
        if (scopeMode.value==="explicit") item.controls={audience:audience.value,actions:actions(),
          max_activations:Number(claims.value),max_interventions:Number(interventions.value)};
        d.observers=(d.observers||[]).filter(o=>o.seat!==observer.value);
        d.observers.push(item);
      })),button("Remove explicit subscription",()=>edit(d=>{
        d.observers=(d.observers||[]).filter(o=>o.seat!==observer.value);
      })));
    }
    host.append(obs);
  }
  const api={appendSeat,roleRules,initial,connection,references,observerChannels,layoutOrder,positions,diagramPage,relationships,history,render};
  if(typeof module!=="undefined"&&module.exports)module.exports=api;else root.ApolloGraph=api;
})(typeof globalThis!=="undefined"?globalThis:this);
