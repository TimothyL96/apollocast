import assert from "node:assert/strict";
import {createRequire} from "node:module";
import test from "node:test";
import {readFileSync} from "node:fs";
import {runInNewContext} from "node:vm";
const graph = createRequire(import.meta.url)("../team_builder/web/graph-editor.js");

test("palette creates independent seats without reusing group IDs or authority",()=>{
  const team={nodes:[],architecture:{groups:[{id:"worker-1"}]},next_id:1};
  assert.equal(graph.appendSeat(team,"worker"),"worker-2");
  assert.equal(graph.appendSeat(team,"reviewer","worker-2"),"reviewer-3");
  assert.equal(team.nodes[0].parent,null);
  assert.equal(team.nodes[1].parent,"worker-2");
  assert.deepEqual(team.nodes[0].tools,[]);
  assert.deepEqual(team.nodes[0].needs,[]);
});

test("two-way and request/reply presets are directed independent policies",()=>{
  const empty=graph.initial();
  const pair=graph.connection(empty,"alpha","beta","both","targeted");
  assert.deepEqual(pair.edges.map(({kind,source,target})=>[kind,source,target]),[["share","alpha","beta"],["share","beta","alpha"]]);
  const exchange=graph.connection(pair,"alpha","beta","exchange","full-authorized");
  assert.deepEqual(exchange.edges.slice(2).map(({kind,source,target})=>[kind,source,target]),[["request","alpha","beta"],["reply","beta","alpha"]]);
  assert.equal(new Set(exchange.edges.map(e=>e.id)).size,4);
  assert.equal(empty.edges.length,0);
  assert.throws(()=>graph.connection(empty,"alpha","alpha","share","targeted"));
  assert.equal(graph.connection(empty,"alpha","watch","observe","full-authorized").edges[0].pass_on,"none");
});

test("observer choices follow only incoming observation edges including ancestor groups",()=>{
  const graphSpec={groups:[{id:"top",parent:null,members:[]},{id:"inner",parent:"top",members:["watch"]}],
    edges:[{id:"a",kind:"observe",target:"top"},{id:"b",kind:"share",target:"watch"},
      {id:"c",kind:"observe",target:"watch"},{id:"d",kind:"observe",target:"other"}]};
  assert.deepEqual(graph.observerChannels(graphSpec,"watch").map(item=>item.id),["a","c"]);
});

test("diagram positions do not reorder the team or revive removed endpoints",()=>{
  const ids=Object.freeze(["lead","worker","group","new"]);
  const previous=Object.freeze(["group","gone","worker","group"]);
  assert.deepEqual(graph.layoutOrder(ids,previous),["group","worker","lead","new"]);
  assert.deepEqual(graph.layoutOrder(["lead","worker"],previous),["worker","lead"]);
  assert.deepEqual(graph.layoutOrder(ids),[...ids]);
});

test("explicit references block silent removal and layout is presentation only",()=>{
  const a=graph.connection(graph.initial(),"alpha","beta","share","targeted");
  a.groups.push({id:"group",members:["gamma"]});
  const team={architecture:a}; const before=JSON.stringify(team);
  assert.equal(graph.references(team,"gamma"),true);
  assert.equal(graph.references(team,"alpha"),true);
  assert.equal(graph.references(team,"other"),false);
  assert.deepEqual(graph.positions(["alpha","beta"],1).map(p=>p.y),[45,135]);
  assert.equal(JSON.stringify(team),before);
});

test("undo and redo require same assignment, current state and successful preview",async()=>{
  const history=graph.history();const before={architecture:graph.initial()};const after={architecture:graph.connection(before.architecture,"a","b","share","targeted")};
  history.sync("assignment:1",before);history.record(before,after);history.sync("assignment:1",after);
  assert.equal(history.canUndo(),true);
  assert.equal(await history.move("undo",after,async()=>null),false);
  assert.equal(history.canUndo(),true);
  assert.equal(await history.move("undo",after,async value=>{assert.deepEqual(value,before);return value;}),true);
  assert.equal(history.canRedo(),true);
  assert.equal(await history.move("redo",before,async value=>{assert.deepEqual(value,after);return value;}),true);
  history.sync("assignment:2",after);assert.equal(history.canUndo(),false);
  history.record(before,after);history.sync("assignment:2",{...after,slots:2});assert.equal(history.canUndo(),false);
});


