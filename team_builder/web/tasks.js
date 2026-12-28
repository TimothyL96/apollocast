"use strict";

// Selecting a prior task only changes the next preview. The server verifies the
// assignment role and the current owner again when the plan is approved.
const ApolloTasks = (() => {
  const $ = id => document.getElementById(id);
  let assignmentId, selected, pending = false, taskId = "", occurrenceId = "";
  function selection(assignment) {
    if (assignment !== assignmentId) return null;
    if (pending || taskId && selected?.id !== taskId) throw Error("Wait for the task to load or refresh it.");
    if (selected && selected.state !== "active") throw Error("Choose an active task before previewing work.");
    return selected?.id || null;
  }
  function occurrence(assignment) {
    if (!selection(assignment) || !occurrenceId) return null;
    const option = $("task-occurrence").selectedOptions[0];
    if (option?.value !== occurrenceId || option.disabled) {
      throw Error("Choose a current occurrence or ordinary continuation before planning.");
    }
    return occurrenceId;
  }
  function bind(api, current, busy, invalidate) {
    const panel = $("task-panel"), choices = $("task-choices"), form = $("task-actions");
    const scheduled = $("task-occurrence"), scheduledField = $("task-occurrence-field");
    const actions = $("task-operation"), owner = $("task-owner"), apply = $("task-apply");
    const feedback = $("task-feedback"), note = $("task-reason"), title = $("task-name");
    const labels = {create:"Create without running",rename:"Rename task",resume:"Resume task",
      pause:"Pause task",transfer:"Review transfer",restart:"Start a fresh conversation",retire:"Retire task"};
    let next, eventsAfter, epoch = 0, reviewed;
    let requested = new URLSearchParams(location.search).get("inspect_task");
    let requestedOccurrence = new URLSearchParams(location.search).get("inspect_occurrence");
    const people = new Map(), picker = $("agent-picker"), identity = $("task-identity");
    const operation = $("agent-action"), alias = $("agent-alias"), update = $("agent-apply");
    let agentNext, retirement;
    scheduled.onchange = () => {
      occurrenceId = scheduled.value;
      const unavailable = [...scheduled.options].find(option => option.disabled);
      if (unavailable && unavailable.value !== occurrenceId) {
        unavailable.remove();
        scheduledField.hidden = scheduled.options.length < 2;
        feedback.textContent = "";
      }
      invalidate();
    };
    function displayAgent() {
      retirement = null;
      const agent = people.get(picker.value);
      update.disabled = !agent || agent.state === "retired";
      operation.disabled = update.disabled;
      alias.disabled = update.disabled || operation.value !== "rename";
      $("agent-alias-field").hidden = alias.disabled;
      update.textContent = "Apply";
      $("agent-info").textContent = agent ? agent.id + " · " +
        (operation.value === "retire" ? "Retirement is permanent and blocks this agent’s pending work." : agent.state)
        : "Create a task to register its owner.";
    }
    picker.onchange = () => {
      const agent = people.get(picker.value);
      alias.value = agent?.alias || "";
      operation.replaceChildren(...(agent && agent.state !== "retired" ?
        ["rename",agent.state === "active" ? "pause" : "resume","retire"] : []).map(name =>
          new Option(name[0].toUpperCase() + name.slice(1),name)));
      displayAgent();
    };
    operation.onchange = displayAgent;
    async function loadAgents(live, append = false) {
      const page = await api("tasks-agents", {after:append ? agentNext : 0, limit:100});
      if (!live()) return;
      if (!append) people.clear();
      for (const row of page.agents) people.set(row.id, row);
      agentNext = page.next_after;
      $("agent-more").hidden = agentNext == null;
      const previous = picker.value, selectedId = identity.value;
      picker.replaceChildren();
      identity.replaceChildren(new Option(actions.value === "transfer" ? "New agent" : "Use this role’s assigned agent", ""));
      for (const item of people.values()) {
        const label = item.alias + " · " + item.id.slice(-8);
        picker.add(new Option(label + " · " + item.state,item.id));
        if (item.state === "active") identity.add(new Option(label,item.id));
      }
      if (people.has(previous)) picker.value = previous;
      if (people.get(selectedId)?.state === "active") identity.value = selectedId;
      picker.onchange();
    }
    $("agent-more").onclick = () => request(live => loadAgents(live, true));
    $("agent-actions").onsubmit = event => {
      event.preventDefault();
      const row = people.get(picker.value), action = operation.value;
      if (!row || busy()) return;
      if (action === "retire" && retirement !== row.revision) {
        retirement = row.revision;
        update.textContent = "Confirm retirement";
        return;
      }
      const payload = {id:row.id,revision:row.revision,action};
      if (action === "rename") payload.alias = alias.value.trim();
      return request(async live => {
        await api("tasks-agent-change",payload);
        if (!live()) return;
        invalidate();
        reviewed = null;
        await loadAgents(live);
        return "Agent saved.";
      });
    };
    function showOccurrences(items = []) {
      const options = items.filter(item => item.state === "approval-needed")
        .map(item => new Option(item.local_due, item.id));
      if (occurrenceId && !options.some(option => option.value === occurrenceId)) {
        const unavailable = new Option("Selected occurrence unavailable", occurrenceId);
        unavailable.disabled = true;
        options.push(unavailable);
      }
      scheduled.replaceChildren(new Option("Ordinary continuation", ""), ...options);
      scheduled.value = occurrenceId;
      scheduledField.hidden = scheduled.options.length < 2;
    }
    function resetSelection() {
      selected = null;
      identity.value = "";
      reviewed = null;
      $("task-label").textContent = "Task owner and history";
      $("task-current").textContent = note.value = "";
      $("task-past").hidden = true;
      $("task-events").replaceChildren();
      form.hidden = true;
      showOccurrences();
    }
    function sync() {
      const assignment = current();
      const identity = assignment?.id + ":" + assignment?.revision;
      if (panel.dataset.assignment === identity) return;
      epoch++;
      pending = false;
      panel.inert = false;
      panel.open = false;
      panel.dataset.assignment = identity;
      assignmentId = assignment?.id;
      taskId = assignmentId && requested || "";
      occurrenceId = taskId && requestedOccurrence || "";
      resetSelection();
      choices.replaceChildren(new Option("New task on approval", ""));
      feedback.textContent = "";
      if (taskId) {
        requested = requestedOccurrence = null;
        choices.add(new Option("Selected task", taskId));
        choices.value = taskId;
        panel.open = true;
      }
      const seats = assignment?.team.nodes || [];
      owner.replaceChildren(...(seats.length ? seats.map(n => new Option(n.display_name || n.id, n.id))
        : [new Option("Local check", "local-check")]));
    }
    function configure() {
      const action = actions.value;
      reviewed = null;
      if (identity.options[0]) identity.options[0].textContent =
        action === "transfer" ? "New agent" : "Use this role’s assigned agent";
      for (const [field, input, visible] of [
        ["name", title, ["create","rename"].includes(action)],
        ["identity", identity, ["create","transfer"].includes(action)],
        ["owner", owner, ["create","transfer"].includes(action)],
        ["reason", note, action === "transfer"]
      ]) {
        $("task-" + field + "-field").hidden = !visible;
        input.disabled = !visible;
      }
      apply.textContent = labels[action] || "";
      $("task-impact").textContent = ({
        restart:"The same task keeps its history. A new conversation requires fresh approval.",
        transfer:"The new owner receives no previous grants. Review the proposed change before applying.",
        pause:"Active attempts can finish. No new work will start.",
        resume:"This releases the task hold. Run controls in Live Office remain separate.",
        retire:"This closes the task permanently. The history remains available.",
        create:"Use the saved team and the project’s current workspace. No work will start."
      })[action] || "";
    }
    function history(record) {
      for (const event of record.events) {
        const item = document.createElement("li");
        item.textContent = event.at + " · " + event.kind.replaceAll("-", " ");
        $("task-events").append(item);
      }
      eventsAfter = record.next_after;
      $("task-earlier").hidden = eventsAfter == null;
    }
    function show(record) {
      if (record?.id !== taskId) occurrenceId = "";
      taskId = record?.id || "";
      resetSelection();
      selected = record;
      title.value = record?.title || current().title;
      if (record) {
        const text = record.title + " · " + record.agent + " · " + record.state;
        if (![...choices.options].some(o => o.value === record.id)) choices.add(new Option(text, record.id));
        choices.value = record.id;
        choices.selectedOptions[0].textContent = text;
        $("task-label").textContent = text;
        $("task-current").textContent = (people.get(record.agent_id)?.alias || record.agent) +
          " · " + record.agent_id.slice(-8) + " · generation " + record.generation +
          (record.blocker ? " · " + record.blocker : "");
        $("task-past").hidden = false;
        history(record);
      }
      const names = record ? ["rename", record.state === "active" ? "pause" : "resume", "transfer","restart","retire"] : ["create"];
      actions.replaceChildren(...names.map(key => new Option(labels[key],key)));
      form.hidden = record?.state === "retired";
      configure();
    }
    async function loadOccurrences(record, live) {
      if (!record || record.state !== "active") return;
      const result = await api("tasks-schedule", {id:record.id});
      if (!live() || selected?.id !== record.id) return;
      showOccurrences(result.occurrences);
      if (occurrenceId && scheduled.selectedOptions[0]?.disabled) {
        throw Error("This occurrence changed. Choose a current occurrence or ordinary continuation before planning.");
      }
    }
    async function loadTask(id, live) {
      const record = id ? await api("tasks-status", {id}) : null;
      if (!live()) return;
      if (id && record.id !== id) throw Error("The selected task changed. Refresh it before planning.");
      show(record);
      await loadOccurrences(record, live);
    }
    async function request(work) {
      if (pending) return;
      const token = ++epoch;
      const trigger = document.activeElement;
      const live = () => token === epoch;
      pending = true;
      panel.inert = true;
      feedback.textContent = "Loading…";
      try {
        const message = await work(live);
        if (live()) feedback.textContent = message || "";
      } catch (error) {
        if (live()) feedback.textContent = error.message;
      } finally {
        if (live()) {
          pending = false;
          panel.inert = false;
          if (panel.open && trigger?.isConnected && panel.contains(trigger)) trigger.focus();
        }
      }
    }
    function list(more) {
      return request(async live => {
        const previous = choices.selectedOptions[0];
        const active = taskId;
        if (!more) {
          invalidate();
          resetSelection();
        }
        const page = await api("tasks-list", {after:more ? next : 0, limit:50});
        if (!live()) return;
        if (!more) await loadAgents(live);
        if (!live()) return;
        if (!more) choices.replaceChildren(new Option("New task on approval", ""));
        const listed = new Set([...choices.options].map(option => option.value));
        for (const task of page.tasks) {
          if (listed.has(task.id)) continue;
          choices.add(new Option(task.title + " · " + task.agent + " · " + task.state, task.id));
          listed.add(task.id);
        }
        next = page.next_after;
        $("task-more").hidden = next == null;
        if (active && !listed.has(active)) {
          choices.add(previous?.value === active ? previous : new Option("Selected task", active));
        }
        choices.value = active;
        if (!more) await loadTask(active, live);
      });
    }
    panel.ontoggle = () => { if (panel.open) list(false); };
    $("task-more").onclick = () => list(true);
    $("task-refresh").onclick = () => list(false);
    $("task-earlier").onclick = () => request(async live => {
      const page = await api("tasks-status", {id:selected.id, after:eventsAfter});
      if (live()) history(page);
    });
    choices.onchange = () => {
      invalidate();
      if (taskId !== choices.value) occurrenceId = "";
      taskId = choices.value;
      resetSelection();
      return request(live => loadTask(taskId, live));
    };
    form.oninput = configure;
    actions.onchange = configure;
    form.onsubmit = event => {
      event.preventDefault();
      if (busy()) { feedback.textContent = "Save the assignment and plan, then wait for active work to settle."; return; }
      const action = actions.value, assignment = current().id;
      const payload = selected ? {id:selected.id, revision:selected.revision, action} : {assignment};
      if (["rename","create"].includes(action)) payload.title = title.value.trim();
      if (["create","transfer"].includes(action)) Object.assign(payload, {assignment, agent:owner.value});
      if (["create","transfer"].includes(action) && identity.value) payload.agent_id = identity.value;
      if (action === "transfer") payload.rationale = note.value.trim();
      if (["retire","restart","transfer"].includes(action) && reviewed?.inputs === JSON.stringify(payload)) {
        if (action === "transfer") payload.approval = reviewed.digest;
      } else if (["retire","restart"].includes(action)) {
        reviewed = {inputs:JSON.stringify(payload)};
        apply.textContent = action === "retire" ? "Confirm retirement" : "Confirm fresh conversation";
        feedback.textContent = "Confirm this change to " + selected.title + ". The current approval will expire.";
        return;
      }
      return request(async live => {
        const result = await api(selected ? "tasks-change" : "tasks-create", payload);
        if (!live()) return;
        if (action === "transfer" && !payload.approval) {
          reviewed = {inputs:JSON.stringify(payload), digest:result.digest};
          apply.textContent = "Approve transfer";
          return "Transfer " + selected.title + " from " + selected.agent + " to " + result.replacement.agent +
            " · " + result.replacement.rationale;
        }
        invalidate();
        show(result);
        await loadOccurrences(result, live);
        if (!people.has(result.agent_id)) await loadAgents(live);
        return "Task saved. Review a fresh plan before starting work.";
      });
    };
    return {sync};
  }
  return {bind, selection, occurrence};
})();
