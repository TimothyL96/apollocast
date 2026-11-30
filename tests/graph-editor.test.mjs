import assert from "node:assert/strict";
import {createRequire} from "node:module";
import test from "node:test";
const graph = createRequire(import.meta.url)("../team_builder/web/graph-editor.js");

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