test("plan import retains exact merge pins and refuses malformed or mixed-kind inputs",()=>{
  const window={};
  runInNewContext(readFileSync(new URL("../team_builder/web/plan-editor.js",import.meta.url),"utf8"),{window});
  const hash=letter=>letter.repeat(64);
  const merge={approval:hash("a"),checkpoints:[{run:hash("b"),checkpoint:hash("c")},{run:hash("d"),checkpoint:hash("e")}]};
  const job={id:"merge",kind:"edit",seat:"worker",instruction:"Reconstruct exact preview",paths:["a.txt"],write_paths:["a.txt"],new_paths:["b.txt"],merge};
  const spec={jobs:[job]};
  assert.equal(window.ApolloPlanning.basicImport(spec,16),spec);
  assert.equal(window.ApolloPlanning.basicImport(spec,16).jobs[0].merge,merge);
  const invalid=[{...merge,approval:"stale"},{...merge,checkpoints:[merge.checkpoints[0]]},{...merge,checkpoints:[merge.checkpoints[0],merge.checkpoints[0]]},{...merge,unknown:true}];
  for(const value of invalid) assert.throws(()=>window.ApolloPlanning.basicImport({jobs:[{...job,merge:value}]},16),/Import a specification/);
  assert.throws(()=>window.ApolloPlanning.basicImport({jobs:[{...job,kind:"harness"}]},16),/Import a specification/);
  const ordinary={jobs:[{id:"old",kind:"edit",seat:"worker",instruction:"Edit",paths:["a.txt"]}]};
  assert.equal(window.ApolloPlanning.basicImport(ordinary,16),ordinary);
});

test("managed reply and fresh action imports retain pins and reject mixed route kinds",()=>{
  const window={};
  runInNewContext(readFileSync(new URL("../team_builder/web/plan-editor.js",import.meta.url),"utf8"),{window});
  const hash="a".repeat(64),base={id:"job",kind:"harness",seat:"worker",instruction:"Continue",paths:[]};
  const reply={proposal:hash,query:hash},fresh={kind:"replicate",run:hash,job:"origin"};
  for(const route of [{managed_reply:reply},{fresh_action:fresh}]){
    const spec={jobs:[{...base,...route}]};
    assert.equal(window.ApolloPlanning.basicImport(spec,16),spec);
    assert.throws(()=>window.ApolloPlanning.basicImport({jobs:[{...base,...route,observe_jobs:["first"]}]},16),/Import a specification/);
  }
  for(const job of [{...base,managed_reply:reply,fresh_action:fresh},{...base,fresh_action:{...fresh,kind:"auto"}},{...base,managed_reply:{proposal:"bad"}}])
    assert.throws(()=>window.ApolloPlanning.basicImport({jobs:[job]},16),/Import a specification/);
});

test("optional quorum and request-gated jobs preserve exact approval inputs",()=>{
  const window={};
  runInNewContext(readFileSync(new URL("../team_builder/web/plan-editor.js",import.meta.url),"utf8"),{window});
  const base={id:"reader",kind:"harness",seat:"requester",instruction:"Read",paths:[],needs:["fast","late"]};
  const quorum={members:["fast","late"],minimum:1,timeout_seconds:30,max_parallel:1};
  const member={...base,id:"fast",seat:"worker",needs:["request"],request_gate:"request",request_payload:"addressed"};
  const spec={jobs:[{...base,quorum},member]};
  assert.equal(window.ApolloPlanning.basicImport(spec,16),spec);
  for(const value of [{...quorum,minimum:0},{...quorum,minimum:3},{...quorum,members:["fast","fast"]},{...quorum,unknown:true},{...quorum,timeout_seconds:0},{...quorum,timeout_seconds:1801},{...quorum,max_parallel:0},{...quorum,max_parallel:3},{...quorum,max_parallel:true}])
    assert.throws(()=>window.ApolloPlanning.basicImport({jobs:[{...base,quorum:value}]},16),/Import a specification/);
  for(const job of [{...member,request_gate:"bad key"},{...member,quorum},{...member,kind:"edit"},{...member,request_payload:"unknown"},{...member,request_gate:undefined},{...member,retrieval_query:"question"}])
    assert.throws(()=>window.ApolloPlanning.basicImport({jobs:[job]},16),/Import a specification/);
});

test("nested limits and conditional actions retain approval fields and reject mixed routes",()=>{
  const window={};
  runInNewContext(readFileSync(new URL("../team_builder/web/plan-editor.js",import.meta.url),"utf8"),{window});
  const base={id:"action",kind:"harness",seat:"worker",instruction:"Inspect",paths:[],needs:["Origin.1"]};
  const adaptive_gate={kind:"reassign-settled",source:"Origin.1",events:["attempt-blocked"]};
  const observer={...base,id:"watch",observe_jobs:["Origin.1"],observer_trigger:{events:["attempt-failed"],minimum:1}};
  const spec={jobs:[{...base,adaptive_gate},observer],work_contract:{group_limits:{private:{max_parallel:1,max_activations:2}},managed_child_limit:2,managed_child_max_depth:2,managed_child_max_parallel:1}};
  assert.equal(window.ApolloPlanning.basicImport(spec,16),spec);
  assert.throws(()=>window.ApolloPlanning.basicImport({...spec,work_contract:{...spec.work_contract,managed_child_max_parallel:3}},16),/Import a specification/);
  for(const job of [{...base,adaptive_gate:{...adaptive_gate,source:"bad key"}}, {...base,adaptive_gate:{...adaptive_gate,events:["attempt-passed"]}}, {...base,adaptive_gate:{...adaptive_gate,events:[]}}, {...base,adaptive_gate,observe_jobs:["Origin.1"]}, {...observer,observer_trigger:{events:["attempt-failed","attempt-failed"],minimum:1}}])
    assert.throws(()=>window.ApolloPlanning.basicImport({jobs:[job]},16),/Import a specification/);
});

