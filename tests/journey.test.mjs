// Exercise the same pure projections used by Setup and Live Office, without a browser.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";
const source = fs.readFileSync(new URL("../team_builder/web/journey.js", import.meta.url), "utf8");
const sandbox = {window:{}};
vm.runInNewContext(source, sandbox);
const {choices,recommend,starter,dependencies,hasCycle} = sandbox.window.ApolloJourney;
const plain = value => JSON.parse(JSON.stringify(value));
test("approval includes nested native reads and separates candidate scope from file counts", () => {
  const context = {window:{}};
  vm.runInNewContext(fs.readFileSync(new URL("../team_builder/web/readiness.js", import.meta.url), "utf8"), context);
  const {inputFiles, accessFacts} = context.window.ApolloReadiness;
  const job = {files:[{path:"notes"}], mcp:{tool:"csv", observed_file:{path:"data.csv"}, input_sha256:"abc"}};
  assert.deepEqual(plain(inputFiles(job)), ["notes","data.csv"]);
  assert.equal(accessFacts(job)[1][1], "abc");
  job.files.push({path:"data.csv"});
  assert.deepEqual(plain(inputFiles(job)), ["notes","data.csv"]);
  const local = {check:{script:{path:"verify.py"}, commit:"base", paths:["src/","a.txt"]}};
  assert.deepEqual(plain(inputFiles(local)), ["verify.py"]);
  assert.equal(Object.fromEntries(accessFacts(local))["Candidate paths"], "src/\na.txt");
  assert.deepEqual(plain(inputFiles({})), []);
});

const profiles = [
  {name:"Delivery",built_in:true,seats:4}, {name:"Checks only",built_in:true,seats:0},
  {name:"Custom",built_in:true,seats:1}, {name:"My solo",built_in:false,seats:1},
  {name:"Graph / Focused solo",built_in:true,seats:1,starter_behaviors:["report","edit"]},
];
const assignment = {title:"Verify members",team:{nodes:[]}};
const input = {assignment,mode:"quick",outcome:"check",commit:"a".repeat(40),path:" members.csv ",column:" id ",expected:["m01","m02"]};
test("profiles use deterministic outcome and size rules, with saved profiles first", () => {
  assert.deepEqual(plain(choices(profiles,"quick","report").map(p=>p.name)),["My solo","Custom","Graph / Focused solo"]);
  assert.equal(recommend("recommended","patch",profiles),"Graph / Focused solo");
  assert.equal(recommend("quick","patch",profiles),"Graph / Focused solo");
  assert.equal(recommend("quick","check",profiles),"Checks only");
  assert.equal(recommend("custom","report",[]),"");
  assert.deepEqual(plain(choices(profiles,"custom","check").map(p=>p.name)),["Checks only"]);
});
test("compatible project defaults win and can coexist with a named Delivery choice", () => {
  const selected = {name:"Project default",seats:4,project_default:"v1",starter_behaviors:["report","edit"]};
  const available = [...profiles,selected];
  assert.equal(recommend("recommended","patch",available),"@project-default-profile/v1");
  assert.equal(recommend("quick","patch",available),"Graph / Focused solo");
  assert.equal(recommend("recommended","check",available),"Checks only");
  assert.ok(choices(available,"custom","patch").some(p=>p.name==="Delivery"));
});
test("a local starter carries committed inputs and no native or execution authority", () => {
  assert.deepEqual(plain(starter(input)),{jobs:[{id:"check-1",seat:"local-check",kind:"tool",instruction:"Verify members",tool:"csv-rows@1.0.0",input:{commit:input.commit,path:"members.csv",column:"id",expected:["m01","m02"]}}]});
  for (const overrides of [{commit:"HEAD"},{expected:[]},{path:" "},{column:""},{assignment:{...assignment,team:{nodes:[{id:"a"}]}}}])
    assert.throws(()=>starter({...input,...overrides}));
});
test("report and patch starters do not widen file or tool grants or bypass team size", () => {
  const team={...assignment,team:{nodes:[{id:"lead",role:"coordinator"},{id:"worker",role:"worker"}]}};
  const patch=plain(starter({...input,assignment:team,mode:"recommended",outcome:"patch"}));
  assert.deepEqual(patch.jobs,[{id:"task-1",seat:"worker",kind:"edit",instruction:assignment.title,paths:[],write_paths:[],new_paths:[]}]);
  assert.throws(()=>starter({...input,assignment:team,outcome:"report"}));
  const solo={...team,team:{nodes:[team.team.nodes[0]]}};
  assert.deepEqual(plain(starter({...input,assignment:solo,outcome:"report"})).jobs,[{id:"task-1",seat:"lead",kind:"harness",instruction:assignment.title,paths:[]}]);
});
const seats=[{id:"a",needs:[],context:{inputs:["dependency_outputs"]}},{id:"b",needs:["a","missing"],context:{inputs:["dependency_outputs"]}}];
const jobs=[{id:"a1",seat:"a",kind:"harness"},{id:"a2",seat:"a",kind:"harness"},{id:"b1",seat:"b",kind:"harness",needs:["a1"],disclose:["a1"]}];
test("draft expands seat-wide prerequisites and separates content policy", () => {
  const row=dependencies(jobs,seats)[2];
  assert.deepEqual(plain(row.missingSeats),["missing"]);
  assert.deepEqual(plain(row.edges.map(({id,explicit,inherited,content})=>({id,explicit,inherited,content}))),[
    {id:"a1",explicit:true,inherited:true,content:"Selected output"},
    {id:"a2",explicit:false,inherited:true,content:"Order only"}]);
  assert.equal(hasCycle(jobs,seats),false);
  assert.equal(hasCycle([{...jobs[0],needs:["b1"]},...jobs.slice(1)],seats),true);
  assert.equal(hasCycle([{...jobs[0],needs:["a1"]}],seats),true);
});
test("frozen plans use actual effective needs; old seats cannot invent new edges", () => {
  const frozen=[...jobs.slice(0,2),{...jobs[2],needs:["a1","unknown"],context:{effective:["assignment_intent"],order_only_dependencies:["a1"]}}];
  const row=dependencies(frozen,seats,true)[2];
  assert.deepEqual(plain(row.missingSeats),[]);
  assert.deepEqual(plain(row.edges.map(({id,content})=>({id,content}))),[{id:"a1",content:"Order only"},{id:"unknown",content:"Unresolved prerequisite"}]);
  assert.deepEqual(plain(dependencies([{id:"x",seat:"local-check",kind:"tool",needs:[]}],[],true)[0].edges),[]);
});
test("team member task context shows incoming and outgoing dependencies without inventing handoffs", () => {
  const {taskConnections}=sandbox.window.ApolloJourney;
  const own=taskConnections(jobs,seats,"a");
  assert.deepEqual(plain(own.map(row => [row.job.id,row.recipients.map(r => [r.job.id,r.content])])),
    [["a1",[["b1","Selected output"]]],["a2",[["b1","Order only"]]]]);
  assert.deepEqual(plain(taskConnections(jobs,seats,"b")[0].missingSeats),["missing"]);
  assert.deepEqual(plain(taskConnections(jobs,seats,"unknown")),[]);
});

