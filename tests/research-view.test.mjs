import assert from "node:assert/strict";
import test from "node:test";
import {createRequire} from "node:module";
const view=createRequire(import.meta.url)("../team_builder/web/research-view.js");
const design={kind:"paired",repeats:1,variants:[{id:"baseline",label:"Before"},{id:"treatment",label:"After"}]};
const manifest={execution_mode:"approved-local-check",cells:[{task:"a"},{task:"b"}],reserved_activations:2,max_activations:3,screening:{tasks:["a"],full_matrix_activations:4}};
const fresh={task:"a",state:"approved",claimed:0,screening_selected:true,task_outcome:"unknown",mechanism_outcome:"unknown"};
const omitted={task:"b",state:"completed",claimed:1,screening_selected:false,task_outcome:"pass",mechanism_outcome:"fail"};
const record={manifest,execution_requested:false,rows:[fresh,omitted]};
test("matrix identity binds suite, design shape and visible variant labels",()=>{
  const key=view.matrixKey("suite",design);
  assert.notEqual(key,view.matrixKey("other",design));
  assert.notEqual(key,view.matrixKey("suite",{...design,repeats:2}));
  assert.notEqual(key,view.matrixKey("suite",{...design,variants:[{...design.variants[0],label:"New"},design.variants[1]]}));
  assert.equal(key,view.matrixKey("suite",{...design,seed:4}));
});
test("stale and incomplete request snapshots cannot be displayed as current",()=>{
  const expected={suite:"a",cells:[{run:"r"}]};
  assert.equal(view.stillCurrent(()=>structuredClone(expected),expected),true);
  assert.equal(view.stillCurrent(()=>({suite:"b",cells:expected.cells}),expected),false);
  assert.equal(view.stillCurrent(()=>{throw Error("Selection incomplete");},expected),false);
});
test("manifest review counts selected and full allowances without assuming equal compute",()=>{
  assert.deepEqual(view.manifestSummary(manifest),{planned:2,selected:1,retained:false,reserved:2,maximum:3,fullReserved:4});
  assert.equal(view.manifestSummary({...manifest,execution_mode:"retained-only",screening:undefined}).retained,true);
  assert.equal(view.manifestSummary({...manifest,screening:undefined}).selected,2);
});
test("start status respects retained-only, prior dispatch and incomplete selected rows",()=>{
  assert.equal(view.startBlock(record),"");
  assert.match(view.startBlock(null),/Inspect/);
  assert.match(view.startBlock({...record,execution_requested:true}),/already requested/);
  assert.match(view.startBlock({...record,manifest:{...manifest,execution_mode:"retained-only"}}),/cannot start/);
  assert.match(view.startBlock({...record,rows:[]}),/missing or incomplete/);
  assert.match(view.startBlock({...record,dispatch_coverage:{selected:2}}),/missing or incomplete/);
  for(const override of [{claimed:null},{claimed:1},{state:"failed"}])assert.match(view.startBlock({...record,rows:[{...fresh,...override},omitted]}),/not fresh/);
});
test("trial filters preserve unknown, failed and unselected rows distinctly",()=>{
  assert.deepEqual(view.trialRows(record,"full","unknown"),[fresh]);
  assert.deepEqual(view.trialRows(record,"full","failed"),[omitted]);
  assert.deepEqual(view.trialRows(record,"full","pass"),[]);
  assert.deepEqual(view.trialRows(record,"full","unselected"),[omitted]);
  assert.deepEqual(view.trialRows(record,"screening","unselected"),[]);
  assert.deepEqual(view.trialRows(record,"screening",""),[fresh]);
});

test("controlled dispatch attribution is distinct from retained outcomes",()=>{
  assert.equal(view.dispatchLabel({dispatch_evidence:"verified-initial-dispatch"}),"Bound initial dispatch");
  assert.match(view.dispatchLabel({dispatch_evidence:"legacy-unbound-dispatch"}),/no dispatch binding/);
  assert.match(view.dispatchLabel({dispatch_evidence:"dispatch-evidence-changed"}),/changed/);
  const row={...omitted,task_outcome:"unknown",mechanism_outcome:"unknown",retained_outcome:{task:"pass",mechanism:"pass"},dispatch_evidence:"not-dispatched-by-experiment"};
  assert.deepEqual(view.trialRows({...record,rows:[row]},"full","pass"),[]);
  assert.deepEqual(view.trialRows({...record,rows:[row]},"full","unknown"),[row]);
});