test("multi-stage council and typed response options survive import without relaxing validation",()=>{
  const window={};
  runInNewContext(readFileSync(new URL("../team_builder/web/plan-editor.js",import.meta.url),"utf8"),{window});
  const base={id:"action",kind:"harness",seat:"worker",instruction:"Inspect",paths:[],needs:["origin","watch","advisor"]};
  const gate={kind:"investigate",source:"origin",events:["attempt-failed"],watch:["watch"],minimum:2,veto_events:["attempt-passed"],council:{advisors:["advisor"],minimum_support:1}};
  const spec={jobs:[{...base,adaptive_gate:gate},{...base,id:"reader",quorum:{members:["response"],minimum:1,reply_format:"status-v1"}}]};
  assert.equal(window.ApolloPlanning.basicImport(spec,16),spec);
  for(const value of [{...gate,watch:["origin"]},{...gate,minimum:3},{...gate,veto_events:["attempt-failed"]},{...gate,council:{advisors:["watch"],minimum_support:1}},{...gate,council:{advisors:["advisor"],minimum_support:2}}])
    assert.throws(()=>window.ApolloPlanning.basicImport({jobs:[{...base,adaptive_gate:value}]},16),/Import a specification/);
  assert.throws(()=>window.ApolloPlanning.basicImport({jobs:[{...base,quorum:{members:["response"],minimum:1,reply_format:"unrecognized"}}]},16),/Import a specification/);
});


test("exact recheck and oscillation window survive import with strict bounds",()=>{
  const window={};
  runInNewContext(readFileSync(new URL("../team_builder/web/plan-editor.js",import.meta.url),"utf8"),{window});
  const hash=letter=>letter.repeat(64),merge={approval:hash("a"),checkpoints:[{run:hash("b"),checkpoint:hash("c")}],recheck:true};
  const job={id:"recheck",kind:"edit",seat:"worker",instruction:"Recheck exact tree",paths:["a.txt"],merge};
  const spec={jobs:[job],retry_policy:{jobs:["recheck"],cycle_window:4}};
  assert.equal(window.ApolloPlanning.basicImport(spec,16),spec);
  for(const cycle_window of [1,9,true,2.5])assert.throws(()=>window.ApolloPlanning.basicImport({...spec,retry_policy:{...spec.retry_policy,cycle_window}},16),/Import a specification/);
  assert.throws(()=>window.ApolloPlanning.basicImport({jobs:[{...job,merge:{...merge,recheck:false}}]},16),/Import a specification/);
});


test("large graph pages do not silently remove off-page relationships or endpoint identities",()=>{
  const endpoints=Array.from({length:500},(_,i)=>[`worker-${i+1}`,`Member ${i+1}`]);
  const lines=[{source:"worker-1",target:"worker-2",kind:"share"},{source:"worker-2",target:"worker-500",kind:"request"}];
  const initial=JSON.stringify([endpoints,lines]);
  const first=graph.diagramPage(endpoints,lines);
  assert.equal(first.visible.length,18);assert.equal(first.pages,28);assert.equal(first.omitted,1);
  assert.equal(first.shown[0],lines[0]);
  const last=graph.diagramPage(endpoints,lines,"",99);
  assert.equal(last.index,27);assert.equal(last.visible.at(-1)[0],"worker-500");assert.equal(last.omitted,2);
  assert.deepEqual(graph.diagramPage(endpoints,lines,"MEMBER 500").visible,[["worker-500","Member 500"]]);
  assert.deepEqual(graph.diagramPage(endpoints,lines,"no match").visible,[]);
  assert.equal(JSON.stringify([endpoints,lines]),initial);
});
test("diagram distinguishes group membership from reporting, prerequisites and channels",()=>{
  const team={nodes:[{id:"a",parent:null,needs:[]},{id:"b",parent:"a",needs:["a"]}],architecture:{groups:[{id:"g",parent:null,members:["a"]},{id:"h",parent:"g",members:["b"]}],edges:[{id:"e",source:"b",target:"a",kind:"share",pass_on:"none"}]}};
  const rows=graph.relationships(team);
  assert.deepEqual(rows.map(r=>[r.source,r.target,r.kind]),[["a","b","organization"],["a","b","dependencies"],["g","a","membership"],["g","h","membership"],["h","b","membership"],["b","a","share"]]);
  assert.equal(team.architecture.edges.length,1);
});