test("typed profiles and starter owners respect configured role behavior", () => {
  const graphProfiles=[{name:"Observer",seats:1,built_in:true,starter_behaviors:[]},
    {name:"Report",seats:1,built_in:true,starter_behaviors:["report"]},
    {name:"Edit",seats:2,built_in:true,starter_behaviors:["edit"]}];
  assert.deepEqual(plain(choices(graphProfiles,"quick","report").map(p=>p.name)),["Report"]);
  assert.deepEqual(plain(choices(graphProfiles,"recommended","patch").map(p=>p.name)),["Edit"]);
  const nodes=[{id:"watch",role:"worker",custom_role:{behaviors:["observe"]}},{id:"author",role:"worker",custom_role:{behaviors:["edit"]}}];
  assert.equal(starter({...input,assignment:{...assignment,team:{nodes}},mode:"custom",outcome:"patch"}).jobs[0].seat,"author");
  assert.throws(()=>starter({...input,assignment:{...assignment,team:{nodes}},mode:"custom",outcome:"report"}));
});


test("persistent resume uses only a currently listed project assignment", () => {
  const {resumeId}=sandbox.window.ApolloJourney;
  const tickets=[{id:"a"},{id:"b"},{id:"c"}];
  assert.equal(resumeId(tickets,"b","c"),"b");
  assert.equal(resumeId(tickets,"foreign","c"),"c");
  assert.equal(resumeId(tickets,null,"deleted"),"a");
  assert.equal(resumeId([],"a","b"),null);
});
test("approved room projection includes nested members, never reporting or channel neighbors", () => {
  const {groupMembers}=sandbox.window.ApolloJourney;
  const seats=[{id:"a"},{id:"b",parent:"a"},{id:"c"},{id:"observer"}];
  const groups=[{id:"root",parent:null,members:["a"]},{id:"inner",parent:"root",members:["c","missing"]},{id:"other",parent:null,members:["b"]},{id:"empty",parent:null,members:[]}];
  assert.deepEqual([...groupMembers(groups,"root",seats)], ["a","c"]);
  assert.deepEqual([...groupMembers(groups,"inner",seats)], ["c"]);
  assert.deepEqual([...groupMembers(groups,"empty",seats)], []);
  assert.deepEqual([...groupMembers(groups,"not-here",seats)], []);
  assert.deepEqual([...groupMembers(groups,"",seats)], ["a","b","c","observer"]);
});
test("office session filters distinguish listed states from unknown review decisions", () => {
  const {sessionFilter}=sandbox.window.ApolloJourney;
  assert.equal(sessionFilter({state:"approved"},"active"),true);
  assert.equal(sessionFilter({state:"completed",review:true},"active"),false);
  assert.equal(sessionFilter({state:"completed",review:true},"attention"),true);
  assert.equal(sessionFilter({state:"completed",review:false},"attention"),false);
  assert.equal(sessionFilter({state:"failed"},"attention"),true);
  assert.equal(sessionFilter({state:"unknown"},"attention"),false);
  assert.equal(sessionFilter({state:"unknown"},"all"),true);
});
