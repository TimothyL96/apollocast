"use strict";

// Shared projections of existing draft/plan contracts. No admission or grant logic.
window.ApolloJourney = (() => {
  const steps = ["Goal", "Team & work", "Review & start", "Live Office"];
  const byName = (a, b) => a.name.localeCompare(b.name);
  const choiceKey = profile => profile.project_default ? "@project-default-profile/" + profile.project_default : profile.name;
  function choices(profiles, mode, outcome) {
    return profiles.filter(p => outcome === "check" ? p.seats === 0 :
      (mode === "quick" ? p.seats === 1 : p.seats > 0) &&
      (!p.starter_behaviors || p.starter_behaviors.includes(outcome === "patch" ? "edit" : "report")))
      .sort((a, b) => Number(a.built_in) - Number(b.built_in) || byName(a,b));
  }
  function recommend(mode, outcome, profiles) {
    const available = choices(profiles, mode, outcome);
    const preferred = outcome === "check" ? "Checks only" : "Graph / Focused solo";
    const selected = available.find(p => p.project_default) || available.find(p => p.name === preferred && p.built_in) ||
      available.find(p => p.seats === (outcome === "check" ? 0 : 1));
    return selected ? choiceKey(selected) : "";
  }
  function starter({assignment, outcome, mode, commit, path, column, expected}) {
    const seats = assignment.team.nodes;
    if (outcome === "check") {
      if (seats.length || !/^[a-f0-9]{40,64}$/.test(commit || "") || !path.trim() || !column.trim() || !expected.length)
        throw Error("Use a checks-only profile, committed project and complete CSV inputs.");
      return {jobs:[{id:"check-1", seat:"local-check", kind:"tool", instruction:assignment.title,
        tool:"csv-rows@1.0.0", input:{commit, path:path.trim(), column:column.trim(), expected}}]};
    }
    if (!seats.length || (mode === "quick" && seats.length !== 1)) throw Error("Choose a compatible agent profile.");
    const behavior = outcome === "patch" ? "edit" : "report";
    const eligible = seats.filter(n => !n.custom_role || n.custom_role.behaviors.includes(behavior));
    const owner = eligible.find(n => n.role === "worker") || eligible[0];
    if (!owner) throw Error("Choose a profile with a seat supporting this outcome.");
    const job = {id:"task-1", seat:owner.id, kind:outcome === "patch" ? "edit" : "harness",
      instruction:assignment.title, paths:[]};
    if (job.kind === "edit") Object.assign(job, {write_paths:[], new_paths:[]});
    return {jobs:[job]};
  }
  // Expand legacy seat-wide dependencies only in draft view; approved plans already have effective needs.
  function dependencies(jobs, seats, frozen = false) {
    const byId = new Map(jobs.map(j => [j.id,j]));
    const bySeat = new Map(seats.map(s => [s.id,s]));
    const members = new Map();
    for (const job of jobs) {
      if (!members.has(job.seat)) members.set(job.seat, []);
      members.get(job.seat).push(job.id);
    }
    return jobs.map(job => {
      const owner = bySeat.get(job.seat);
      const legacy = frozen ? [] : owner?.needs || [];
      const direct = new Set(job.needs || []);
      const expanded = new Set(legacy.flatMap(id => members.get(id) || []));
      const needs = [...new Set([...direct, ...expanded])];
      return {job, owner, missingSeats:legacy.filter(id => !members.has(id)), edges:needs.map(id => {
        const source = byId.get(id);
        const policy = job.context?.effective ?? owner?.effective_context?.inputs ?? owner?.context?.inputs;
        const content = !source ? "Unresolved prerequisite" : job.acceptance ? "Selected acceptance fields" :
          job.kind === "tool" ? "Check-specific input contract" :
          (job.context?.order_only_dependencies?.includes(id) || (policy && !policy.includes("dependency_outputs")) || (job.disclose !== undefined && !job.disclose.includes(id))) ? "Order only" :
          job.disclose !== undefined ? "Selected output" : frozen ? "Approved context policy" : "Saved context policy";
        return {id, source, owner:bySeat.get(source?.seat), content, explicit:direct.has(id), inherited:expanded.has(id)};
      })};
    });
  }
  function hasCycle(jobs, seats) {
    const edges = new Map(dependencies(jobs, seats).map(row => [row.job.id, row.edges.map(edge => edge.id)]));
    const visiting = new Set(), visited = new Set();
    function visit(id) {
      if (visiting.has(id)) return true;
      if (visited.has(id)) return false;
      visiting.add(id);
      if ((edges.get(id) || []).some(visit)) return true;
      visiting.delete(id); visited.add(id); return false;
    }
    return jobs.some(job => visit(job.id));
  }
  // Describe both directions of the saved draft without implying a transfer occurred.
  function taskConnections(jobs, seats, seatId) {
    const rows = dependencies(jobs, seats);
    return rows.filter(row => row.job.seat === seatId).map(row => ({
      ...row,
      recipients: rows.flatMap(target => target.edges.filter(edge => edge.id === row.job.id)
        .map(edge => ({job:target.job, owner:target.owner, content:edge.content})))
    }));
  }
  // Only navigation metadata is persisted. A saved marker never restores a plan,
  // preview, approval, credential or run. A stale ID must match the live list.
  function resumeId(tickets, tabId, rememberedId) {
    return [tabId, rememberedId].find(id => tickets.some(t => t.id === id)) || tickets[0]?.id || null;
  }
  function groupMembers(groups, groupId, seats) {
    if (!groupId) return new Set(seats.map(s => s.id));
    const allowed = new Set(seats.map(s => s.id));
    const visited = new Set(), result = new Set();
    function visit(id) {
      if (visited.has(id)) return;
      const group = groups.find(g => g.id === id);
      if (!group) return;
      visited.add(id);
      for (const member of group.members) if (allowed.has(member)) result.add(member);
      for (const child of groups) if (child.parent === id) visit(child.id);
    }
    visit(groupId);
    return result;
  }
  function sessionFilter(entry, filter) {
    if (filter === "active") return ["approved", "launch", "running", "pausing", "paused", "cancelling"].includes(entry.state);
    if (filter === "attention") return ["failed", "blocked", "interrupted", "paused"].includes(entry.state) ||
      Boolean(entry.review && ["completed", "satisfied"].includes(entry.state));
    return true;
  }
  function drawSteps(container, current, onStep, enabled = [1,2,3,4]) {
    container.replaceChildren();
    for (const [i, label] of steps.entries()) {
      const item = document.createElement(onStep && enabled.includes(i+1) && i+1 !== current ? "button" : "span");
      item.textContent = `${i+1}. ${label}`;
      if (item.tagName === "BUTTON") { item.type = "button"; item.onclick = () => onStep(i+1); }
      if (i+1 === current) item.setAttribute("aria-current", "step");
      container.append(item);
    }
  }
  return {choices,choiceKey,recommend,starter,dependencies,taskConnections,hasCycle,drawSteps,resumeId,groupMembers,sessionFilter};
})();
