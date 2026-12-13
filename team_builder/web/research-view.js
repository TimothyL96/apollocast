/* Read-only Research Lab presentation helpers. Admission remains server-side. */
(function(root) {
  "use strict";
  function matrixKey(suite, design) {
    return JSON.stringify([suite, design.kind, design.repeats, design.variants.map(v=>[v.id,v.label])]);
  }
  function stillCurrent(read, expected) {
    try { return JSON.stringify(read()) === JSON.stringify(expected); }
    catch (_) { return false; }
  }
  function manifestSummary(manifest) {
    const selectedTasks = manifest.screening ? new Set(manifest.screening.tasks) : null;
    const selected = manifest.cells.filter(c=>!selectedTasks||selectedTasks.has(c.task)).length;
    return {planned:manifest.cells.length, selected, retained:manifest.execution_mode==="retained-only",
      reserved:manifest.reserved_activations, maximum:manifest.max_activations,
      fullReserved:manifest.screening?.full_matrix_activations ?? manifest.reserved_activations};
  }
  function startBlock(record) {
    if (!record) return "Inspect a registered experiment first.";
    if (record.manifest.execution_mode !== "approved-local-check") return "Retained-only comparison; cannot start work.";
    if (record.execution_requested) return "Start already requested. Inspect retained evidence; prepare fresh runs for another experiment.";
    const selected = record.rows.filter(r=>r.screening_selected!==false);
    if (!selected.length || (record.dispatch_coverage && selected.length !== record.dispatch_coverage.selected))
      return "Selected trial evidence is missing or incomplete. Inspect again.";
    if (selected.some(r=>r.state!=="approved"||r.claimed!==0))
      return "One or more selected runs are not fresh and approved. Inspect the affected cells.";
    return "";
  }
  function trialRows(record, scope, filter) {
    if (!record) return [];
    return record.rows.filter(r=>{
      if (scope==="screening" && !r.screening_selected) return false;
      const passed=r.task_outcome==="pass"&&r.mechanism_outcome==="pass";
      const unknown=r.task_outcome==="unknown"||r.mechanism_outcome==="unknown";
      const failed=r.task_outcome==="fail"||r.mechanism_outcome==="fail";
      return filter==="pass"?passed:filter==="unknown"?unknown:filter==="failed"?failed:filter==="unselected"?r.screening_selected===false:true;
    });
  }
  function dispatchLabel(row) {
    const labels={"verified-initial-dispatch":"Bound initial dispatch", "not-dispatched-by-experiment":"Not dispatched by this experiment",
      "legacy-unbound-dispatch":"Historical receipt has no dispatch binding", "dispatch-evidence-changed":"Dispatch or settlement evidence changed",
      "dispatch-requested":"Dispatch requested; settlement unverified", "dispatch-refused-or-failed":"Dispatch refused or failed"};
    return row.dispatch_evidence ? (labels[row.dispatch_evidence] || "Dispatch attribution unknown") : "";
  }
  const api={matrixKey,stillCurrent,manifestSummary,startBlock,trialRows,dispatchLabel};
  if(typeof module!=="undefined"&&module.exports)module.exports=api;else root.ApolloResearchView=api;
})(typeof globalThis!=="undefined"?globalThis:this);
