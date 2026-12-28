"use strict";

window.ApolloPlanning = (() => {
  const $ = id => document.getElementById(id);
  const kinds = {harness: "Harness response", edit: "Scoped edit", tool: "Tool check"};
  const names = {commit: "Commit", base: "Base commit", head: "Head commit", path: "CSV path",
    column: "Identity column", expected: "Expected row IDs", allowed: "Allowed paths", before: "Before", after: "After"};
  const idPattern = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$/;
  const scopeTool = "change-scope@1.0.0";
  const nativeCsvTool = "csv-rows@1.0.0";
  const lines = text => text.split(/\r?\n/).filter(line => line.length);
  const object = item => item !== null && typeof item === "object" && !Array.isArray(item);
  const contract = ref => ref !== "evidence-join@1.0.0";

  function element(tag, text, className) {
    const node = document.createElement(tag);
    if (text != null) node.textContent = text;
    if (className) node.className = className;
    return node;
  }
  function button(text, action) {
    const node = element("button", text);
    node.type = "button";
    node.onclick = action;
    return node;
  }
  function field(parent, name, control) {
    const label = element("label", name, "field");
    label.append(control);
    parent.append(label);
    return control;
  }
  function textField(parent, label, value, update, multiline = false) {
    const input = element(multiline ? "textarea" : "input");
    input.value = value ?? "";
    if (multiline) input.rows = 2;
    input.oninput = () => update(input.value);
    return field(parent, label, input);
  }
  function selectField(parent, label, options, value, update) {
    const node = element("select");
    for (const [key, name] of options) node.add(new Option(name, key));
    node.value = value ?? "";
    node.onchange = () => update(node.value);
    return field(parent, label, node);
  }
  function numbered(prefix, items) {
    const ids = new Set(items.map(item => item.id));
    let index = 1;
    while (ids.has(prefix + "-" + index)) index++;
    return prefix + "-" + index;
  }
  function pickList(parent, title, items, assigned, update) {
    const choices = element("fieldset", null, "execution-choices");
    choices.append(element("legend", title));
    const keys = new Set(items.map(job => job.id));
    const current = items.concat(assigned.filter(id => !keys.has(id)).map(id => ({id, missing: true})));
    if (!current.length) choices.append(element("p", "No jobs available."));
    for (const item of current) {
      const label = element("label");
      const check = element("input");
      check.type = "checkbox";
      check.value = item.id;
      check.checked = assigned.includes(item.id);
      check.onchange = () => {
        const next = changeSelection(assigned, item.id, check.checked);
        assigned = next;
        update(next, item.id);
      };
      label.append(check, item.id + (item.missing ? " · unavailable" : ""));
      choices.append(label);
    }
    parent.append(choices);
    return choices;
  }
  function changeSelection(items, value, on) {
    return on ? [...items, value] : items.filter(item => item !== value);
  }
  function facts(items) {
    const list = element("dl", null, "execution-facts");
    for (const [label, value, className] of items) {
      if (value == null || value === "") continue;
      list.append(element("dt", label), element("dd", value, className));
    }
    return list;
  }
  function resourceDescription(gate) {
    const unit = {reported_input_tokens: "input tokens", reported_output_tokens: "output tokens", dispatch_elapsed_ms: "ms", prompt_bytes: "prompt bytes"}[gate.metric];
    return (gate.maximum === undefined ? "At least " + gate.minimum : gate.minimum + " to " + gate.maximum) + " " + unit +
      (gate.window ? " across the last " + gate.window + " settlements" : "") +
      (gate.minimum_drop ? ", down at least " + gate.minimum_drop + " from the preceding window" : "");
  }
  function resourceGateFields(parent, owner, changed) {
    const recent = textField(parent, "Recent settled subjects to match (optional)", owner.event_window, value => {
      if (value) owner.event_window = Number(value);
      else delete owner.event_window;
      changed();
    });
    recent.type = "number";
    recent.min = 1;
    recent.max = 32;
    const thresholds = owner.resource_gate;
    selectField(parent, "Measure", [
      ["off", "No resource condition"],
      ["dispatch_elapsed_ms", "Time from dispatch to settlement (ms)"],
      ["prompt_bytes", "Verified prompt size (UTF-8 bytes)"],
      ["reported_input_tokens", "Reported input tokens"],
      ["reported_output_tokens", "Reported output tokens"]
    ], thresholds?.metric || "off", value => {
      if (value === "off") delete owner.resource_gate;
      else owner.resource_gate = {metric: value, minimum: 1};
      changed(true);
    });
    if (!thresholds) return;
    for (const [key, label] of [["minimum", "Minimum total"], ["maximum", "Maximum total (optional)"],
      ["window", "Recent settlements (optional)"], ["minimum_drop", "Minimum decrease since previous window (optional)"]]) {
      const field = textField(parent, label, thresholds[key], value => {
        if (key !== "minimum" && value === "") delete thresholds[key];
        else thresholds[key] = Number(value);
        changed();
      });
      field.type = "number";
      field.min = 1;
      field.max = key === "window" ? 32 : 1000000000;
    }
    parent.append(element("p", "Leave the window blank to total all subjects. A decrease compares two consecutive windows of equal size in settlement order. Missing measurements hold the stage. Spending is separate.", "hint"));
  }
  function basicImport(raw, limit) {
    const stringList = input => Array.isArray(input) && input.every(item => typeof item === "string");
    const optionalList = input => input === undefined || stringList(input);
    const terminalEvents = ["attempt-passed", "attempt-failed", "attempt-cancelled", "attempt-interrupted", "job-blocked", "job-skipped"];
    const eventList = (input, allowed) => stringList(input) && input.length > 0 &&
      input.every(event => allowed.includes(event)) && new Set(input).size === input.length;
    const ids = (input, max) => stringList(input) && input.length > 0 && input.length <= max &&
      input.every(id => idPattern.test(id)) && new Set(input).size === input.length;
    const numberBetween = (value, max) => Number.isInteger(value) && value >= 1 && value <= max;
    const resourceGate = gate => object(gate) && Object.keys(gate).every(key => ["metric", "minimum", "maximum", "window", "minimum_drop"].includes(key)) &&
      (gate.window === undefined || numberBetween(gate.window, 32)) &&
      (gate.minimum_drop === undefined || (gate.window !== undefined && numberBetween(gate.minimum_drop, 1000000000))) &&
      (gate.maximum === undefined || (numberBetween(gate.maximum, 1000000000) && gate.maximum >= gate.minimum)) &&
      ["prompt_bytes","dispatch_elapsed_ms","reported_input_tokens","reported_output_tokens"].includes(gate.metric) && numberBetween(gate.minimum,1000000000);
    const adaptiveGate = gate => {
      const events = [...terminalEvents, "attempt-blocked"];
      if (!object(gate) || Object.keys(gate).some(key => !["kind","source","events","watch","minimum","veto_events","council","resource_gate","event_window"].includes(key)) ||
          !["replicate","investigate","reassign-settled","escalate-fresh"].includes(gate.kind) ||
          typeof gate.source !== "string" || !idPattern.test(gate.source) ||
          !eventList(gate.events, gate.kind === "reassign-settled" ? ["attempt-failed","attempt-blocked","job-blocked","attempt-interrupted"] : events)) return false;
      if (gate.resource_gate !== undefined && !resourceGate(gate.resource_gate)) return false;
      if (gate.watch === undefined ? gate.minimum !== undefined :
          (!ids(gate.watch,31) || gate.watch.includes(gate.source) || !numberBetween(gate.minimum,gate.watch.length+1))) return false;
      if (gate.veto_events !== undefined && (!eventList(gate.veto_events,events) || gate.veto_events.some(event=>gate.events.includes(event)))) return false;
      if (gate.council !== undefined && (!object(gate.council) || Object.keys(gate.council).some(key=>!["advisors","minimum_support"].includes(key)) ||
          !ids(gate.council.advisors,16) || !numberBetween(gate.council.minimum_support,gate.council.advisors.length) ||
          gate.council.advisors.some(key=>[gate.source,...(gate.watch || [])].includes(key)))) return false;
      return true;
    };
    const digest = value => typeof value === "string" && /^[a-f0-9]{64}$/.test(value);
    const merge = value => object(value) && Object.keys(value).every(k=>["approval","checkpoints","recheck","rollback_from","recovery_decision"].includes(k)) && digest(value.approval) &&
      (value.recovery_decision === undefined || (digest(value.recovery_decision) && digest(value.rollback_from))) &&
      (value.recheck === undefined || typeof value.recheck === "boolean") && Array.isArray(value.checkpoints) &&
      (value.rollback_from !== undefined ? digest(value.rollback_from) && value.recheck === true && value.checkpoints.length >= 1 && value.checkpoints.length <= 7 : value.recheck ? value.checkpoints.length === 1 : value.checkpoints.length >= 2 && value.checkpoints.length <= 8) &&
      value.checkpoints.every(item => object(item) && Object.keys(item).length === 2 && digest(item.run) && digest(item.checkpoint)) &&
      new Set(value.checkpoints.map(item => item.run)).size === value.checkpoints.length;
    if (object(raw) && Array.isArray(raw.jobs) && raw.jobs.length > limit) {
      throw Error("A plan can contain up to " + limit + " jobs.");
    }
    if (!object(raw) || !Array.isArray(raw.jobs) ||
        (raw.navigation !== undefined && (!object(raw.navigation) ||
           (raw.navigation.members !== undefined && !object(raw.navigation.members)))) ||
        (raw.series !== undefined && (!object(raw.series) || !stringList(raw.series.jobs) ||
          !Number.isInteger(raw.series.max_activations) ||
          (raw.series.first_success !== undefined && typeof raw.series.first_success !== "boolean") ||
          (raw.series.milestones !== undefined && !ids(raw.series.milestones,32)) ||
          (raw.series.stop_on_repeat !== undefined && typeof raw.series.stop_on_repeat !== "boolean") ||
          (raw.series.cooldown_stages !== undefined && !Number.isInteger(raw.series.cooldown_stages)) ||
          (raw.series.stop_on_increase !== undefined && typeof raw.series.stop_on_increase !== "boolean") ||
          (raw.series.rearm_below !== undefined && !Number.isInteger(raw.series.rearm_below)))) ||
        (raw.preservation !== undefined && (!object(raw.preservation) || !stringList(raw.preservation.jobs) ||
          !Number.isInteger(raw.preservation.max_captures) || raw.preservation.fallback !== "settlement")) ||
        (raw.exchange !== undefined && (!object(raw.exchange) || !stringList(raw.exchange.kinds) ||
          (raw.exchange.rules !== undefined && (!Array.isArray(raw.exchange.rules) ||
          !raw.exchange.rules.every(rule => object(rule) && typeof rule.member === "string"))) ||
          !Number.isInteger(raw.exchange.rounds) || typeof raw.exchange.requester !== "string" ||
          typeof raw.exchange.continuation !== "string")) ||
        (raw.configuration_version !== undefined && typeof raw.configuration_version !== "string") ||
        (raw.work_contract !== undefined && (!object(raw.work_contract) ||
          (raw.work_contract.claim_before !== undefined && typeof raw.work_contract.claim_before !== "string") ||
          !optionalList(raw.work_contract.required_jobs) ||
          (raw.work_contract.verification_reserve !== undefined && !object(raw.work_contract.verification_reserve)) ||
          (raw.work_contract.group_limits !== undefined && (!object(raw.work_contract.group_limits) ||
            Object.values(raw.work_contract.group_limits).some(group => !object(group) || Object.keys(group).some(key => !["max_activations", "max_parallel"].includes(key)) || Object.values(group).some(value => !Number.isInteger(value) || value < 1)))) ||
          (raw.work_contract.managed_child_limit !== undefined && (!Number.isInteger(raw.work_contract.managed_child_limit) || raw.work_contract.managed_child_limit < 0 || raw.work_contract.managed_child_limit > 32)) ||
          (raw.work_contract.managed_child_max_depth !== undefined && (!Number.isInteger(raw.work_contract.managed_child_max_depth) || raw.work_contract.managed_child_max_depth < 1 || raw.work_contract.managed_child_max_depth > 4)) ||
          (raw.work_contract.managed_child_max_parallel !== undefined && (!Number.isInteger(raw.work_contract.managed_child_max_parallel) || raw.work_contract.managed_child_max_parallel < 1 || raw.work_contract.managed_child_max_parallel > (raw.work_contract.managed_child_limit ?? 0))))) ||
        (raw.retry_policy !== undefined && (!object(raw.retry_policy) || !stringList(raw.retry_policy.jobs) ||
          (raw.retry_policy.cycle_window !== undefined && (!Number.isInteger(raw.retry_policy.cycle_window) || raw.retry_policy.cycle_window < 2 || raw.retry_policy.cycle_window > 8)))) ||
        !optionalList(raw.satisfaction) || raw.jobs.some(job => !object(job) || typeof job.id !== "string" || !idPattern.test(job.id) ||
          !Object.hasOwn(kinds, job.kind) || typeof job.seat !== "string" ||
          typeof job.instruction !== "string" ||
          (job.navigation !== undefined && (!object(job.navigation) || !object(job.navigation.request) ||
            job.kind !== "harness" || job.acceptance || job.mcp)) ||
          (job.native_skill !== undefined && (typeof job.native_skill !== "string" || job.kind !== "harness" ||
            job.acceptance || job.mcp || job.managed_reply || job.fresh_action || job.request_payload)) ||
          (job.restart_context !== undefined && typeof job.restart_context !== "string") ||
          (job.retrieval_query !== undefined && typeof job.retrieval_query !== "string") || !optionalList(job.needs) || !optionalList(job.guidance) || !optionalList(job.disclose) || !optionalList(job.observe_jobs) ||
          (job.observer_trigger !== undefined && (!job.observe_jobs || !object(job.observer_trigger) ||
            Object.keys(job.observer_trigger).some(key => !["events", "minimum", "resource_gate", "event_window"].includes(key)) ||
            (job.observer_trigger.resource_gate !== undefined && !resourceGate(job.observer_trigger.resource_gate)) ||
            !eventList(job.observer_trigger.events, terminalEvents) || !Number.isInteger(job.observer_trigger.minimum) || job.observer_trigger.minimum < 1 || job.observer_trigger.minimum > 32)) ||
          (job.adaptive_gate !== undefined && (job.kind !== "harness" || !adaptiveGate(job.adaptive_gate) ||
            ["mcp","acceptance","guidance","observe_jobs","observer_trigger","managed_reply","fresh_action","restart_context","quorum","request_gate"].some(key => job[key] !== undefined))) ||
          (job.request_gate !== undefined && (job.kind !== "harness" || typeof job.request_gate !== "string" ||
            !idPattern.test(job.request_gate) || job.quorum || job.mcp || job.acceptance || job.observe_jobs ||
            job.managed_reply || job.fresh_action || job.restart_context)) ||
          (job.max_requests !== undefined && !numberBetween(job.max_requests, limit)) ||
          (job.request_payload !== undefined && (job.request_payload !== "addressed" || !job.request_gate || job.retrieval_query)) ||
          (job.quorum !== undefined && (job.kind !== "harness" || !object(job.quorum) ||
            !stringList(job.quorum.members) || !job.quorum.members.every(key=>idPattern.test(key)) || !job.quorum.members.length || job.quorum.members.length > 32 ||
            new Set(job.quorum.members).size !== job.quorum.members.length || !Number.isInteger(job.quorum.minimum) ||
            job.quorum.minimum < 1 || job.quorum.minimum > job.quorum.members.length ||
            Object.keys(job.quorum).some(key=>!["members","minimum","timeout_seconds","max_parallel","reply_format","selection","required_available"].includes(key)) ||
            (job.quorum.reply_format !== undefined && job.quorum.reply_format !== "status-v1") ||
            (job.quorum.selection !== undefined && (job.quorum.reply_format !== "status-v1" || job.quorum.selection !== "reported-available")) ||
            (job.quorum.required_available !== undefined && (job.quorum.selection !== "reported-available" ||
              !stringList(job.quorum.required_available) || !job.quorum.required_available.length ||
              job.quorum.required_available.length > job.quorum.minimum ||
              new Set(job.quorum.required_available).size !== job.quorum.required_available.length ||
              job.quorum.required_available.some(key => !job.quorum.members.includes(key)))) ||
            (job.quorum.timeout_seconds !== undefined && (!Number.isInteger(job.quorum.timeout_seconds) || job.quorum.timeout_seconds < 1 || job.quorum.timeout_seconds > 1800)) ||
            (job.quorum.max_parallel !== undefined && (!Number.isInteger(job.quorum.max_parallel) || job.quorum.max_parallel < 1 || job.quorum.max_parallel > job.quorum.members.length)) ||
            job.mcp || job.acceptance || job.observe_jobs || job.managed_reply || job.fresh_action || job.restart_context)) ||
          (job.routes !== undefined && (!object(job.routes) || Object.values(job.routes).some(route => !object(route) || !["share","request","reply"].includes(route.kind) || (route.kind === "reply" && typeof route.request !== "string")))) ||
          (job.kind === "tool" && (typeof job.tool !== "string" ||
            ("input_file" in job && typeof job.input_file !== "string"))) ||
          (job.kind !== "tool" && !job.acceptance && !stringList(job.paths)) ||
          ("acceptance" in job && (job.kind !== "harness" || !object(job.acceptance) ||
            Object.values(job.acceptance).some(fields => !stringList(fields)))) ||
          ("mcp" in job && (job.kind !== "harness" || !object(job.mcp) ||
            job.mcp.tool !== nativeCsvTool || !object(job.mcp.input))) ||
          (job.managed_reply !== undefined && (job.kind !== "harness" || !object(job.managed_reply) ||
            !digest(job.managed_reply.proposal) || Object.keys(job.managed_reply).some(key=>!["proposal","query"].includes(key)) ||
            ("query" in job.managed_reply && !digest(job.managed_reply.query)) || job.mcp || job.acceptance || job.observe_jobs || job.fresh_action)) ||
          (job.fresh_action !== undefined && (job.kind !== "harness" || !object(job.fresh_action) ||
            !["replicate","investigate","reassign-settled","escalate-fresh"].includes(job.fresh_action.kind) || !digest(job.fresh_action.run) ||
            typeof job.fresh_action.job !== "string" || !idPattern.test(job.fresh_action.job) || Object.keys(job.fresh_action).some(key=>!["kind","run","job"].includes(key)) ||
            job.mcp || job.acceptance || job.observe_jobs || job.managed_reply)) ||
          (job.merge !== undefined && (job.kind !== "edit" || !merge(job.merge))) ||
          (job.kind === "edit" && (!optionalList(job.write_paths) || !optionalList(job.new_paths))))) {
      throw Error("Import a specification with named jobs, supported job types and list fields.");
    }
    if (new Set(raw.jobs.map(job => job.id)).size !== raw.jobs.length) throw Error("Use unique task IDs.");
    if (raw.review !== undefined && (!object(raw.review) || !stringList(raw.review.authors) ||
        !optionalList(raw.review.candidates) || !Array.isArray(raw.review.criteria) ||
        raw.review.criteria.some(item => !object(item) || typeof item.id !== "string" ||
          typeof item.requested !== "string" || !stringList(item.evidence)))) {
      throw Error("Import a review checkpoint with author jobs and evidence-backed criteria.");
    }
    return raw;
  }

  function bind(api, selectedSeat, planningLimits, sharedResources = () => []) {
    let assignment, teamDirty, catalog, spec, revision, basedOn, head, reviewKinds, active, busy, dirty = false;
    const contracts = new Map();
    const panel = $("execution-editor");
    const open = $("execution-open");
    const jobFilter = $("execution-job-filter");
    const message = text => { $("execution-message").textContent = text; };
    const getArgs = () => ({assignment: assignment.id, revision: assignment.revision, draft_revision: revision});
    const seatFor = id => assignment.team.nodes.find(seat => seat.id === id);
    const seatName = id => seatFor(id)?.display_name || id;
    const editable = () => spec && !teamDirty && !busy;

    function navigationFields(parent, job, owner) {
      const panel = element("details", null, "navigation-options");
      const nav = job.navigation;
      const settings = spec.navigation || {team:"off", members:{}};
      const inherited = settings.members?.[job.seat] || settings.team || "off";
      const backend = nav?.backend || inherited;
      const labels = {off:"Off", scip:"SCIP index", intellij:"IntelliJ MCP"};
      panel.append(element("summary", "Code intelligence · " + (nav ? labels[backend] : "Off")));
      const info = element("p", "Keep the usual source context or add one scoped navigation query. A default applies only to tasks with a query.", "hint");
      const status = element("p", null, "hint");
      status.setAttribute("role","status");
      const inspect = button("Check local sources", () => request(async current => {
        const sources = await api("runs-navigation");
        if (current()) status.textContent = ["scip","intellij"].map(key =>
          labels[key] + " · " + sources[key].reason).join("\n");
      }));
      panel.append(info, inspect, status);
      parent.append(panel);
      const grid = element("div", null, "navigation-grid");
      panel.append(grid);
      const refresh = () => {
        changed(true);
        const current = $("execution-job").querySelector(".navigation-options");
        if (current) { current.open = true; current.querySelector("summary").focus({preventScroll:true}); }
      };
      const options = Object.entries(labels);
      const resetQuery = item => {
        if (item.navigation) delete item.navigation.evidence;
      };
      const update = (member, value) => {
        spec.navigation ||= {team:"off", members:{}};
        spec.navigation.members ||= {};
        if (!member) spec.navigation.team = value;
        else if (value) spec.navigation.members[member] = value;
        else delete spec.navigation.members[member];
        for (const item of spec.jobs) {
          if (item.navigation && !item.navigation.backend && (!member || member === item.seat)) {
            resetQuery(item);
            const next = spec.navigation.members[item.seat] || spec.navigation.team;
            if (next === "off") delete item.navigation;
            else if (next === "intellij" && !("symbol" in item.navigation.request))
              Object.assign(item.navigation.request, {operation:"symbols",symbol:""});
            else if (next === "scip" && "symbol" in item.navigation.request) {
              delete item.navigation.request.symbol;
              item.navigation.request.operation = "definitions";
            }
          }
        }
        refresh();
      };
      selectField(grid,"Team navigation",options,settings.team || "off",v => update(null,v));
      selectField(grid,"Member navigation",[["","Use team"],...options],settings.members?.[job.seat],v => update(job.seat,v));
      selectField(grid,"Task navigation",[["off","Off"],...(inherited !== "off" ? [["","Use " + labels[inherited]]] : []),
        ...options.slice(1)],nav ? nav.backend || "" : "off",value => {
        if (value === "off") delete job.navigation;
        else {
          const ide = (value || inherited) === "intellij";
          job.navigation = {request:{path:job.paths?.find(p => !p.endsWith("/")) || "",line:1,column:1,
            ...(ide ? {operation:"symbols",symbol:""} : {operation:"definitions"})}};
          if (value) job.navigation.backend = value;
        }
        refresh();
      });
      if (!nav) return;
      const q = nav.request;
      const edit = (key, value) => { q[key] = value; resetQuery(job); changed(); };
      const ide = backend === "intellij";
      const modes = [["managed","Include in report context"]];
      if ((owner?.effective?.harness === "codex" && !owner.tools?.length) || nav.delivery === "mcp")
        modes.push(["mcp","Codex · one frozen MCP read"]);
      selectField(grid,"Delivery",modes,nav.delivery || "managed",value => { nav.delivery = value; changed(); });
      selectField(grid,"Navigation query",ide ? [["symbols","Symbol candidates"],["callers","Caller files"]] :
        [["definitions","Definitions"],["references","References"],["implementations","Implementations"]],
        q.operation,value => { edit("operation",value); refresh(); });
      textField(grid,"Approved file",q.path,v => edit("path",v));
      for (const key of ["line","column"]) {
        const input = textField(grid,key === "line" ? "Line" : "Column (UTF-16)",String(q[key]),v => edit(key,Number(v)));
        input.type = "number"; input.min = 1;
      }
      panel.append(element("p","Use one-based positions within the committed read paths. Results are partial. Clear targeted lexical queries and other tool grants first.", "hint"));
      if (ide) {
        textField(grid,q.operation === "callers" ? "Fully qualified method" : "Symbol name",q.symbol,v => edit("symbol",v));
        panel.append(element("p","IntelliJ searches by name. The file position anchors your scope but does not prove a match. Only approved locations are retained.", "hint"));
        panel.append(button("Review IntelliJ query", () => request(async current => {
          const sources = await api("runs-navigation");
          if (!current()) return;
          if (!sources.intellij.available) { status.textContent = sources.intellij.reason; return; }
          const paths = job.paths || [];
          const projectWide = q.operation === "callers";
          if (!window.confirm("Send one read-only " + q.operation + " query for " + q.symbol +
              " to the configured local IDE? " + (projectWide ?
                "Authorize a project-wide caller search, including files outside this task. Only listed paths may reach the agent." :
                "Search only the selected paths.") + "\nProject commit " + sources.commit + "\nRead paths\n" + paths.join("\n") +
              "\nStore up to 24 locations in this project. IDE buffers are operator-asserted.")) return;
          const result = await api("runs-navigation-inspect",{request:q,paths,approved:true,commit:sources.commit,
            revision:sources.intellij.revision, ...(projectWide ? {project_scope:sources.intellij.revision} : {})});
          if (!current()) return;
          nav.evidence = result.id;
          changed();
          status.textContent = result.coverage + " · " + result.hits.length + " locations. Save and preview to review them.";
        })));
      }
    }

    const options = $("plan-options");
    function showOptions(show) {
      options.setAttribute("aria-expanded", String(show));
    }
    options.onclick = () => showOptions(options.getAttribute("aria-expanded") !== "true");
    function taskSummary(jobs) {
      if (jobs.length !== 1) return jobs.length + " tasks";
      const job = jobs[0];
      if (job.kind === "tool" && job.tool === "csv-rows@1.0.0") return "Local CSV check";
      return (job.kind === "edit" ? "Patch" : job.kind === "harness" ? "Report" : "Check") + " · " + seatName(job.seat);
    }
    function controls() {
      const stale = basedOn && basedOn !== assignment.revision;
      $("execution-state").textContent = teamDirty ? "Save the assignment to plan from its latest revision." :
        stale ? "Review and save this plan against assignment revision " + assignment.revision + "." :
        dirty ? "Unsaved plan draft" : revision ? "Plan draft · revision " + revision :
        spec ? "No saved plan draft" : "";
      const ready = !teamDirty && !stale && !dirty && revision && spec?.jobs.length;
      $("execution-heading").textContent = ready ? taskSummary(spec.jobs) : "Plan tasks";
      const job = ready && spec.jobs.length === 1 && spec.jobs[0];
      if ($("team-page").dataset.journey && job?.tool === "csv-rows@1.0.0" && job.input?.path) $("execution-state").textContent = job.input.path;
      const guidance = teamDirty || stale || !spec ? "" :
        !spec.jobs.length ? "Add a task or import a specification to preview." :
        dirty ? "Save the plan draft to preview your changes." : "";
      $("execution-guidance").textContent = guidance;
      $("execution-team-save").hidden = !teamDirty;
      $("execution-fields").inert = !editable();
      if (spec && (!spec.jobs.length || stale)) showOptions(true);
      $("execution-reload").disabled = Boolean(teamDirty || busy);
      $("execution-save").disabled = !editable() || (!dirty && !stale);
      $("execution-save").hidden = !dirty && !stale;
      $("execution-save").title = teamDirty ? "Save the team first." : "Save these tasks without running them.";
      $("execution-reload").title = teamDirty ? "Save the team first." : "Load the latest saved tasks.";
      $("execution-save").classList.toggle("primary", !teamDirty && Boolean(dirty || stale));
      $("execution-preview").classList.toggle("primary", !teamDirty && !dirty && !stale && Boolean(revision));
      $("execution-preview").disabled = !editable() || !revision || !spec.jobs.length || dirty || Boolean(stale);
      const beforePreview = teamDirty || stale ? $("execution-state").textContent : guidance;
      $("execution-preview").title = busy ? "Wait for the current operation." :
        beforePreview || (!spec ? "Load the saved tasks first." : "Check files and permissions without starting work.");
      $("execution-preview").setAttribute("aria-describedby",
        (teamDirty || stale ? "execution-state" : "execution-guidance") + " execution-message");
      const full = Boolean(spec && spec.jobs.length >= planningLimits().jobs);
      $("execution-add").disabled = !editable() || full;
      $("execution-limit").hidden = !full;
      $("execution-limit").textContent = full ? "Task limit reached. Remove a task to add another." : "";
      $("execution-add").title = full ? $("execution-limit").textContent :
        teamDirty ? "Save the team first." : "Add a task to this draft.";
      document.dispatchEvent(new Event("apollo-plan-change"));
    }
    function clearPreview() {
      for (const id of ["execution-result", "execution-readiness"]) {
        $(id).replaceChildren();
        $(id).hidden = true;
      }
    }
    function changed(refresh = false) {
      dirty = true;
      message("");
      clearPreview();
      if (refresh) render();
      else controls();
    }
    function satisfactionIssue(job) {
      if (!job || job.kind !== "tool" || !job.tool || job.tool === scopeTool || !("input_file" in job)) {
        return "Use a supported tool check with a committed input file.";
      }
      if (!assignment.criteria.trim()) return "Save the assignment acceptance criteria.";
      if (job.needs?.length || seatFor(job.seat)?.needs?.length) return "This check needs to run independently.";
      if (spec.jobs.some(item => item !== job &&
        (item.needs?.includes(job.id) || seatFor(item.seat)?.needs?.includes(job.seat)))) {
        return "This check is a prerequisite for another job.";
      }
      return "";
    }
    function jobChanged(note = "") {
      const dropped = (spec.satisfaction || []).filter(id => satisfactionIssue(spec.jobs.find(job => job.id === id)));
      if (dropped.length) spec.satisfaction = spec.satisfaction.filter(id => !dropped.includes(id));
      changed(true);
      const gateNote = dropped.length ? "Cleared the satisfaction gate for " + dropped.join(", ") + "." : "";
      message([note, gateNote].filter(Boolean).join(" "));
    }
    function reset() {
      spec = revision = basedOn = head = reviewKinds = active = busy = undefined;
      dirty = false;
      panel.hidden = true;
      showOptions(false);
      open.setAttribute("aria-expanded", "false");
      $("execution-import").value = "";
      jobFilter.value = "";
      clearPreview();
      message("");
    }
    function togglePanel(show) {
      panel.hidden = !show;
      open.setAttribute("aria-expanded", String(show));
      (show ? $("execution-heading") : open).focus();
      document.dispatchEvent(new Event("apollo-plan-change"));
    }
    function sync(ticket, hasChanges, tools) {
      if (ticket.id !== assignment?.id) reset();
      const updated = ticket.revision !== assignment?.revision;
      const catalogChanged = tools !== catalog;
      const saved = teamDirty && !hasChanges;
      assignment = ticket;
      teamDirty = hasChanges;
      catalog = tools;
      if (updated || hasChanges) clearPreview();
      if (!panel.hidden && saved && !spec && !busy) load();
      else if (!panel.hidden && (updated || catalogChanged) && spec) render();
      else controls();
    }
    async function request(work) {
      if (busy) return;
      const task = {};
      busy = task;
      controls();
      try {
        await work(() => busy === task);
      } catch (error) {
        if (busy === task) message(error.message);
      } finally {
        if (busy === task) {
          busy = undefined;
          controls();
        }
      }
    }
    function load() {
      return request(async current => {
        message("Loading the plan draft…");
        const result = await api("plan-draft", {assignment: assignment.id});
        if (!current()) return;
        if (result.assignment_revision !== assignment.revision) {
          throw Error("The assignment changed. Reload the assignment draft first.");
        }
        spec = result.draft ? basicImport(result.draft.spec, planningLimits().jobs) : {jobs: []};
        revision = result.draft?.revision || 0;
        basedOn = result.draft?.assignment_revision || assignment.revision;
        head = result.commit;
        reviewKinds = new Set(result.review_job_kinds);
        active = spec.jobs.some(job => job.id === active) ? active : spec.jobs[0]?.id;
        clearPreview();
        dirty = false;
        message("");
        render();
      });
    }
    open.onclick = async () => {
      togglePanel(panel.hidden);
      if (!panel.hidden && !spec && !teamDirty) await load();
    };
    $("execution-back").onclick = () => togglePanel(false);
    $("execution-team-save").onclick = () => $("save").focus();
    $("execution-reload").onclick = () => {
      if (!dirty || window.confirm("Discard unsaved changes to the plan draft?")) load();
    };
    $("execution-save").onclick = async () => {
      const save = $("execution-save");
      const moveFocus = document.activeElement === save;
      await request(async current => {
        message("Saving plan draft…");
        const saved = await api("plan-draft-save", {...getArgs(), spec});
        if (!current()) return;
        revision = saved.revision;
        basedOn = saved.assignment_revision;
        dirty = false;
        message("Plan draft saved.");
      });
      if (moveFocus && !panel.hidden && document.activeElement === document.body) {
        const next = [save, $("execution-preview"), $("execution-add")].find(control => !control.disabled);
        (next || $("execution-heading")).focus();
      }
    };
    $("execution-preview").onclick = () => preview();
    const workflowNames=["Focused solo","Fresh refinement","Independent challenge","Discovery","Maker-checker","Hierarchical handoff","Competing populations","Bounded hybrid"];
    const starter=$("execution-workflow");
    const workflowSelect=$("execution-workflow-name");
    for(const name of workflowNames) workflowSelect.add(new Option(name,"Graph / "+name));
    const refreshStarter=()=>{
      $("execution-workflow-maker").hidden=workflowSelect.value!=="Graph / Maker-checker";
      $("execution-workflow-hybrid").hidden=workflowSelect.value!=="Graph / Bounded hybrid";
    };
    workflowSelect.onchange=refreshStarter;refreshStarter();
    $("execution-workflow-generate").onclick=()=>request(async current=>{
      const selected=workflowSelect.value;
      const fields=id=>lines($(id).value).map(value=>value.trim()).filter(Boolean);
      const options={preset:selected,goal:$("execution-workflow-goal").value,paths:fields("execution-workflow-paths"),query:$("execution-workflow-query").value};
      if(selected==="Graph / Maker-checker")Object.assign(options,{write_paths:fields("execution-workflow-writes"),new_paths:fields("execution-workflow-new"),check:$("execution-workflow-check").value.trim()});
      if(selected==="Graph / Bounded hybrid")options.retry=$("execution-workflow-retry").checked;
      const response=await api("plan-draft-workflow",{assignment:assignment.id,revision:assignment.revision,options});
      if(!current()||response.assignment_revision!==assignment.revision)return;
      if(spec.jobs.length&&!window.confirm("Replace the jobs and criteria in this editable draft?"))return;
      spec=basicImport(response.spec,planningLimits().jobs);active=spec.jobs[0]?.id;jobFilter.value="";
      changed(true);message("Workflow generated. Review and edit the jobs; save and preview separately.");
    });
    $("execution-profile-workflow-load").onclick=()=>request(async current=>{
      const response=await api("plan-draft-profile-workflow",{assignment:assignment.id,revision:assignment.revision,version_id:$("execution-profile-workflow").value.trim()});
      if(!current()||response.assignment_revision!==assignment.revision)return;
      if(spec.jobs.length&&!window.confirm("Replace the jobs and criteria with this exact saved workflow?"))return;
      spec=basicImport(response.spec,planningLimits().jobs);active=spec.jobs[0]?.id;jobFilter.value="";
      changed(true);message("Pinned workflow loaded. Review, save and approve separately. Remove the profile version to edit a copy.");
    });
    $("execution-import").onchange = async event => {
      const input = event.currentTarget;
      const file = input.files[0];
      if (!file) return;
      await request(async current => {
        const {jobs, spec_bytes} = planningLimits();
        if (file.size > spec_bytes) throw Error("Choose a JSON specification of up to " + spec_bytes / (1024 * 1024) + " MiB.");
        const parsed = basicImport(JSON.parse((await file.text()).replace(/^\uFEFF/, "")), jobs);
        if (!current()) return;
        if (spec.jobs.length && !window.confirm("Replace the jobs and criteria in this plan draft?")) return;
        spec = parsed;
        active = spec.jobs[0]?.id;
        jobFilter.value = "";
        changed(true);
        message("Specification imported. Save the plan draft to keep it.");
      });
      input.value = "";
    };
    $("execution-add").onclick = () => {
      if (!editable() || spec.jobs.length >= planningLimits().jobs) return;
      const seats = assignment.team.nodes;
      const seat = selectedSeat() || seats.find(node => node.role === "worker")?.id || seats[0]?.id || "local-check";
      const job = {id: numbered("job", spec.jobs), seat, kind: "tool", instruction: "", tool: "", input: {}};
      spec.jobs.push(job);
      if (spec.work_contract?.required_jobs) spec.work_contract.required_jobs.push(job.id);
      active = job.id;
      jobFilter.value = "";
      jobChanged();
      $("execution-job").querySelector("h3").focus();
    };
    jobFilter.oninput = () => {
      $("execution-jobs").scrollTop = 0;
      renderRoster();
    };

    function rename(job, next) {
      if (!idPattern.test(next) || spec.jobs.some(item => item !== job && item.id === next)) {
        message("Enter a unique task ID using letters, numbers, periods, underscores or hyphens.");
        return false;
      }
      const original = job.id;
      job.id = active = next;
      replaceId(original, next);
      return true;
    }
    function replaceId(previous, next) {
      const revise = ids => next === undefined ? ids.filter(id => id !== previous) :
        ids.map(id => id === previous ? next : id);
      for (const job of spec.jobs) {
        if (job.needs) job.needs = revise(job.needs);
        if (job.disclose) job.disclose = revise(job.disclose);
        if (job.observe_jobs) job.observe_jobs = revise(job.observe_jobs);
        if (job.request_gate === previous) job.request_gate = next ?? "";
        if (job.adaptive_gate?.source === previous) job.adaptive_gate.source = next ?? "";
        if (next !== undefined && job.adaptive_gate?.watch) job.adaptive_gate.watch = revise(job.adaptive_gate.watch);
        if (next !== undefined && job.adaptive_gate?.council) job.adaptive_gate.council.advisors = revise(job.adaptive_gate.council.advisors);
        if (job.quorum) {
          job.quorum.members = revise(job.quorum.members);
          if (next !== undefined && job.quorum.required_available) {
            job.quorum.required_available = revise(job.quorum.required_available);
          }
          // Do not silently lower an approved threshold. Preview rejects an infeasible edit.
        }
        if (job.routes) {
          const revised = {};
          for (const [key, route] of Object.entries(job.routes)) {
            if (next === undefined && (key === previous || route.request === previous)) continue;
            revised[key === previous ? next : key] = route.request === previous ? {...route,request:next} : route;
          }
          job.routes = revised;
        }
        if (job.acceptance && Object.hasOwn(job.acceptance, previous)) {
          if (next !== undefined) job.acceptance[next] = job.acceptance[previous];
          delete job.acceptance[previous];
        }
      }
      if (spec.work_contract?.verification_reserve && Object.hasOwn(spec.work_contract.verification_reserve, previous)) {
        if (next !== undefined) spec.work_contract.verification_reserve[next] = spec.work_contract.verification_reserve[previous];
        delete spec.work_contract.verification_reserve[previous];
      }
      if (spec.series) {
        spec.series.jobs = revise(spec.series.jobs);
        if (!spec.series.jobs.length) delete spec.series;
      }
      if (spec.preservation) {
        spec.preservation.jobs = revise(spec.preservation.jobs);
        if (!spec.preservation.jobs.length) delete spec.preservation;
      }
      if (spec.exchange) {
        const limits = spec.exchange.limits;
        if (limits && Object.hasOwn(limits, previous)) {
          if (next) Object.defineProperty(limits, next, {value:limits[previous], configurable:true, enumerable:true, writable:true});
          delete limits[previous];
          if (!Object.keys(limits).length) delete spec.exchange.limits;
        }
        for (const rule of spec.exchange.rules || []) {
          if (rule.member === previous) rule.member = next ?? "";
          if (rule.from_member === previous) rule.from_member = next ?? "";
        }
        for (const key of ["requester", "continuation"]) {
          if (spec.exchange[key] === previous) spec.exchange[key] = next ?? "";
        }
      }
      if (spec.work_contract?.required_jobs) spec.work_contract.required_jobs = revise(spec.work_contract.required_jobs);
      if (spec.retry_policy) spec.retry_policy.jobs = revise(spec.retry_policy.jobs);
      if (spec.satisfaction) spec.satisfaction = revise(spec.satisfaction);
      if (spec.review) {
        spec.review.authors = revise(spec.review.authors);
        for (const item of spec.review.criteria) item.evidence = revise(item.evidence);
      }
    }
    function editJob(parent, job) {
      const heading = element("h3", "Task details");
      heading.tabIndex = -1;
      parent.append(heading);
      const identifiers = element("div", null, "execution-pair");
      parent.append(identifiers);
      const jobId = textField(identifiers, "Task ID", job.id, () => {});
      jobId.maxLength = 80;
      jobId.onchange = () => {
        if (jobId.value === job.id) return;
        if (!rename(job, jobId.value)) {
          jobId.value = job.id;
          return;
        }
        changed();
        renderRoster();
        editReview();
      };
      const seats = assignment.team.nodes;
      const owner = seatFor(job.seat);
      const ownerContext = owner?.effective_context ?? owner?.context;
      const owners = seats.length ? seats.map(node => [node.id, seatName(node.id) + " · " + node.role]) :
        [["local-check", "Local check"]];
      if (!owners.some(([id]) => id === job.seat)) owners.unshift([job.seat, job.seat + " · unavailable"]);
      selectField(identifiers, "Owning seat", owners, job.seat, value => {
        job.seat = value;
        jobChanged();
        $("execution-job").querySelector("[data-job-owner]").focus();
      }).dataset.jobOwner = "";
      const types = seats.length || job.kind !== "tool" ? Object.entries(kinds) : [["tool", kinds.tool]];
      const kind = selectField(parent, "Task type", types, job.kind, value => {
        if (job.merge) { kind.value = job.kind; return; }
        const oldPaths = job.paths || [];
        for (const key of ["tool", "input", "input_file", "paths", "write_paths", "new_paths", "timeout_seconds",
          "mcp", "candidate", "acceptance", "native_skill", "navigation", "guidance", "disclose", "routes", "restart_context", "retrieval_query", "observe_jobs", "observer_trigger", "adaptive_gate", "managed_reply", "fresh_action", "quorum", "request_gate", "request_payload", "max_requests"]) delete job[key];
        job.kind = value;
        if (value !== "tool" && spec.work_contract?.verification_reserve) delete spec.work_contract.verification_reserve[job.id];
        if (value === "tool") Object.assign(job, {tool: "", input: {}});
        else job.paths = oldPaths;
        const cleared = !reviewKinds.has(value) && clearReviewJob(job.id);
        jobChanged(cleared ? "Cleared the review references for " + job.id + ". Choose eligible jobs for the checkpoint." : "");
        $("execution-job").querySelector("[data-job-type]").focus();
      });
      kind.dataset.jobType = "";
      if (job.merge) {
        kind.disabled = true;
        parent.append(element("p", "Pinned deterministic merge. No native edit is launched. To change the parents or destinations, import a new merge specification after a fresh preview.", "hint"),
          facts([["Merge preview", job.merge.approval], ["Recovery origin",job.merge.rollback_from], ["Saved decision",job.merge.recovery_decision], ["Parent checkpoints", job.merge.checkpoints.map(item => item.run + " / " + item.checkpoint).join("\n"), "readiness-paths"]]));
      }
      if (ownerContext?.mode === "source-blind-acceptance")
        parent.append(element("p", "Choose Harness response and enable Source-blind acceptance reviewer for this seat.", "hint"));
      textField(parent, "Task instruction", job.instruction, value => { job.instruction = value; changed(); }, true)
        .maxLength = 4000;
      if (job.kind === "tool") editTool(parent, job);
      else {
        const sourceExcluded = ownerContext && !ownerContext.inputs.includes("source");
        if (job.kind === "harness" && (job.acceptance || owner?.role === "reviewer")) {
          editAcceptance(parent, job);
        }
        if (!job.acceptance) {
          const inherited = [...new Set([...(assignment.team.guidance || []), ...(owner?.guidance || [])])];
          if (inherited.length) parent.append(element("p", "Team/seat shared guidance applies; exact sources are frozen in the plan preview.", "hint"));
          const resources = sharedResources();
          const skills = resources.filter(item => item.kind === "skill" && item.state === "registered");
          if (job.kind === "harness" && ((skills.length && owner?.effective?.harness === "claude") || job.native_skill)) {
            const field = element("label","Native skill for a Claude report (experimental)");
            const select = element("select");
            select.add(new Option("No native skill",""));
            for (const skill of skills) select.add(new Option(skill.name + " · " + skill.ref,skill.ref));
            if (job.native_skill && !skills.some(s => s.ref === job.native_skill)) {
              select.add(new Option("Unavailable · " + job.native_skill,job.native_skill));
            }
            select.value = job.native_skill || "";
            select.onchange = () => {
              if (select.value) job.native_skill = select.value;
              else delete job.native_skill;
              changed();
            };
            field.append(select);
            parent.append(field,element("p","One self-contained SKILL.md. No hooks, tools, supporting files or automatic fallback.","hint"));
          }
          if (resources.length || job.guidance?.length) {
            const choices = element("fieldset", null, "execution-choices");
            choices.append(element("legend", "Additional task guidance"));
            for (const ref of [...new Set([...resources.map(item => item.ref), ...(job.guidance || [])])]) {
              const resource = resources.find(item => item.ref === ref);
              const label = element("label"), check = element("input");
              check.type = "checkbox"; check.checked = (job.guidance || []).includes(ref);
              check.onchange = () => {
                const values = changeSelection(job.guidance || [], ref, check.checked);
                if (values.length > 8) { check.checked = false; return; }
                if (values.length) job.guidance = values; else delete job.guidance;
                changed();
              };
              label.append(check, document.createTextNode(resource ? `${resource.name} · ${resource.kind} (${resource.state})` : `${ref} · unresolved`));
              choices.append(label);
            }
            parent.append(choices);
          }
          textField(parent, "Approved read paths (one per line)", (job.paths || []).join("\n"), value => {
            job.paths = lines(value); if (job.navigation) delete job.navigation.evidence; changed();
          }, true).readOnly = Boolean(job.merge);
          parent.append(element("p", sourceExcluded ?
            "The owning seat’s context excludes committed files. Read paths are withheld." :
            "Use project-relative files. End a directory in / to include its committed files.", "hint"));
        }
        if (job.kind === "edit") {
          const destinations = element("div", null, "execution-pair");
          textField(destinations, "Existing files to replace (one per line)",
            (job.write_paths || []).join("\n"), value => { job.write_paths = lines(value); changed(); }, true).readOnly = Boolean(job.merge);
          textField(destinations, "New files to create (one per line)",
            (job.new_paths || []).join("\n"), value => { job.new_paths = lines(value); changed(); }, true).readOnly = Boolean(job.merge);
          const guidance = sourceExcluded ? "With committed files excluded, enter only new file destinations." :
            "Replacements must also be in the read scope.";
          parent.append(destinations, element("p", job.merge ? "Exact merge destinations are frozen by its preview and independently revalidated by the server." : "The edit job receives the edit protocol and approved project-relative destinations. " + guidance, "hint"));
        } else {
          const nativeEligible = !ownerContext || ownerContext.inputs.includes("native_tool");
          if (!job.acceptance && (job.mcp || (nativeEligible && owner?.effective?.harness === "codex" && owner.tools?.includes(nativeCsvTool)))) {
            editNativeCheck(parent, job);
            if (!nativeEligible)
              parent.append(element("p", "Remove this tool call or include approved native tool calls in the owning seat’s context.", "hint"));
          }
        }
        if (job.observe_native_children === true || (!job.merge && !job.acceptance && owner?.effective?.harness === "codex")) {
          const label = element("label", null, "execution-flag");
          const observe = element("input");
          observe.type = "checkbox";
          observe.checked = job.observe_native_children === true;
          observe.onchange = () => {
            if (observe.checked) job.observe_native_children = true;
            else delete job.observe_native_children;
            changed();
          };
          label.append(observe, " Show reported native child activity");
          parent.append(label);
        }
        const timeout = textField(parent, "Timeout in seconds (optional)", job.timeout_seconds, value => {
          if (value) job.timeout_seconds = Number(value);
          else delete job.timeout_seconds;
          changed();
        });
        timeout.type = "number";
        timeout.min = 1;
        timeout.max = 1800;
        timeout.placeholder = "300";
      }
      if (!job.acceptance) pickList(parent, "Task dependencies", spec.jobs.filter(item =>
        item !== job && (!job.candidate || item.kind === "edit")), job.needs || [], (values, id) => {
        const candidate = {...job, needs:values};
        const jobs = spec.jobs.map(item => item === job ? candidate : item);
        const graph = ApolloJourney.dependencies(jobs, assignment.team.nodes);
        const edges = new Map(graph.map(row => [row.job.id,row.edges.map(edge => edge.id)]));
        if (ApolloJourney.hasCycle(jobs, assignment.team.nodes)) {
          message("This prerequisite would create a cycle. No dependency was changed.");
          render();
          return;
        }
        job.needs = values;
        if (job.quorum) job.quorum.members = job.quorum.members.filter(key => edges.get(job.id).includes(key));
        if (job.disclose) job.disclose = job.disclose.filter(key => edges.get(job.id).includes(key));
        if (job.routes) job.routes = Object.fromEntries(Object.entries(job.routes).filter(([key]) => job.disclose?.includes(key)));
        jobChanged();
        [...$("execution-job").querySelectorAll("[data-job-dependencies] input")]
          .find(input => input.value === id)?.focus();
      }).dataset.jobDependencies = "";
      if (job.kind !== "tool" && !job.acceptance) {
        const typed = Boolean(assignment.team.architecture);
        if (!typed) {
          const mode = selectField(parent, "Prerequisite content", [["default", "Use saved seat context policy"],
            ["selected", "Disclose only selected prerequisite outputs"]], job.disclose === undefined ? "default" : "selected", value => {
            if (value === "default") { delete job.disclose; delete job.routes; }
            else job.disclose = [];
            changed(true);
            parent.querySelector("[data-disclosure-mode]")?.focus();
          });
          mode.dataset.disclosureMode = "";
        }
        if (typed || job.disclose !== undefined) {
          const eligible = spec.jobs.filter(item => item !== job && (job.needs?.includes(item.id) ||
            seatFor(job.seat)?.needs?.includes(item.seat)));
          pickList(parent, "Disclosed prerequisite outputs", eligible, job.disclose || [], values => {
            job.disclose = values;
            if (job.routes) job.routes = Object.fromEntries(Object.entries(job.routes).filter(([key]) => values.includes(key)));
            changed(typed);
          });
          parent.append(element("p", typed ? "All unselected prerequisites are order-only. Select a matching directional channel for each disclosed output; server preview validates exact authority and correlation." : "Unselected prerequisites remain order-only. The saved seat policy must allow dependency content. This does not prove native host isolation.", "hint"));
          if (typed) for (const dep of job.disclose || []) {
            const route = job.routes?.[dep] || {kind:"share"};
            const owner = spec.jobs.find(item => item.id === dep);
            const matches = spec.jobs.filter(item => item.seat === job.seat && item.kind === "harness" &&
              !item.acceptance && !item.mcp && owner?.disclose?.includes(item.id) && owner.routes?.[item.id]?.kind === "request");
            const options = [["share","Share evidence"], ["request","Request"], ["reply","Reply to prior request"]];
            selectField(parent, "Exchange from " + dep, options, route.kind, value => {
              job.routes ||= {};
              job.routes[dep] = value === "reply" ? {kind:value,request:matches[0]?.id || ""} : {kind:value};
              changed(true);
            });
            if (route.kind === "reply") selectField(parent, "Correlated request for " + dep,
              [["","Choose the original request"],...matches.map(item=>[item.id,item.id])], route.request, value => {
              job.routes[dep] = {kind:"reply",request:value};changed();
            });
          }
        }
      }
      if (job.request_gate !== undefined || (job.kind === "harness" && !job.acceptance && !job.mcp && assignment.team.architecture && !job.quorum && !job.observe_jobs && !job.adaptive_gate && !job.managed_reply && !job.fresh_action && !job.restart_context)) {
        const sources = Object.entries(job.routes || {}).filter(([,route])=>route.kind === "request").map(([key])=>[key,key]);
        if (job.request_gate !== undefined && job.request_gate && !sources.some(([key])=>key===job.request_gate)) sources.push([job.request_gate,job.request_gate+" (unresolved)"]);
        if (sources.length || job.request_gate !== undefined) {
          selectField(parent, "Request-gated report slot", [["", "Run normally"], ...sources], job.request_gate || "", value=>{
            if (value) {
              job.request_gate = value;
              if (spec.jobs.some(other=>other !== job && other.request_gate === value && other.request_payload === "addressed")) job.request_payload = "addressed";
              else delete job.request_payload;
            } else { delete job.request_gate; delete job.request_payload; }
            changed(true);
          });
          if (job.request_gate) selectField(parent, "Request content for all slots from this source", [["report", "Full authorized report (v1)"], ["addressed", "Recipient-specific request (v2)"]],
            job.request_payload || "report", value => {
              for (const other of spec.jobs.filter(other=>other.request_gate === job.request_gate)) {
                if (value === "addressed") other.request_payload = value; else delete other.request_payload;
              }
              changed(true);
            });
          parent.append(element("p", "Use only an explicitly optional quorum member with an approved request edge and correlated reply to the requester seat. Questions stay within approved assignments, tools and budgets. Server preview validates the complete exchange.", "hint"));
        }
      }
      const requestCount = spec.jobs.filter(item => item.request_gate === job.id).length;
      if (requestCount || job.max_requests !== undefined) {
        const cap = textField(parent, "Maximum requests this round (optional)", job.max_requests, value => {
          if (value === "") delete job.max_requests;
          else job.max_requests = Number(value);
          changed();
        });
        cap.type = "number";
        cap.min = 1;
        cap.max = requestCount;
        parent.append(element("p", "Choose up to " + requestCount + " approved targets. If the report asks for more than the limit, no requests are sent.", "hint"));
      }
      if (job.quorum || (job.kind === "harness" && !job.acceptance && !job.mcp && assignment.team.architecture && !job.observe_jobs && !job.adaptive_gate && !job.managed_reply && !job.fresh_action && !job.restart_context)) {
        selectField(parent, "Optional result quorum", [["off", "All prerequisites must pass"], ["on", "Continue at an approved threshold"]],
          job.quorum ? "on" : "off", value => {
            if (value === "off") delete job.quorum;
            else job.quorum ??= {members: [], minimum: 1};
            changed(true);
          });
        if (job.quorum) {
          pickList(parent, "Optional quorum members", spec.jobs.filter(item => item !== job && item.kind === "harness" &&
            (job.needs?.includes(item.id) || seatFor(job.seat)?.needs?.includes(item.seat))), job.quorum.members, values => {
            job.quorum.members = values;
            changed(job.quorum.selection === "reported-available");
          });
          const input = textField(parent, "Minimum passing reports", job.quorum.minimum, value => { job.quorum.minimum = Number(value); changed(); });
          input.type = "number"; input.min = 1; input.max = 32;
          const timeout = textField(parent, "Logical wait timeout (seconds, optional)", job.quorum.timeout_seconds, value => {
            if (value === "") delete job.quorum.timeout_seconds; else job.quorum.timeout_seconds = Number(value);
            changed();
          });
          timeout.type = "number"; timeout.min = 1; timeout.max = 1800;
          const parallel = textField(parent, "Maximum concurrent optional reports (optional)", job.quorum.max_parallel, value => {
            if (value === "") delete job.quorum.max_parallel; else job.quorum.max_parallel = Number(value);
            changed();
          });
          parallel.type = "number"; parallel.min = 1; parallel.max = Math.max(1, job.quorum.members.length);
          selectField(parent,"Reply protocol",[["report","Ordinary passing reports"],["status-v1","Correlated typed responses"]],job.quorum.reply_format || "report",value=>{
            if (value === "report") {
              delete job.quorum.reply_format;
              delete job.quorum.selection;
              delete job.quorum.required_available;
            } else job.quorum.reply_format = value;
            changed(true);
          });
          if(job.quorum.reply_format){
            selectField(parent,"Continuation selection",[["all","Every valid response"],["reported-available","Only reported available responses"]],job.quorum.selection || "all",value=>{
              if (value === "all") {
                delete job.quorum.selection;
                delete job.quorum.required_available;
              } else job.quorum.selection = value;
              changed(true);
            });
            if (job.quorum.selection === "reported-available") {
              pickList(parent, "Replies that must be available", spec.jobs.filter(item => job.quorum.members.includes(item.id)),
                job.quorum.required_available || [], values => {
                  if (values.length) job.quorum.required_available = values;
                  else delete job.quorum.required_available;
                  changed();
                }).dataset.requiredAvailable = "";
              parent.append(element("p", "Each chosen reply counts toward the minimum. If it is missing or unavailable, another reply cannot replace it.", "hint"));
            }
            parent.append(element("p","All members must be addressed request responders. Available-only selection waits for enough responses reporting availability; other statuses do not count. No reported answer is verified fact or additional authority.","hint"));
          }
          parent.append(element("p", "This cap is additional to workspace, project, run and seat limits. Uncertain process ownership remains occupied. An operator may withdraw an unstarted optional slot; a withdrawn slot cannot satisfy the quorum.", "hint"));
          parent.append(element("p", "The optional deadline starts when all mandatory prerequisites pass (or first Start if none). Pause time counts. Timely results remain eligible even if capacity delays dispatch. An expired threshold blocks this continuation; late reports stay retained but cannot satisfy it.", "hint"));
          parent.append(element("p", "Use minimum/adaptive participation, explicitly exclude these members from required jobs, reserve one claim for each member and set one attempt per job. Other prerequisites remain mandatory. After any required replies, the earliest eligible results fill the remaining places. No native session waits. Server preview validates scope.", "hint"));
        }
      }
      if (job.kind === "harness" && !job.acceptance && !job.mcp && assignment.team.architecture && seatFor(job.seat)?.custom_role?.behaviors.includes("observe")) {
        selectField(parent, "Observer activation", [["off", "Ordinary report"], ["on", "Scoped lifecycle metadata report"]],
          job.observe_jobs ? "on" : "off", value => {
            if (value === "off") { delete job.observe_jobs; delete job.observer_trigger; }
            else job.observe_jobs ??= [];
            changed(true);
          });
        if (job.observe_jobs) {
          pickList(parent, "Observed prerequisite jobs", spec.jobs.filter(item => item !== job && (job.needs?.includes(item.id) || seatFor(job.seat)?.needs?.includes(item.seat))), job.observe_jobs, values => {
            job.observe_jobs = values; changed();
          });
          selectField(parent, "Observation trigger", [["off", "After every selected subject passes"], ["on", "Only when settled events reach a threshold"]], job.observer_trigger ? "on" : "off", value => {
            if (value === "off") delete job.observer_trigger;
            else job.observer_trigger ??= {events: ["attempt-failed"], minimum: 1};
            changed(true);
          });
          if (job.observer_trigger) {
            resourceGateFields(parent,job.observer_trigger,changed);
            const supported = ["attempt-passed", "attempt-failed", "attempt-cancelled", "attempt-interrupted", "job-blocked", "job-skipped"];
            const subscription = assignment.team.architecture.observers?.find(item => item.seat === job.seat);
            pickList(parent, "Trigger events (must be subscribed)", supported.filter(id => subscription?.events.includes(id)).map(id => ({id})), job.observer_trigger.events, values => { job.observer_trigger.events = values; changed(); });
            const threshold = textField(parent, "Minimum matching distinct subjects", job.observer_trigger.minimum, value => { job.observer_trigger.minimum = Number(value); changed(); });
            threshold.type = "number"; threshold.min = 1; threshold.max = 32;
            parent.append(element("p", "Conditional observers are reserved optional metadata-only stages with one claim each. Select required jobs or other reserved conditional stages as exact observed subjects. Only explicitly subscribed metadata is exposed. If the threshold is not reached, no native call occurs. Subject failures remain failures.", "hint"));
          }
          parent.append(element("p", "Requires a cumulative work contract, an explicit live observe channel and metadata-only seat context. Do not select source, shared guidance, prerequisite content, native tools, retrieval or structured retry. Only approved scoped lifecycle metadata is delivered; the backend validates scope. Advice does not authorize actions.", "hint"));
        }
      }
      if (job.kind === "harness" && !job.acceptance && !job.mcp && assignment.team.architecture) {
        selectField(parent, "Bounded adaptive stage", [["off","No conditional action"],["replicate","Replicate exact task"],["investigate","Investigate"],["reassign-settled","Reassign unsuccessful work"],["escalate-fresh","Escalate to selected seat"]], job.adaptive_gate?.kind || "off", value => {
          if (value === "off") delete job.adaptive_gate;
          else job.adaptive_gate = {...(job.adaptive_gate || {source:"",events:["attempt-failed"]}),kind:value};
          changed(true);
        });
        if (job.adaptive_gate) {
          resourceGateFields(parent,job.adaptive_gate,changed);
          const sources = spec.jobs.filter(item => item !== job && item.kind === "harness" && item.seat !== job.seat && !item.observe_jobs && !item.quorum && !item.request_gate && !item.acceptance && !item.mcp && !item.managed_reply && !item.fresh_action);
          selectField(parent,"Exact settled origin job", [["","Choose job"],...sources.map(item => [item.id,item.id])], job.adaptive_gate.source, value => { job.adaptive_gate.source = value; changed(); });
          const events = job.adaptive_gate.kind === "reassign-settled" ? ["attempt-failed","attempt-blocked","job-blocked","attempt-interrupted"] : ["attempt-passed","attempt-failed","attempt-cancelled","attempt-interrupted","job-blocked","job-skipped","attempt-blocked"];
          pickList(parent,"Activate on recorded terminal events",events.map(id=>({id})),job.adaptive_gate.events,values=>{job.adaptive_gate.events=values;changed();});
          pickList(parent,"Additional watched jobs (optional)",sources.filter(item=>item.id!==job.adaptive_gate.source),job.adaptive_gate.watch || [],values=>{
            if (values.length) {job.adaptive_gate.watch=values;job.adaptive_gate.minimum??=1;}
            else {delete job.adaptive_gate.watch;delete job.adaptive_gate.minimum;}
            changed(true);
          });
          if (job.adaptive_gate.watch) {
            const minimum = textField(parent,"Minimum matching subjects (primary origin must match)",job.adaptive_gate.minimum,value=>{job.adaptive_gate.minimum=Number(value);changed();});
            minimum.type="number";minimum.min=1;minimum.max=job.adaptive_gate.watch.length+1;
          }
          const veto = ["attempt-passed","attempt-failed","attempt-cancelled","attempt-interrupted","job-blocked","job-skipped","attempt-blocked"];
          pickList(parent,"Veto on any watched terminal event",veto.map(id=>({id})),job.adaptive_gate.veto_events || [],values=>{
            if (values.length) job.adaptive_gate.veto_events=values;else delete job.adaptive_gate.veto_events;changed();
          });
          selectField(parent,"Advisory council",[["off","No council"],["on","Require scoped observer support"]],job.adaptive_gate.council?"on":"off",value=>{
            if(value==="off")delete job.adaptive_gate.council;else job.adaptive_gate.council??={advisors:[],minimum_support:1};changed(true);
          });
          if(job.adaptive_gate.council){
            const advisors=spec.jobs.filter(item=>item!==job && item.seat!==job.seat && item.observer_trigger && assignment.team.architecture.observers?.some(observer=>observer.seat===item.seat && observer.mode==="advisory"));
            pickList(parent,"Exact conditional advisor jobs",advisors,job.adaptive_gate.council.advisors,values=>{job.adaptive_gate.council.advisors=values;changed();});
            const support=textField(parent,"Minimum support",job.adaptive_gate.council.minimum_support,value=>{job.adaptive_gate.council.minimum_support=Number(value);changed();});
            support.type="number";support.min=1;support.max=Math.max(1,job.adaptive_gate.council.advisors.length);
            parent.append(element("p","All advisors must settle. Opposition or missing/invalid advice holds this action; abstention is not support. Each advisor needs its own explicit subscription to the exact origin and watched subjects. Only the approved action ID and digest, not its private task text, are supplied with observer metadata.","hint"));
          }
          parent.append(element("p","Use an optional reserved stage with exactly the origin, watched jobs and advisors as its metadata waits. Earlier reserved stages may be sources; ordinary hard dependencies cannot depend on optional stages. Keep paths within the primary origin scope; replication keeps the exact task and query. No report content, hidden inference, new authority or override of required outcomes.","hint"));
        }
        selectField(parent, "Reviewed managed reply", [["off","No deferred reply"],["on","Continue in a fresh activation"]],
          job.managed_reply ? "on" : "off", value=>{
            if(value==="off")delete job.managed_reply;else {delete job.fresh_action;job.managed_reply??={proposal:""};}changed(true);
          });
        if(job.fresh_action) parent.append(element("p", "Pinned fresh action: " + job.fresh_action.kind + " · " + job.fresh_action.run + " / " + job.fresh_action.job + ". A separate approved one-activation plan is required; no origin report or authority is copied.", "hint"));
        if(job.managed_reply){
          textField(parent,"Managed proposal digest",job.managed_reply.proposal,value=>{job.managed_reply.proposal=value.trim();changed();});
          textField(parent,"Released evidence query digest (optional)",job.managed_reply.query,value=>{if(value.trim())job.managed_reply.query=value.trim();else delete job.managed_reply.query;changed();});
          parent.append(element("p","Requires the original requester, a current reviewed child, isolated role-only context, no sources/tools/dependencies, and one exact single-activation review plan. The old target draft may be replaced, but the child evidence and grant must still be valid. No native session is restored.","hint"));
        }
      }
      if (job.kind === "harness" && !job.acceptance && !job.mcp) {
        navigationFields(parent, job, owner);
        const retrieval = textField(parent, "Targeted lexical context query (optional)", job.retrieval_query, value => {
          if (!value.trim()) delete job.retrieval_query;
          else job.retrieval_query = value;
          changed();
        });
        retrieval.maxLength = 128;
        parent.append(element("p", "Uses bounded redacted matches instead of full source and selected prerequisite content. No match is not proof of absence.", "hint"));
        selectField(parent, "Retry context", [["cold", "Fresh activation"], ["structured", "Fresh activation with validated prior-attempt metadata"]],
          job.restart_context || "cold", value => {
            if (value === "cold") delete job.restart_context;
            else job.restart_context = value;
            changed();
          });
      }
      editSatisfaction(parent, job);
      parent.append(button("Remove task", () => {
        if (!window.confirm("Remove " + job.id + " from the plan draft and its job references?")) return;
        spec.jobs = spec.jobs.filter(item => item !== job);
        replaceId(job.id);
        active = spec.jobs[0]?.id;
        changed(true);
        $("execution-add").focus();
      }));
    }
    function editAcceptance(parent, job) {
      const label = element("label", null, "check-row");
      const check = document.createElement("input");
      check.type = "checkbox";
      check.checked = Boolean(job.acceptance);
      check.onchange = () => {
        if (check.checked) {
          job.acceptance = {};
          job.needs = [];
          delete job.paths;
          delete job.mcp;
          delete job.native_skill;
          delete job.navigation;
          delete job.guidance;
          delete job.disclose;
          delete job.routes;
          delete job.restart_context;
          delete job.retrieval_query;
          delete job.observe_jobs;
          delete job.observer_trigger;
          delete job.adaptive_gate;
          delete job.managed_reply;
          delete job.fresh_action;
          delete job.quorum;
          delete job.request_gate;
          delete job.request_payload;
        } else {
          delete job.acceptance;
          if (spec.work_contract?.verification_reserve) delete spec.work_contract.verification_reserve[job.id];
          job.paths = [];
        }
        jobChanged();
      };
      label.append(check, "Source-blind acceptance reviewer");
      parent.append(label);
      if (!job.acceptance) return;
      parent.append(element("p", "Enter the approved numeric or boolean output fields for each candidate check.", "hint"));
      for (const dependency of spec.jobs.filter(item => item.candidate)) {
        const fields = job.acceptance[dependency.id] || [];
        textField(parent, "Approved fields from " + dependency.id, fields.join(", "), value => {
          const fields = value.split(",").map(field => field.trim()).filter(Boolean);
          if (fields.length) job.acceptance[dependency.id] = fields;
          else delete job.acceptance[dependency.id];
          job.needs = Object.keys(job.acceptance);
          changed();
        });
      }
    }
    function editNativeCheck(parent, job) {
      const label = element("label", null, "check-row");
      const check = document.createElement("input");
      check.type = "checkbox";
      check.checked = Boolean(job.mcp);
      check.dataset.nativeMcp = "";
      check.onchange = () => {
        if (check.checked) {
          delete job.navigation;
          job.mcp = {tool: nativeCsvTool, input: head ? {commit: head} : {}};
          delete job.restart_context;
          delete job.retrieval_query;
          delete job.observe_jobs;
          delete job.observer_trigger;
          delete job.adaptive_gate;
          delete job.managed_reply;
          delete job.fresh_action;
          delete job.quorum;
          delete job.request_gate;
          delete job.request_payload;
        }
        else delete job.mcp;
        jobChanged();
        $("execution-job").querySelector("[data-native-mcp]")?.focus();
      };
      label.append(check, document.createTextNode("Verify one committed CSV through Codex MCP"));
      parent.append(label);
      if (job.mcp) showToolInputs(parent, job.mcp);
    }
    function editTool(parent, job) {
      const pins = catalog.filter(tool => contract(tool.ref)).map(tool => [tool.ref, tool.ref]);
      if (job.tool && !pins.some(([ref]) => ref === job.tool)) pins.push([job.tool, job.tool + " · unavailable"]);
      const picker = selectField(parent, "Pinned tool version", [["", "Choose a version"], ...pins], job.tool, value => {
        job.tool = value;
        delete job.candidate;
        if (catalog.find(item => item.ref === value)?.recipe === "project-python") {
          job.candidate = true;
          delete job.input_file;
          job.needs = spec.jobs.filter(item => item.kind === "edit").map(item => item.id);
        }
        if (!("input_file" in job)) job.input = {};
        jobChanged();
        $("execution-job").querySelector("[data-tool-pin]").focus();
      });
      picker.dataset.toolPin = "";
      if (!job.tool) return;
      const summary = catalog.find(tool => tool.ref === job.tool);
      if (summary) parent.append(element("p", summary.description, "hint"));
      if (job.candidate || summary?.recipe === "project-python") {
        parent.append(element("p", "Runs on the combined tree from every edit job.", "hint"));
        return;
      }
      const modes = [["inline", "Enter values here"], ["file", "Use a committed JSON file"]];
      selectField(parent, "Tool inputs", modes, "input_file" in job ? "file" : "inline", value => {
        if (value === "file") { delete job.input; job.input_file = ""; }
        else { delete job.input_file; job.input = {}; }
        jobChanged();
        $("execution-job").querySelector("[data-tool-input-mode]").focus();
      }).dataset.toolInputMode = "";
      if ("input_file" in job) {
        textField(parent, "Committed input file", job.input_file, value => { job.input_file = value; changed(); });
        if (job.tool === nativeCsvTool) parent.append(element("p",
          "Include path, column and expected IDs in the file. The plan supplies the commit.", "hint"));
      } else if (summary && contract(job.tool)) showToolInputs(parent, job);
      else parent.append(element("p", "Select a registered tool version to edit input values.", "hint"));
    }
    function editSatisfaction(parent, job) {
      const selected = (spec.satisfaction || []).includes(job.id);
      if (!selected && (job.kind !== "tool" || !job.tool || job.tool === scopeTool || !("input_file" in job))) return;
      const group = element("fieldset", null, "execution-choices");
      group.append(element("legend", "Satisfaction gate"));
      const check = element("input");
      const issue = satisfactionIssue(job);
      check.type = "checkbox";
      check.dataset.satisfactionCheck = "";
      check.checked = selected;
      check.disabled = Boolean(issue && !selected);
      check.onchange = () => {
        spec.satisfaction = changeSelection(spec.satisfaction || [], job.id, check.checked);
        if (issue) {
          changed(true);
          parent.querySelector("h3").focus();
        } else changed();
      };
      const label = element("label");
      label.append(check, "Skip other work if this independent check passes");
      group.append(label);
      if (issue) group.append(element("p", issue));
      parent.append(group);
    }
    function showToolInputs(parent, job) {
      const group = element("div", null, "execution-inputs");
      parent.append(group);
      const ref = job.tool;
      if (!contracts.has(ref)) {
        contracts.set(ref, api("tools-show", {ref}).catch(error => {
          contracts.delete(ref);
          throw error;
        }));
      }
      group.append(element("p", "Loading input fields…", "hint"));
      contracts.get(ref).then(tool => {
        if (!group.isConnected || job.tool !== ref) return;
        group.replaceChildren();
        if (tool.inputs.type !== "object" || Object.values(tool.inputs.properties).some(schema =>
          schema.type !== "string" && !(schema.type === "array" && schema.items.type === "string"))) {
          group.append(element("p", "Use a committed input file for this tool contract.", "hint"));
          return;
        }
        const values = object(job.input) ? job.input : {};
        for (const [key, schema] of Object.entries(tool.inputs.properties)) {
          const multi = schema.type === "array";
          const row = element("div", null, "execution-input-row");
          group.append(row);
          const value = multi && Array.isArray(values[key]) ? values[key].join("\n") : values[key];
          const write = next => {
            job.input = values;
            values[key] = multi ? lines(next) : next;
            changed();
          };
          const input = textField(row, (names[key] || key) + (multi ? " (one per line)" : ""), value, write, multi);
          if (!multi) input.maxLength = schema.maxLength;
          if (head && ["commit", "base", "head"].includes(key)) {
            row.append(button("Use current commit", () => { input.value = head; write(head); }));
          }
          if (multi && schema.minItems === 0) {
            row.append(button("Use empty list", () => { input.value = ""; write(""); }));
          }
        }
      }).catch(error => {
        if (group.isConnected) group.replaceChildren(element("p", error.message, "hint"));
      });
    }
    function clearReviewJob(id) {
      const review = spec.review;
      if (!review) return false;
      const cleared = review.authors.includes(id) || review.criteria.some(criterion => criterion.evidence.includes(id));
      review.authors = changeSelection(review.authors, id, false);
      for (const criterion of review.criteria) criterion.evidence = changeSelection(criterion.evidence, id, false);
      return cleared;
    }
    function renderSeries(parent) {
      const jobs = spec.jobs.filter(job => job.observer_trigger || job.adaptive_gate);
      if (!spec.series && jobs.length < 2) return;
      const area = element("details");
      area.dataset.series = "";
      area.open = Boolean(spec.series);
      area.append(element("summary", "Run conditional stages in order"),
        element("p","Select two to eight stages in execution order. Each waits for the previous stage to settle. A failure stops the series unless peer fallback is enabled. Skipped stages use no claims.", "hint"));
      const order = element("p");
      order.setAttribute("aria-live","polite");
      const describe = () => {
        order.textContent = spec.series ? spec.series.jobs.join(" → ") : "No shared limit";
      };
      const limit = textField(area,"Maximum stages that may start",spec.series?.max_activations ?? 1, value => {
        if (spec.series) { spec.series.max_activations = Number(value); changed(); }
      });
      limit.type = "number"; limit.min = 1; limit.max = 8;
      const repeat = element("input");
      repeat.type = "checkbox";
      repeat.checked = Boolean(spec.series?.stop_on_repeat);
      const label = element("label");
      label.append(repeat," Stop after two identical reports");
      area.append(label);
      const fallback = element("input");
      fallback.type = "checkbox";
      fallback.checked = Boolean(spec.series?.first_success);
      fallback.onchange = updateOptions;
      const fallbackLabel = element("label");
      fallbackLabel.append(fallback," Try another approved seat after failure. Stop at the first passing report.");
      area.append(fallbackLabel);
      const milestones = textField(area, "Progress milestone IDs (optional, one per line)",
        spec.series?.milestones?.join("\n"), () => updateOptions(), true);
      milestones.dataset.milestones = "";
      area.append(element("p", "Adaptive reports must list supported IDs in JSON. Missing progress, regression or a complete list stops further stages. Protected checks still apply.", "hint"));
      const cooldown = textField(area,"Stages to skip after each start",spec.series?.cooldown_stages, () => updateOptions());
      cooldown.type = "number"; cooldown.min = 0; cooldown.max = 7;
      const increase = element("input");
      increase.type = "checkbox";
      increase.checked = Boolean(spec.series?.stop_on_increase);
      const stop = element("label");
      stop.append(increase," Stop the series if measured usage rises between consecutive stages");
      area.append(stop);
      increase.onchange = updateOptions;
      const reset = textField(area,"Reset below (optional)",spec.series?.rearm_below, () => updateOptions());
      reset.type = "number"; reset.min = 1;
      area.append(element("p","Use the same resource condition on each stage. After a start, another stage must measure below this value before the next activation.", "hint"));
      function updateOptions() {
        if (!spec.series) return;
        if (fallback.checked) spec.series.first_success = true;
        else delete spec.series.first_success;
        if (milestones.value.trim()) spec.series.milestones = milestones.value.trim().split(/\s+/);
        else delete spec.series.milestones;
        if (increase.checked) spec.series.stop_on_increase = true;
        else delete spec.series.stop_on_increase;
        if (cooldown.value) spec.series.cooldown_stages = Number(cooldown.value);
        else delete spec.series.cooldown_stages;
        if (repeat.checked) spec.series.stop_on_repeat = true;
        else delete spec.series.stop_on_repeat;
        if (reset.value) spec.series.rearm_below = Number(reset.value);
        else delete spec.series.rearm_below;
        changed();
      }
      repeat.onchange = updateOptions;
      pickList(area, "Stage order", jobs, spec.series?.jobs || [], values => {
        if (values.length) {
          spec.series = {jobs:values, max_activations:Number(limit.value)};
          updateOptions();
        }
        else delete spec.series;
        describe();
        changed();
      });
      describe();
      area.append(order);
      parent.append(area);
    }
    function renderExchange(parent) {
      const requesters = spec.jobs.filter(job => job.max_requests);
      const readers = spec.jobs.filter(job => job.quorum);
      if (!spec.exchange && !(requesters.length && readers.length)) return;
      const area = element("details");
      area.dataset.exchange = "";
      area.open = Boolean(spec.exchange);
      area.append(element("summary", "Repeat a request round"),
        element("p", "Each extra round reserves a continuation and every reply slot. Check the claim limit and quorum timeout before preview.", "hint"));
      const mode = selectField(area, "Typed request rounds", [["0","Off"], ...[1,2,3,4].map(n => [String(n), String(n)])],
        spec.exchange?.rounds ?? 0, value => {
          if (value === "0") delete spec.exchange;
          else {
            spec.exchange ??= {requester: requesters[0]?.id || "", continuation: readers[0]?.id || "", kinds:["clarify"]};
            spec.exchange.rounds = Number(value);
          }
          changed(true);
          parent.querySelector("[data-rounds]")?.focus();
        });
      mode.dataset.rounds = "";
      if (spec.exchange) {
        for (const [key, label, jobs] of [["requester","First requester",requesters],["continuation","Final continuation",readers]]) {
          selectField(area, label, jobs.map(job => [job.id, job.id]), spec.exchange[key],
            value => { spec.exchange[key] = value; changed(); });
        }
        selectField(area, "Replies needed", [["minimum","Approved minimum"],["all-requested","All requested replies"]],
          spec.exchange.wait || "minimum", value => {
            if (value === "minimum") delete spec.exchange.wait;
            else spec.exchange.wait = value;
            changed();
          });
        pickList(area, "Allowed questions", ["clarify","investigate","challenge"].map(id => ({id})),
          spec.exchange.kinds, values => { spec.exchange.kinds = values; changed(); });
        const exchange = spec.exchange;
        const members = spec.jobs.find(job => job.id === exchange.continuation)?.quorum?.members || [];
        for (const member of members) {
          const pair = [["question_bytes","Question"],["reply_text_bytes","Reply text"]];
          const fields = pair.map(([key,label]) => {
            const input = textField(area, label + " bytes for " + member, exchange.limits?.[member]?.[key], () => {
              const limits = new Map(Object.entries(exchange.limits || {}));
              if (fields.some(field => field.value)) {
                limits.set(member, Object.fromEntries(pair.map(([name], i) => [name,Number(fields[i].value || 1024)])));
              } else limits.delete(member);
              if (limits.size) exchange.limits = Object.fromEntries(limits);
              else delete exchange.limits;
              changed();
            });
            input.type = "number"; input.min = 1; input.max = 1024; input.placeholder = "1024";
            return input;
          });
        }
        const options = list => list.map(id => [id,id]);
        selectField(area, "Question selection", [["choose","Requester chooses within approved rules"],
          ["rule-order","Follow approved rule order"]], exchange.selection || "choose", value => {
          if (value === "choose") delete exchange.selection;
          else exchange.selection = value;
          changed();
        });
        for (const [index,rule] of (exchange.rules || []).entries()) {
          const row = element("fieldset");
          row.append(element("legend","Question " + (index + 1)));
          selectField(row,"When",options(["initial","available","unavailable","denied","unknown","stale"]),
            rule.when,value => {
              rule.when = value;
              if (value === "initial") { delete rule.from_member; delete rule.minimum_replies; }
              changed(true);
            });
          if (rule.when !== "initial") {
            selectField(row,"Prior respondent",[["","Any eligible respondent"],...options(members)],
              rule.from_member || "",value => {
                if (value) { rule.from_member = value; delete rule.minimum_replies; }
                else delete rule.from_member;
                changed(true);
              });
            if (!rule.from_member) {
              const minimum=textField(row,"Minimum distinct matching respondents",rule.minimum_replies ?? 1,value=>{
                if (Number(value) === 1) delete rule.minimum_replies;
                else rule.minimum_replies=Number(value);
                changed();
              });
              minimum.type="number"; minimum.min=1; minimum.max=members.length;
            }
          }
          selectField(row,"Ask",options(members),rule.member,value => { rule.member = value; changed(); });
          selectField(row,"Question type",options(exchange.kinds),rule.kind,value => { rule.kind = value; changed(); });
          textField(row,"Approved question",rule.message,value => { rule.message = value; changed(); },true);
          if (index) row.append(button("Move question up", () => {
            exchange.rules.splice(index - 1, 0, exchange.rules.splice(index, 1)[0]);
            changed(true);
          }));
          row.append(button("Remove question", () => {
            exchange.rules.splice(index,1);
            if (!exchange.rules.length) {
              delete exchange.rules;
              delete exchange.selection;
            }
            changed(true);
          }));
          area.append(row);
        }
        const add = button("Add approved question", () => {
          (exchange.rules ??= []).push({when:"initial", member:members[0],kind:exchange.kinds[0],message:""});
          changed(true);
        });
        const reason = !members.length ? "Choose a responder first." : !exchange.kinds.length ?
          "Select a question type first." : exchange.rules?.length >= 64 ? "The limit is 64 questions." : "";
        add.disabled = Boolean(reason);
        area.append(add);
        if (reason) {
          add.title = reason;
          area.append(element("p",reason,"hint"));
        }
      }
      parent.append(area);
    }
    function editReview() {
      const parent = $("execution-review");
      parent.replaceChildren();
      const header = element("div", null, "execution-subhead");
      const title = element("h3", "Acceptance criteria");
      title.id = "execution-review-heading";
      header.append(title);
      parent.append(header);
      const mode = selectField(parent, "Work contract", [["legacy", "Existing per-job limits"],
        ["exact", "Exact required jobs and cumulative claim limits"],
        ["minimum", "Minimum required jobs with optional reports"],
        ["adaptive", "Adaptive envelope (bounded approved stages)"]], spec.work_contract ? (spec.work_contract.participation || "exact") : "legacy", value => {
        if (value === "legacy") delete spec.work_contract;
        else {
          spec.work_contract ??= {};
          spec.work_contract.participation = value;
          if (value === "exact") delete spec.work_contract.required_jobs;
          else spec.work_contract.required_jobs ??= spec.jobs.map(job => job.id);
        }
        changed(true);
        parent.querySelector("[data-work-contract-mode]")?.focus();
      });
      mode.dataset.workContractMode = "";
      const reports = spec.jobs.filter(job => job.kind === "harness" && !job.acceptance);
      if (reports.length || spec.preservation) {
        const area = element("details");
        area.dataset.preservation = "";
        area.open = Boolean(spec.preservation);
        area.append(element("summary", "Save report checkpoints"),
          element("p", "Record references when reports settle. No report text is copied. The limit is shared across selected jobs.", "hint"));
        const budget = textField(area, "Maximum checkpoints per run", spec.preservation?.max_captures ?? 1, value => {
          if (spec.preservation) { spec.preservation.max_captures = Number(value); changed(); }
        });
        budget.type = "number"; budget.min = 1; budget.max = 8;
        const threshold = textField(area, "Save from this prompt size (optional, bytes)", spec.preservation?.minimum_prompt_bytes, value => {
          if (!spec.preservation) return;
          if (value) spec.preservation.minimum_prompt_bytes = Number(value);
          else delete spec.preservation.minimum_prompt_bytes;
          changed();
        });
        threshold.type = "number";
        threshold.dataset.captureThreshold = "";
        threshold.min = 1;
        threshold.max = 1000000000;
        area.append(element("p", "If the prompt size cannot be verified, save on settlement within the same budget.", "hint"));
        pickList(area, "Reports to preserve", reports, spec.preservation?.jobs || [], values => {
          if (values.length) spec.preservation = {jobs:values, max_captures:Number(budget.value), fallback:"settlement",
            ...(threshold.value ? {minimum_prompt_bytes:Number(threshold.value)} : {})};
          else delete spec.preservation;
          changed();
        });
        parent.append(area);
      }
      renderExchange(parent);
      renderSeries(parent);
      if (spec.work_contract) {
        if (["minimum", "adaptive"].includes(spec.work_contract.participation)) {
          pickList(parent, "Required jobs", spec.jobs, spec.work_contract.required_jobs || [], values => {
            spec.work_contract.required_jobs = values;
            changed();
          });
          parent.append(element("p", "Optional ordinary report leaves and explicitly reserved conditional stages are eligible for bounded participation. Mandatory checks, hard dependencies and reviewed work remain required. Participation alone does not authorize automatic adaptation.", "hint"));
        }
        const cutoff = textField(parent, "Start new attempts before (UTC, optional)", spec.work_contract.claim_before, value => {
          if (value === "") delete spec.work_contract.claim_before;
          else spec.work_contract.claim_before = value;
          changed();
        });
        cutoff.placeholder = "2030-01-31T16:00:00Z";
        cutoff.dataset.claimBefore = "";
        parent.append(element("p", "Use YYYY-MM-DDTHH:MM:SSZ. The deadline includes retries and managed children. Running attempts can finish.", "hint"));
        for (const [key, label, max] of [["max_activations", "Maximum total journal claims (optional)", planningLimits().jobs * 3],
          ["max_attempts_per_job", "Maximum claims per job (optional)", 3],
          ["max_native_parallel", "Concurrent native jobs (optional)", planningLimits().jobs],
          ["max_native_activations", "Total native attempts including retries (optional)", planningLimits().jobs * 3],
          ["max_depth", "Maximum dependency depth (optional)", planningLimits().jobs]]) {
          const input = textField(parent, label, spec.work_contract[key], value => {
            if (value === "") delete spec.work_contract[key];
            else spec.work_contract[key] = Number(value);
            changed();
          });
          input.type = "number";
          input.min = 1;
          if (Number.isFinite(max)) input.max = max;
        }
        if (assignment.team.architecture) {
          const groups = assignment.team.architecture.groups || [];
          const selected = spec.work_contract.group_limits || {};
          const groupIds = new Set(groups.map(group => group.id));
          // Do not silently change a draft when a group was removed or renamed.
          for (const id of Object.keys(selected).filter(id => !groupIds.has(id))) {
            parent.append(element("p", "Resource limit references missing group " + id + ". Remove it before approval.", "hint"),
              button("Remove limit for " + id, () => {
                delete selected[id];
                if (!Object.keys(selected).length) delete spec.work_contract.group_limits;
                changed(true);
              }));
          }
          for (const group of groups) {
            for (const [key, label, max] of [["max_activations", "total claims", planningLimits().jobs * 3],
              ["max_parallel", "concurrent claims", assignment.team.slots]]) {
              const input = textField(parent, group.label + " (" + group.id + ") · " + label + " (optional)", selected[group.id]?.[key], value => {
                if (value === "") {
                  if (spec.work_contract.group_limits?.[group.id]) {
                    delete spec.work_contract.group_limits[group.id][key];
                    if (!Object.keys(spec.work_contract.group_limits[group.id]).length) delete spec.work_contract.group_limits[group.id];
                    if (!Object.keys(spec.work_contract.group_limits).length) delete spec.work_contract.group_limits;
                  }
                } else {
                  spec.work_contract.group_limits ??= {};
                  spec.work_contract.group_limits[group.id] ??= {};
                  spec.work_contract.group_limits[group.id][key] = Number(value);
                }
                changed();
              });
              input.type = "number"; input.min = 1; input.max = max;
            }
          }
          const allowance = textField(parent, "Protected managed descendant approvals (optional; 0 forbids children)", spec.work_contract.managed_child_limit, value => {
            if (value === "") {
              delete spec.work_contract.managed_child_limit;
              delete spec.work_contract.managed_child_max_depth;
              delete spec.work_contract.managed_child_max_parallel;
            } else spec.work_contract.managed_child_limit = Number(value);
            changed();
          });
          allowance.type = "number"; allowance.min = 0; allowance.max = 32;
          {
            const depth = textField(parent, "Maximum managed descendant depth (default 1)", spec.work_contract.managed_child_max_depth, value => {
              if (value === "") delete spec.work_contract.managed_child_max_depth;
              else spec.work_contract.managed_child_max_depth = Number(value);
              changed();
            });
            depth.type = "number"; depth.min = 1; depth.max = 4;
          }
          const parallel = textField(parent, "Maximum concurrent managed descendant claims (optional)", spec.work_contract.managed_child_max_parallel, value => {
            if (value === "") delete spec.work_contract.managed_child_max_parallel;
            else spec.work_contract.managed_child_max_parallel = Number(value);
            changed();
          });
          parallel.type = "number"; parallel.min = 1; parallel.max = 32;
          parent.append(element("p", "Subtree limits count every descendant seat in this run. The optional root allowance reserves part of the total claim budget for separately reviewed and approved single-claim managed descendant runs. Unused or cancelled child approvals are not refunded. Neither setting creates new authority.", "hint"));
        }
        for (const job of spec.jobs.filter(job => job.kind === "tool" || job.acceptance)) {
          const input = textField(parent, "Protected total claims for check " + job.id, spec.work_contract.verification_reserve?.[job.id], value => {
            if (value === "") {
              if (spec.work_contract.verification_reserve) delete spec.work_contract.verification_reserve[job.id];
            } else {
              spec.work_contract.verification_reserve ??= {};
              spec.work_contract.verification_reserve[job.id] = Number(value);
            }
            changed();
          });
          input.type = "number";
          input.min = 1;
          input.max = 3;
        }
        parent.append(element("p", "Reserves an initial claim for every required job. Extra check claims are earmarked until used; unused claims are not reallocated. Not a token or cost limit. Conditional satisfaction and cumulative amendments are not supported.", "hint"));
      }
      const policyMode = selectField(parent, "Bounded retry policy", [["off", "Off"],
        ["propose", "Propose only"], ["rule", "Approved rule; explicitly advance one step"],
        ["automatic", "Automatically retry eligible settled leaves"]],
        spec.retry_policy?.mode || "off", value => {
          if (value === "off") delete spec.retry_policy;
          else spec.retry_policy = {...(spec.retry_policy || {jobs: [], max_retries: 1, cooldown_seconds: 0, repeat_failure_limit: 2}), mode: value};
          changed(true);
          parent.querySelector("[data-retry-policy-mode]")?.focus();
        });
      policyMode.dataset.retryPolicyMode = "";
      if (spec.retry_policy) {
        if (!spec.work_contract) parent.append(element("p", "Enable a cumulative work contract before approval.", "hint"));
        const prerequisites = new Set(spec.jobs.flatMap(job => job.needs || []));
        const eligible = spec.jobs.filter(job => ["tool", "harness"].includes(job.kind) &&
          !prerequisites.has(job.id) && !job.candidate && !job.acceptance && !job.mcp && !job.observe_jobs && !job.adaptive_gate && !job.managed_reply && !job.fresh_action);
        pickList(parent, "Retry eligible leaves in selection order", eligible, spec.retry_policy.jobs, values => {
          spec.retry_policy.jobs = values; changed();
        });
        for (const [key, label, min, max] of [["max_retries", "Maximum retry steps (including manual retries)", 1, 16],
          ["cooldown_seconds", "Cooldown seconds", 0, 3600], ["repeat_failure_limit", "Stop after identical observed failures", 1, 3]]) {
          const input = textField(parent, label, spec.retry_policy[key], value => {
            spec.retry_policy[key] = value === "" ? null : Number(value); changed();
          });
          input.type = "number"; input.min = min; input.max = max;
        }
        const cycle = textField(parent, "Oscillation period limit (optional, 2–8)", spec.retry_policy.cycle_window, value => {
          if(value === "") delete spec.retry_policy.cycle_window;
          else spec.retry_policy.cycle_window=Number(value);
          changed();
        });cycle.type="number";cycle.min=2;cycle.max=8;
        parent.append(element("p", "Only settled failed ordinary leaves qualify. Existing admission and cumulative reserves still apply. Automatic mode is an explicit plan authorization: it re-admits eligible settled failures within the same approved limits, stopping rather than waiting out cooldown or changing scope. Other modes require an explicit operator action. The server checks effective dependencies and exact input revisions.", "hint"));
      }
      const version = textField(parent, "Pinned reusable profile version (optional)", spec.configuration_version, value => {
        if (!value.trim()) delete spec.configuration_version;
        else spec.configuration_version = value.trim();
        changed();
      });
      version.maxLength = 64;
      parent.append(element("p", "Use a version from the project profile catalogue. It must match effective reusable settings; scope and grants remain separately approved.", "hint"));
      const savedCriteria = assignment.criteria.trim();
      if (!savedCriteria && !spec.review) {
        parent.append(element("p", "Save acceptance criteria in Edit assignment brief to bind them to job observations.", "hint"));
        return;
      }
      if (savedCriteria) parent.append(element("p", savedCriteria, "execution-criteria"));
      const choices = [...new Set([savedCriteria, ...lines(savedCriteria).map(line => line.trim())])]
        .filter(text => text && text.length <= 4000);
      const evidenceJobs = spec.jobs.filter(job => reviewKinds.has(job.kind));
      const editJobs = spec.jobs.filter(job => job.kind === "edit");
      const candidate = spec.jobs.some(job => job.candidate) || spec.review?.authors.some(id => editJobs.some(job => job.id === id));
      const authorJobs = (candidate ? [...editJobs, ...evidenceJobs] : evidenceJobs)
        .filter(job => seatFor(job.seat)?.role !== "reviewer");
      const add = button("Bind criterion", () => {
        spec.review ??= {authors: candidate ? editJobs.map(job => job.id) : [authorJobs[0].id], criteria: []};
        const requested = choices.find(text => !spec.review.criteria.some(item => item.requested === text)) || choices[0];
        spec.review.criteria.push({id: numbered("criterion", spec.review.criteria), requested, evidence: []});
        changed(true);
        [...parent.querySelectorAll("[data-criterion]")].at(-1)?.querySelector("select").focus();
      });
      add.disabled = !authorJobs.length || !choices.length || (spec.review?.criteria.length || 0) >= 128;
      header.append(add);
      if (editJobs.length && !candidate) {
        parent.append(element("p", "Open a scoped edit’s attempt in Live Office to inspect its patch. " +
          "Add a project check on the combined candidate to use edit jobs as review authors.", "hint"));
        parent.append(button("Register a project check", async () => {
          await $("tools").onclick();
          if ($("catalog-dialog").open) {
            $("project-check").open = true;
            $("check-ref").focus();
          }
        }));
      }
      if (add.disabled) {
        add.title = !authorJobs.length ? "Give a task to a non-reviewer to bind a criterion." :
          !choices.length ? "Save a criterion of up to 4,000 characters." : "The limit is 128 criteria.";
        parent.append(element("p", add.title, "hint"));
      }
      if (!spec.review) return;
      const review = spec.review;
      pickList(parent, "Author jobs", authorJobs, review.authors, ids => {
        const removedUnavailable = review.authors.some(id => !ids.includes(id) && !authorJobs.some(job => job.id === id));
        review.authors = ids;
        changed();
        if (removedUnavailable) editReview();
      });
      if (!review.authors.length) {
        parent.append(element("p", "Choose an author job or remove the criterion bindings.", "hint"));
      }
      const reviewers = assignment.team.nodes.filter(seat => seat.role === "reviewer")
        .map(seat => [seat.id, seatName(seat.id)]);
      if (review.reviewer && !reviewers.some(([id]) => id === review.reviewer)) {
        reviewers.push([review.reviewer, review.reviewer + " · unavailable"]);
      }
      selectField(parent, "Reviewer seat", [["", "Independent human reviewer"], ...reviewers], review.reviewer,
        value => { if (value) review.reviewer = value; else delete review.reviewer; changed(); });
      parent.append(element("p", candidate ?
        "Bind each criterion to an independent project check on the combined tree." :
        "Bind each criterion to a check owned by the selected reviewer seat.", "hint"));
      for (const criterion of review.criteria) {
        const card = element("div", null, "execution-criterion");
        card.dataset.criterion = "";
        parent.append(card);
        const options = choices.map(text => [text, text]);
        if (!choices.includes(criterion.requested)) options.unshift([criterion.requested, criterion.requested]);
        selectField(card, "Saved criterion", options, criterion.requested, value => { criterion.requested = value; changed(); });
        pickList(card, "Observation jobs", evidenceJobs, criterion.evidence, values => {
          const removedUnavailable = criterion.evidence.some(id =>
            !values.includes(id) && !evidenceJobs.some(job => job.id === id));
          criterion.evidence = values;
          changed();
          if (removedUnavailable) editReview();
        });
        card.append(button("Remove binding", () => {
          review.criteria = review.criteria.filter(item => item !== criterion);
          if (!review.criteria.length) delete spec.review;
          changed(true);
          $("execution-review .execution-subhead button")?.focus();
        }));
      }
      if (!candidate) {
        const inputs = element("details");
        inputs.append(element("summary", "Review inputs"));
        textField(inputs, "Committed candidate files (one per line)", (review.candidates || []).join("\n"),
          value => { review.candidates = lines(value); changed(); }, true);
        parent.append(inputs);
      }
    }
    function renderRoster() {
      const list = $("execution-jobs");
      const position = list.scrollTop;
      const search = $("execution-job-search");
      search.hidden = spec.jobs.length <= 10;
      const query = search.hidden ? "" : jobFilter.value.trim().toLowerCase();
      list.replaceChildren();
      for (const job of spec.jobs) {
        const owner = seatName(job.seat);
        const subtitle = kinds[job.kind] + " · " + owner;
        if (query && ![job.id, job.seat, subtitle].some(text => text.toLowerCase().includes(query))) continue;
        const row = element("li");
        const item = button(job.id, () => {
          active = job.id;
          render();
          $("execution-job").querySelector("h3").focus();
        });
        item.dataset.job = job.id;
        item.setAttribute("aria-pressed", String(job.id === active));
        item.append(element("small", subtitle));
        row.append(item);
        list.append(row);
      }
      list.scrollTop = position;
      $("execution-job-empty").hidden = !query || list.childElementCount > 0;
    }
    function render() {
      const current = spec.jobs.find(job => job.id === active);
      $("execution-job").replaceChildren();
      renderRoster();
      starter.hidden = !assignment.team.architecture;
      if (current) editJob($("execution-job"), current);
      else $("execution-job").append(element("p", "Add a task to set its owner, instructions and inputs.", "hint"));
      editReview();
      controls();
    }
    function preview() {
      return request(async current => {
        const args = getArgs();
        clearPreview();
        message("Resolving the saved plan against committed files…");
        const task = ApolloTasks.selection(assignment.id);
        const occurrence = ApolloTasks.occurrence(assignment.id);
        if (task) args.task = task;
        if (occurrence) args.occurrence = occurrence;
        const result = await api("runs-plan", args);
        if (task !== ApolloTasks.selection(assignment?.id) || occurrence !== ApolloTasks.occurrence(assignment?.id)) return;
        if (!current() || teamDirty || assignment.revision !== args.revision) return;
        const updateSummary = renderPreview(result);
        const readiness = $("execution-readiness");
        if (window.ApolloReadiness) {
          readiness.hidden = false;
          const checks = element("details",null,"plan-identity");
          checks.open = Object.values(result.readiness).some(report => !report.ready || report.approval_blocked);
          checks.append(element("summary","Readiness and permissions"));
          const body = element("div");
          checks.append(body);
          readiness.replaceChildren(checks);
          ApolloReadiness.render(body, result, {
            prepare: values => api("runs-prepare-job", {...args, ...values, plan_id:result.id}),
            refresh: preview,
            changed: updateSummary,
          });
        }
        message("");
        controls();
        if (!panel.hidden) {
          $("execution-preview-heading").focus();
          if ($("team-page").dataset.journey === "3") $("guided-steps").scrollIntoView({block:"start"});
        }
      });
    }
    function handoff(result) {
      const summary = element("div", null, "execution-handoff");
      const status = element("p");
      status.setAttribute("role", "status");
      const guided = !$("guided-steps").hidden;
      const office = element("a", guided ? "Review plan in Live Office" : "Open Live Office", "primary execution-office");
      const url = new URL(ApolloProjects.url("/office"), location.origin);
      url.searchParams.set("assignment", result.plan.assignment.id);
      url.searchParams.set("assignment_revision", result.plan.assignment.revision);
      if (result.plan.task) url.searchParams.set("task", result.plan.task.id);
      if (result.plan.occurrence) url.searchParams.set("occurrence", result.plan.occurrence.id);
      if (guided) url.searchParams.set("journey", "review");
      if (result.draft_revision != null) url.searchParams.set("draft_revision", result.draft_revision);
      office.href = url;
      const review = button("Review blocked tasks", () => {
        const job = [...$("execution-readiness").querySelectorAll(".readiness-job")]
          .find(article => result.readiness[article.dataset.job]?.approval_blocked);
        const heading = job?.querySelector("h4");
        if (heading) {
          const checks = heading.closest("details.plan-identity");
          if (checks) checks.open = true;
          heading.tabIndex = -1;
          heading.focus();
        }
      });
      const edit = button("Edit first blocking task", () => {
        const id = Object.keys(result.readiness).find(id => result.readiness[id].approval_blocked);
        if (id) { clearPreview(); controls(); openForWork(id); }
      });
      const update = () => {
        const reports = Object.values(result.readiness);
        const blocked = reports.filter(report => report.approval_blocked).length;
        const pending = reports.filter(ApolloReadiness.needsChecks).length;
        const held = reports.filter(report => !report.ready && !ApolloReadiness.needsChecks(report)).length;
        const readiness = [held && held + (held === 1 ? " task is held at preview." : " tasks are held at preview."),
          pending && pending + (pending === 1 ? " task needs checks." : " tasks need checks.")].filter(Boolean).join(" ");
        status.textContent = blocked ? blocked + (blocked === 1 ? " task blocks" : " tasks block") + " approval. Review the task readiness details." :
          (readiness || "All tasks are ready at preview.") + " Approval comes next.";
        office.hidden = Boolean(blocked);
        review.hidden = !blocked;
        edit.hidden = !blocked;
      };
      summary.append(status, review, edit, office);
      update();
      return {summary, update};
    }
    function renderPreview(result) {
      const parent = $("execution-result");
      const plan = result.plan;
      const title = element("h3", "Frozen plan preview");
      title.id = "execution-preview-heading";
      title.tabIndex = -1;
      const {summary, update} = handoff(result);
      const counts = Object.entries(kinds).flatMap(([kind, label]) => {
        const count = plan.jobs.filter(job => job.kind === kind).length;
        return count ? [`${count} ${label.toLowerCase()}${count === 1 ? "" : "s"}`] : [];
      }).join(" · ");
      const paid = plan.jobs.some(job => job.kind !== "tool" && !job.merge);
      const overview = element("p", [counts, plan.review ? "Independent review" : "No independent review",
        paid ? "Account charges may apply. Cost unknown." : "Local only"].join(" · "), "hint");
      const identity = element("details",null,"plan-identity");
      identity.append(element("summary","Plan identity and execution limits"), facts([
        ["Assignment", plan.assignment.title + " · revision " + plan.assignment.revision],
        ["Plan digest", result.id], ["Git commit", plan.commit],
        ["Slots", Object.entries(plan.limits).map(([scope, value]) => scope + " " + value).join(" · ")],
        ["Satisfaction checks", plan.satisfaction.join(", ")],
        ["Pinned profile", plan.configuration_lineage?.profile],
        ["Bounded retry policy", plan.retry_policy ? `${plan.retry_policy.mode} · ${plan.retry_policy.jobs.join(", ")} · ${plan.retry_policy.max_retries} steps · ${plan.retry_policy.cooldown_seconds}s cooldown · stop at ${plan.retry_policy.repeat_failure_limit} repeated failures` : null],
        ["New attempts before", plan.work_contract?.claim_before],
        ["Concurrent native jobs", plan.work_contract?.max_native_parallel],
        ["Native attempt limit", plan.work_contract?.max_native_activations],
        ["Conditional stages", plan.series ? plan.series.jobs.join(" → ") : null],
        ["Shared stage limit", plan.series?.max_activations],
        ["Peer fallback", plan.series?.first_success ? "Try the next eligible seat after failure. Stop on first pass." : null],
        ["Progress milestones", plan.series?.milestones?.join(", ")],
        ["Stop on identical reports", plan.series?.stop_on_repeat ? "Yes" : null],
        ["Cooldown (stages)", plan.series?.cooldown_stages],
        ["Stop on rising usage", plan.series?.stop_on_increase ? "Yes" : null],
        ["Reset below", plan.series?.rearm_below],
        ["Checkpoint threshold (prompt bytes)", plan.preservation?.minimum_prompt_bytes],
        ["Checkpoint budget", plan.preservation ? plan.preservation.max_captures + " across " + plan.preservation.jobs.join(", ") : null],
        ["Require distinct reported sessions", plan.collective?.groups?.filter(group=>group.require_session_ref).map(group=>group.id).join(", ")],
        ["Question selection", plan.exchange ? (plan.exchange.selection === "rule-order" ? "Approved rule order" : "Requester choice") : null],
        ["Question rules", plan.exchange?.rules?.map((rule,index) =>
          (index+1)+". "+rule.when+(rule.minimum_replies ? " × "+rule.minimum_replies : "")+(rule.from_member ? " from "+rule.from_member : "")+" → "+rule.member+" · "+rule.kind+" · "+rule.message).join("\n")],
        ["Recipient text limits", plan.exchange?.limits ? Object.entries(plan.exchange.limits).map(([key,limits]) =>
          key+" · "+limits.question_bytes+" question bytes · "+limits.reply_text_bytes+" reply bytes").join("\n") : null],
        ["Wait policy", plan.exchange ? (plan.exchange.wait === "all-requested" ? "All requested replies" : "Approved minimum") : null],
        ["Request rounds", plan.exchange?.stages?.map(stage => stage.requester + " to " + stage.continuation).join("\n")],
        ["Work contract", plan.work_contract ? plan.work_contract.participation + " jobs · " + plan.work_contract.max_activations + " total claims · " + plan.work_contract.max_attempts_per_job + " per job" : null],
        ["Subtree resource limits", plan.work_contract?.group_limits ? Object.entries(plan.work_contract.group_limits).map(([id, g]) => id + ": " + (g.max_activations ?? "root") + " claims / " + (g.max_parallel ?? "root") + " concurrent · " + g.jobs.join(", ")).join("\n") : null],
        ["Protected managed descendants", plan.work_contract?.managed_child_limit !== undefined ? plan.work_contract.managed_child_limit + " approvals reserved · depth " + (plan.work_contract.managed_child_max_depth ?? 1) + (plan.work_contract.managed_child_max_parallel ? " · " + plan.work_contract.managed_child_max_parallel + " concurrent descendants" : "") : null],
      ]));
      parent.append(title, overview, ApolloReadiness.accessSummary(plan), summary);
      ApolloReadiness.planAdvice(parent,result,id => { clearPreview(); controls(); openForWork(id); });
      parent.append(identity);
      for (const job of plan.jobs) {
        const owner = plan.assignment.seats.find(seat => seat.id === job.seat);
        const guidance = key => !job.acceptance && (!job.context || job.context.effective.includes(key));
        const card = element("details", null, "execution-preview-job");
        card.open = Boolean(result.readiness?.[job.id]?.approval_blocked);
        card.append(element("summary", job.id + " · " + (owner?.name || job.seat)),
          facts([
            ["Task type", job.merge ? (job.merge.kind === "unverified-exact-recheck-preview" ? "Exact candidate recheck" : "Deterministic checked merge") : kinds[job.kind]], ["Task instruction", job.instruction],
            ["Merge preview", job.merge?.id], ["Merge target tree", job.merge?.target],
            ["Recovery origin",job.merge?.recovery?.current],["Saved decision",job.merge?.recovery?.decision],["Recovery comparison",job.merge?.recovery?.comparison],
            ["Merge parents", job.merge?.parents?.map(item => item.run + " / " + item.checkpoint).join("\n"), "readiness-paths"],
            ["Owner role", owner?.custom_role?.label || owner?.role],
            ["Job restriction",owner?.custom_role?.binding], ["Required input",owner?.custom_role?.required_input],
            ["Required check tool",owner?.custom_role?.check_tool], ["Role task limit",owner?.custom_role?.max_jobs],
            ["Role attempt limit",owner?.custom_role?.max_attempts_per_job], ...ApolloReadiness.contextFacts(job.context),
            ["Effective seat instructions", ApolloReadiness.seatInstructions(job, owner), "readiness-paths"],
            ["Fixed acceptance instructions", job.acceptance_instructions],
            [ApolloReadiness.contextLabels.assignment_note, guidance("assignment_note") ? owner?.note : null],
            ["Seat scope", guidance("written_scope") ? owner?.scope : null],
            ["Effective dependencies", job.needs.join(", ")],
            ["Maximum requests this round", job.max_requests],
            ["Quorum reply protocol", job.quorum?.reply_format === "status-v1" ? "Typed responses; reported status, not verified fact" : null],
            ["Quorum selection",job.quorum?.selection === "reported-available" ? "Reported available only" : null],
            ["Replies that must be available", job.quorum?.required_available?.join(", ") || null],
            ["Recent settled subjects", job.observer_trigger?.event_window ?? job.adaptive_gate?.event_window],
            ["Measured pressure",(job.observer_trigger?.resource_gate || job.adaptive_gate?.resource_gate) ? resourceDescription(job.observer_trigger?.resource_gate || job.adaptive_gate?.resource_gate) : null],
            ["Fresh action",job.fresh_action?.request?JSON.stringify(job.fresh_action,null,2):null,"readiness-paths"], ["Reviewed managed reply",job.managed_reply?.proposal], ["Reply correlation",job.managed_reply?.correlation],
            ["Released selection",job.managed_reply?.selection?JSON.stringify(job.managed_reply.selection,null,2):null,"readiness-paths"],
            ["Adaptive trigger", job.adaptive_gate ? job.adaptive_gate.kind+" · "+job.adaptive_gate.source+" · "+job.adaptive_gate.events.join(", ") : null],
            ["Adaptive watches", job.adaptive_gate?.watch ? job.adaptive_gate.minimum+" matching · "+job.adaptive_gate.watch.join(", ") : null],
            ["Adaptive veto", job.adaptive_gate?.veto_events?.join(", ")],
            ["Advisory council", job.adaptive_gate?.council ? job.adaptive_gate.council.minimum_support+" support · "+job.adaptive_gate.council.advisors.join(", ")+" · opposition or unavailable advice holds" : null],
            ["Observer trigger", job.observer_trigger ? job.observer_trigger.minimum + " matching distinct subjects · " + job.observer_trigger.events.join(", ") : null],
            ["Observed metadata", job.observer_input ? job.observer_input.jobs.join(", ")+" · "+job.observer_input.events.join(", ")+" · limit "+job.observer_input.limit : null],
            ["Approved directed exchanges", job.graph_routes ? (Object.entries(job.graph_routes).map(([id,route])=>id+" · "+route.kind+" · "+route.pass_on+(route.report_fields ? " ("+route.report_fields.join(", ")+")" : "")+(route.correlation?" · "+route.correlation.slice(0,12):"")).join("\n") || "None; order-only") : null],
            ["Permission profile", job.acceptance_profile],
            ["Approved acceptance fields", ApolloReadiness.acceptanceFields(job.acceptance), "readiness-paths"],
            ["Requested read paths", ApolloReadiness.pathLines(job.paths), "readiness-paths"],
            ...ApolloReadiness.accessFacts(job),
            ["Approved input files", ApolloReadiness.pathLines(ApolloReadiness.inputFiles(job)), "readiness-paths"],
            ["Approved replacements", ApolloReadiness.pathLines(job.write_paths), "readiness-paths"],
            ["Approved new files", ApolloReadiness.pathLines(job.new_paths), "readiness-paths"],
            ["Permissions", job.permissions.join("\n")],
            ["Pinned tool", job.tool], ["Tool digest", job.tool_sha256], ["Input digest", job.input_sha256],
            ["Timeout", job.timeout_seconds ? job.timeout_seconds + " seconds" : null],
            ["Runtime settings", job.merge ? "Local checked reconstruction; no native dispatch" : job.kind === "tool" ? "Local catalog" :
              Object.entries(owner?.settings || {}).map(([key, value]) => key + " · " +
                (value ? value + " (" + owner.settings_source[key] + ")" : "Default")).join("\n")],
          ]));
        if (job.navigation) card.append(ApolloReadiness.navigation(job.navigation));
        if (job.native_skill) card.append(ApolloReadiness.nativeSkill(job.native_skill));
        if (job.guidance) {
          const shared = element("details", null, "execution-preview-job");
          shared.append(element("summary", "Shared guidance · exact approved user-turn text"),
            element("p", "Not native activation. " + job.guidance.precedence),
            element("p", "Selection order: " + job.guidance.selection.map(item => item.layer + " / " + item.ref).join("; ")));
          for (const resource of job.guidance.resources) {
            shared.append(element("h4", resource.name + " · " + resource.kind + " · " + resource.origin),
              element("p", "Revision " + resource.revision, "hint"));
            for (const file of resource.files) {
              shared.append(element("p", file.path + " · " + file.bytes + " bytes · SHA-256 " + file.sha256, "hint"),
                element("pre", file.text || "Content not included in this view", "readiness-paths"));
            }
          }
          card.append(shared);
        }
        parent.append(card);
      }
      const review = plan.review_checkpoint;
      if (review) {
        const card = element("details", null, "execution-criterion");
        card.append(element("summary", "Criterion observations"),
          facts([["Review", review.reviewer ? seatName(review.reviewer) : "Independent human reviewer"],
            ["Author jobs", review.authors.map(author => author.job).join(", ")]]));
        for (const item of review.criteria) card.append(facts([
          ["Criterion", item.requested],
          ["Planned observations", item.evidence.map(id => {
            const job = review.observations[id];
            return id + " · " + seatName(job.seat) + " · " + (job.tool || kinds[job.kind]);
          }).join("\n")],
        ]));
        parent.append(card);
      }
      parent.hidden = false;
      return update;
    }
    async function openForWork(jobId, add = false) {
      if (teamDirty || busy) { message("Save the goal and team first, or wait for the current operation."); return; }
      const assignmentId = assignment.id, owner = selectedSeat();
      togglePanel(true);
      if (!spec) await load();
      if (!spec || !editable() || assignment?.id !== assignmentId || (add && selectedSeat() !== owner)) return;
      if (add || jobId) showOptions(true);
      if (add) $("execution-add").click();
      else if (jobId && spec.jobs.some(job => job.id === jobId)) {
        active = jobId;
        jobFilter.value = "";
        render();
        $("execution-job").querySelector("h3")?.focus();
      }
    }
    return {sync, reset, openForWork, preview, leavePreview: () => { clearPreview(); controls(); }, snapshot: () => ({jobs:spec?.jobs || [], active, loaded:Boolean(spec), dirty,
      revision, basedOn, preview:!$("execution-result").hidden, busy:Boolean(busy)}),
      isDirty: () => dirty, isBusy: () => Boolean(busy)};
  }

  return {bind, basicImport};
})();
