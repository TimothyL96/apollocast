"use strict";

(() => {
const $ = id => document.getElementById(id);
const planLink = new URLSearchParams(location.search);

const state = {
  runs: [], assignments: [], run: null, id: "", events: [], cursor: 0, selection: null,
  view: "room", deskOffset: null, roomGroup: "", replay: null, retryJobs: [], online: false, catchingUp: false, busy: false,
};
const desksPerView = 4;
const slotScopes = ["run", "project", "workspace"];
const planIndexes = new WeakMap();
const reviewStates = new Set(["completed", "satisfied", "failed", "blocked"]);
const retryStates = new Set(["failed", "blocked", "interrupted"]);
const runningStates = new Set(["running", "pausing", "cancelling"]);
const auditKinds = new Set(["review-verdict", "control-stale", "control-rejected", "control-unknown",
  "attempt-progress", "run-superseded"]);
const labels = {
  approved: "Approved", running: "Running", pausing: "Pausing", paused: "Paused", cancelling: "Cancelling",
  cancelled: "Cancelled", completed: "Completed", satisfied: "Criteria already met", failed: "Failed",
  passed: "Passed", blocked: "Blocked", interrupted: "Interrupted", skipped: "Skipped", pending: "Waiting",
  deferred: "Deferred before dispatch", "lease-unconfirmed": "Process exit unconfirmed",
  "not-assigned": "No assigned job", launch: "Waiting for admission",
};
const actions = {start: "Start", pause: "Pause", resume: "Resume", cancel: "Cancel run",
  retry: "Retry", recover: "Reconcile", withdraw: "Withdraw optional slot", "cancel-slot": "Cancel active optional slot"};
const localSeat = {id: "local-check", role: "local check", parent: null, name: "Local checks"};
const mobile = matchMedia("(max-width:680px)");
const emptyRoom = OfficeRoom.create($("empty-floor"), document.createElement("div"), () => {});
const room = OfficeRoom.create($("floor"), $("markers"), selectSeat);
emptyRoom?.show([], null, new Map());
if (!emptyRoom) {
  $("empty-floor").parentElement.hidden = true;
  $("empty").classList.add("without-studio");
}
if (!room) $("view-room").disabled = true;
const savedView = localStorage.getItem("office-view");
state.view = savedView === "dependencies" ? "dependencies" : !room || savedView === "team" ? "team" : "room";
let pollTimer, playTimer, selectTrigger, planInput, planOperation, linkedDraftRevision, linkedChat;
let dialogTicket = 0, planTicket = 0, runSelection = 0;
const dialogTrail = [];
let rosterSearch, hierarchyView;

function element(tag, text, className) {
  const item = document.createElement(tag);
  if (text !== undefined && text !== null) item.textContent = text;
  if (className) item.className = className;
  return item;
}

function button(text, fn, key, className) {
  const item = element("button", text, className);
  item.type = "button";
  if (key) item.dataset.focusKey = key;
  item.addEventListener("click", () => {
    if (item.getAttribute("aria-disabled") !== "true") fn(item);
  });
  return item;
}

function setText(item, value) {
  if (item.textContent !== value) item.textContent = value;
}

function notice(text = "") {
  setText($("notice"), text);
}

function describe(item) {
  return labels[item] || item;
}

function portrait(seat, useArtwork = true) {
  const mark = useArtwork ? ApolloCast.portrait(seat) : element("span", null, "identity");
  if (!mark.childElementCount) {
    mark.classList.add("identity-initial");
    mark.setAttribute("aria-hidden", "true");
    mark.textContent = seat.name.trim().split(/\s+/u).slice(0, 2).map(word => Array.from(word)[0]).join("").toUpperCase();
  }
  return mark;
}

function elapsedText(milliseconds) {
  if (milliseconds === null || milliseconds === undefined) return "";
  if (milliseconds === 0) return "0s";
  if (milliseconds < 1000) return "<1s";
  const seconds = Math.floor(milliseconds / 1000);
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor(seconds / 60) % 60;
  return [hours && hours + "h", (hours || minutes) && minutes + "m", seconds % 60 + "s"].filter(Boolean).join(" ");
}

function clock(iso, hoursOnly = true) {
  if (!iso) return "";
  const time = new Date(iso);
  return hoursOnly ? time.toLocaleTimeString() : time.toLocaleString();
}

function timeAt(iso) {
  const time = element("time", clock(iso));
  if (iso) {
    time.dateTime = iso;
    time.title = clock(iso, false);
  }
  return time;
}

function badge(value) {
  const item = element("span", describe(value), "state-badge");
  item.dataset.state = value;
  return item;
}

function facts(fields) {
  const list = element("dl", null, "facts");
  for (const [name, value] of fields) {
    if (value === null || value === undefined || value === "") continue;
    list.append(element("dt", name), element("dd", String(value), name === "Digest" ? "hash" : ""));
  }
  return list;
}

async function api(action, values = {}, signal) {
  const timeout = AbortSignal.timeout(["plan", "approve", "action-proposal", "prepare-job", "candidate-compare", "candidate-ballot-input", "managed-inbox", "managed-collect", "managed-child", "managed-cancel", "delegation-queue", "delegation-proposal", "delegation-evidence-list", "delegation-evidence-release", "fresh-action", "candidate-decision", "candidate-decision-load", "candidate-history", "candidate-checkpoint", "candidate-fork-preview", "candidate-merge", "policy-preview", "policy-apply", "observer-retry"].includes(action) ? 120000 : 12000);
  const {ok, data} = await ApolloProjects.request("runs-" + action, values, {
    signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
    background: action === "status" || action === "trace",
  });
  if (!ok) throw Error(data.error || "The local server could not complete this request.");
  return data;
}

function planIndex(plan) {
  if (!planIndexes.has(plan)) {
    const jobs = new Map(plan.jobs.map(job => [job.id, job]));
    const bySeat = new Map();
    for (const job of plan.jobs) {
      if (!bySeat.has(job.seat)) bySeat.set(job.seat, []);
      bySeat.get(job.seat).push(job);
    }
    const seats = plan.assignment.seats.length ? plan.assignment.seats : bySeat.has(localSeat.id) ? [localSeat] : [];
    planIndexes.set(plan, {seats, jobs, bySeat, people: new Map(seats.map(seat => [seat.id, seat]))});
  }
  return planIndexes.get(plan);
}

function seats(run = state.run) {
  return planIndex(run.plan).seats;
}

function seatById(id, run = state.run) {
  return run && planIndex(run.plan).people.get(id);
}

function specById(id, run = state.run) {
  return planIndex(run.plan).jobs.get(id);
}

function seatRole(seat) {
  if (seat === localSeat) return "Deterministic tools";
  return (seat.custom_role?.label || seat.role[0].toUpperCase() + seat.role.slice(1)) + " · " + seat.id;
}

function queueText(job, run) {
  if (job.queue === null || !job.queue) return "";
  const {reason, waiting_for: dependencies} = job.queue;
  const refs = dependencies.map(id => {
    const spec = specById(id, run);
    const seat = spec && seatById(spec.seat, run);
    return seat ? seat.name + " (" + id + ")" : id;
  }).join(", ");
  return {
    dependencies: "Waiting for " + refs,
    satisfaction: "Waiting for the prior satisfaction check from " + refs,
    seat: "This seat is occupied by " + dependencies.join(", "),
    capacity: "Waiting for a free slot in " + dependencies.join(", "),
    "quorum-capacity": "Optional group capacity occupied by " + refs,
    "subtree-capacity": "Waiting for subtree capacity in " + dependencies.join(", "),
    dispatch: "Ready for the scheduler to dispatch",
    launch: "Waiting for scheduler admission",
    "approval-to-start": "Waiting for the operator to start the approved run",
    paused: "Waiting for the operator to resume",
    pausing: "Dispatch paused while active attempts settle",
    cancelling: "Cancellation is settling",
    interrupted: "Waiting for scheduler reconciliation",
    recovery: "Waiting for process exit to be verified for " + refs,
    recorded: "Pending at this point in the journal",
  }[reason] || "Run " + describe(reason).toLowerCase();
}

function seatsJobs(seat, run) {
  return (planIndex(run.plan).bySeat.get(seat.id) || []).map(spec => ({...run.jobs[spec.id], spec}));
}

function mainState(jobs) {
  return ["running", "lease-unconfirmed", "interrupted", "failed", "blocked", "pending", "passed",
    "skipped", "cancelled"].find(key => jobs.some(job => job.state === key)) || "not-assigned";
}

function jobOwner(spec, run) {
  return spec && seatById(spec.seat, run);
}

function jobReason(job, run) {
  return queueText(job, run) || job.reason || job.attempts.at(-1)?.reason;
}

function maxConcurrent(plan) {
  return Math.min(...slotScopes.map(scope => plan.limits[scope]));
}

function formatLimits(plan) {
  return slotScopes.map(scope => scope + " " + plan.limits[scope]).join(" · ");
}

function controlsReady() {
  return state.online && !state.busy;
}

function replaceView(container, key, build, fallback) {
  if (container.renderedKey === key) return;
  const active = document.activeElement;
  const hadFocus = container.contains(active);
  const focusKey = hadFocus && active.dataset.focusKey;
  container.replaceChildren(build());
  container.renderedKey = key;
  if (!hadFocus) return;
  const target = Array.from(container.querySelectorAll("[data-focus-key]"))
    .find(item => item.dataset.focusKey === focusKey);
  (target || fallback?.())?.focus({preventScroll: true});
}

const harnessStages = {
  "session-opened": "Harness opened a session",
  "turn-started": "Model turn started",
  "response-received": "Model response received",
  "tool-observed": "Harness reported tool activity",
  "provider-warning": "Provider warning reported",
  "provider-failed": "Provider reported a failure",
  "turn-completed": "Model turn completed",
};
const attemptOutcomes = new Set(["blocked", "cancelled", "deferred", "failed", "interrupted", "lease-unconfirmed", "passed"]);

function eventMessage(event) {
  const info = event.details;
  const id = event.job;
  if (event.kind === "attempt-progress") {
    return [id + " · " + (harnessStages[info.stage] || "Harness progress") + (info.provisional ? " (provisional)" : "") + ".", info.advice].filter(Boolean).join(" ");
  }
  if (event.kind === "native-child-observed" && info.coverage === "reported-only") {
    return id + " · Native child " + info.child_ref.slice(0, 8) + " reported " + info.status.replaceAll("_", " ") + ".";
  }
  const fixed = {
    "plan-approved": "Approved the frozen plan.",
    "run-started": "Scheduler admitted the run.",
    "run-launch-failed": "Scheduler launch failed.",
    "run-cancel-requested": "Cancellation requested.",
    "run-satisfied": "Satisfaction checks passed. Remaining work was skipped.",
    "attempt-started": "Started " + id + ".",
    "attempt-passed": "Finished " + id + ".",
    "attempt-failed": "Failed " + id + ".",
    "amendment-approved": "Approved a successor plan for selective rework.",
    "run-superseded": "Approved successor " + (info.successor || "").slice(0, 12) + ".",
    "job-carried": "Carried original evidence for " + id + ".",
    "dependency-handoff": "Prepared inputs for " + id + " from " + (info.inputs || []).map(input => input.job).join(", ") + ".",
    "attempt-dispatched": "Dispatched " + id + ".",
    "review-verdict": (info.by || "Reviewer") + " recorded " +
      (info.verdict === "approved" ? "acceptance." : "changes requested."),
  };
  let message = fixed[event.kind];
  if (!message && event.kind.startsWith("control-")) {
    const outcome = event.kind.slice(8);
    message = (actions[info.action] || info.action || "Control") + " · " +
      (outcome === "stale" ? "stale revision" : outcome) + ".";
  }
  if (!message && event.kind.startsWith("run-")) message = "Run " + describe(event.kind.slice(4)).toLowerCase() + ".";
  if (!message && event.kind.startsWith("job-")) message = id + " · " + describe(event.kind.slice(4)) + ".";
  if (!message && event.kind.startsWith("attempt-")) message = id + " · " + describe(event.kind.slice(8)) + ".";
  return [message || event.kind, info.reason, event.kind === "review-verdict" && info.note].filter(Boolean).join(" ");
}

function ownEvidence(event) {
  return event.attempt ? ["receipt", "candidate", "patch"].flatMap(kind => event.details[kind] ?
    [{attempt: event.attempt, kind, sha256: event.details[kind], job: event.job}] : []) : [];
}

function dependencyEvidence(inputs) {
  return (inputs || []).flatMap(input => ["receipt", "candidate", "patch"].flatMap(kind => input[kind] ?
    [{attempt: input.attempt, kind, sha256: input[kind], job: input.job}] : []));
}

const evidenceNames = {receipt: "receipt", candidate: "candidate report", patch: "source patch"};

function evidenceButton(run, reference, key, label) {
  const text = label || "Open " + evidenceNames[reference.kind];
  return button(text + " ↗", item => openEvidence(run.id, reference, item), key, "text-button");
}

function activityRows(events, run) {
  const group = element("div");
  if (!events.length) group.append(element("p", "No matching events at this point in the run."));
  for (const event of events) {
    const owner = specById(event.job, run);
    const person = owner && seatById(owner.seat, run);
    const operator = event.kind.startsWith("control-") || event.kind === "plan-approved";
    const prepared = event.kind === "dependency-handoff" || event.kind === "attempt-started";
    const actor = operator || prepared ? null : person;
    const row = element("div", null, "activity-row");
    if (actor) row.append(portrait(actor));
    else {
      const icon = element("span", "◒", "system-icon");
      icon.setAttribute("aria-hidden", "true");
      row.append(icon);
    }
    const contents = element("div");
    const originLabel = actor ? actor.name : event.kind === "review-verdict" ? "Human review" :
      operator ? "Run operator" : "Scheduler";
    const source = (operator || prepared) && person ? originLabel + " → " + person.name : originLabel;
    contents.append(element("strong", source), element("p", eventMessage(event)));
    const origin = event.details.origin;
    const carried = origin ? dependencyEvidence([{job: event.job, attempt: origin.attempt, ...origin.evidence}]) : [];
    for (const ref of [...ownEvidence(event), ...dependencyEvidence(event.details.inputs), ...carried]) {
      const label = event.kind === "dependency-handoff" ?
        ({receipt: "Receipt", candidate: "Report", patch: "Patch"}[ref.kind]) + " from " + ref.job : undefined;
      contents.append(evidenceButton(run, ref, event.id + ref.kind + ref.attempt, label));
    }
    row.append(contents, timeAt(event.at));
    group.append(row);
  }
  return group;
}

function selectSeat(id, trigger) {
  selectTrigger = trigger;
  state.selection = id;
  if (!roomRoster(state.run).some(seat => seat.id === id)) state.roomGroup = "";
  const index = roomRoster(state.run).findIndex(seat => seat.id === id);
  if (index >= 0) state.deskOffset = Math.floor(index / desksPerView) * desksPerView;
  render();
  $("inspector").querySelector("h2").focus({preventScroll: !mobile.matches});
}

function wholeOffice() {
  const old = state.selection;
  state.selection = null;
  render();
  const marker = [...$("markers").children].find(item => item.dataset.seat === old);
  const tree = hierarchyView?.rows.get(old)?.select;
  const target = selectTrigger?.isConnected && selectTrigger.getClientRects().length ?
    selectTrigger : state.view === "room" ? marker : tree;
  const visible = target?.getClientRects().length;
  (visible ? target : $(state.view === "room" ? "view-room" : state.view === "dependencies" ? "view-dependencies" : "view-team")).focus({preventScroll: !mobile.matches});
}

function recordedVerdict(events) {
  const verdict = events.findLast(event => event.kind === "review-verdict")?.details;
  const evidence = events.findLast(event => !auditKinds.has(event.kind) && event.kind !== "run-launch-failed" &&
    !(event.kind === "control-accepted" && event.details.pending_admission));
  return verdict && verdict.evidence_revision === evidence?.id ? verdict : null;
}

function runSummary(run, verdict) {
  const jobs = run.plan.jobs.map(spec => ({...run.jobs[spec.id], spec}));
  const pending = jobs.find(job => job.queue?.reason === "dependencies") || jobs.find(job => job.state === "pending");
  const active = jobs.find(job => job.state === "running");
  const problem = jobs.find(job => ["failed", "interrupted", "lease-unconfirmed"].includes(job.state)) ||
    jobs.find(job => job.state === "blocked");
  const reviewer = seatById(run.plan.reviewer, run);
  const states = {
    approved: run.reason ? "The run is still approved." : "Ready to start.",
    running: "Waiting for dispatch.",
    pausing: "Active attempts are settling.",
    paused: "Dispatch is paused.",
    cancelling: "Cancellation is settling.",
    cancelled: "The run was cancelled.",
    completed: "Planned work is complete.",
    satisfied: "The acceptance check was already met.",
    failed: "The run stopped with a failure.",
    blocked: "The run is blocked.",
    interrupted: "The scheduler needs reconciliation.",
  };
  const notes = {
    approved: "Start dispatches the jobs from the approved plan.",
    running: "Jobs move through the run as their recorded prerequisites clear.",
    pausing: "New jobs wait while in-flight attempts settle.",
    paused: "Resume continues the same approved plan.",
    cancelling: "The scheduler is stopping active processes and cancelling pending work.",
    cancelled: "Earlier recorded evidence remains available.",
    completed: "Open a seat or activity entry to inspect the recorded results.",
    satisfied: "Verified checks let the scheduler skip the remaining jobs.",
    interrupted: "Reconciliation checks the last recorded admission before any replacement work can start.",
  };
  if (run.superseded_by) return {title: "A successor run was approved.",
    detail: state.replay ? "The journal recorded a successor for selective rework." :
      "Continue selective rework in the successor. This run holds the original evidence.", successor: run.superseded_by,
    review: run.plan.review ? "View original review handoff" : null};
  if (run.launch_pending) return {title: "Waiting for scheduler admission.",
    detail: "The dispatch request was recorded. The local scheduler has yet to admit the run.",
    review: run.plan.review && reviewStates.has(run.state) ? "View recorded handoff" : null};
  if (run.state === "approved" && (run.task_blocker || run.recovery_blocker))
    return {title:"Plan on hold", detail:run.task_blocker || run.recovery_blocker};
  if (verdict?.verdict === "changes-requested") {
    const returned = jobs.filter(job => verdict.jobs.includes(job.spec.id));
    const owners = [...new Set(returned.map(job => jobOwner(job.spec, run)?.name).filter(Boolean))];
    return {title: "Changes requested.", detail: verdict.by + " · " + verdict.note,
      work: returned.length ? "Returned to " + owners.join(", ") + " · " + returned.map(job => job.spec.id).join(", ") : "",
      guidance: state.replay ? "" : returned.length && run.controls.includes("retry") ?
        "Retry with the approved inputs, or open the handoff to amend the plan." :
        "Open the handoff to inspect the decision and amend the plan.",
      retry: returned.find(eligibleRetry)?.spec, retryLabel: "Retry returned jobs", review: "Open review and amendment"};
  }
  if (verdict?.verdict === "approved") return {title: "Acceptance recorded.", detail: verdict.by + " · " + verdict.note,
    guidance: state.replay ? "" : "Open the handoff to verify current evidence and see available downloads.",
    review: "Review decision and exports"};
  if (run.state === "running" && pending?.queue?.reason === "dependencies") {
    const receiver = jobOwner(pending.spec, run);
    const from = pending.queue.waiting_for[0];
    const upstream = specById(from, run);
    const sender = jobOwner(upstream, run);
    return {title: receiver.name + " is waiting.", work: pending.spec.id, person: receiver,
      detail: queueText(pending, run), focus: sender || receiver, focusLabel: "Follow " + (sender || receiver).name};
  }
  if (run.state === "running" && active) {
    const owner = jobOwner(active.spec, run);
    return {title: owner.name + " is running a job.", work: active.spec.id, person: owner,
      detail: active.spec.instruction, focus: owner, focusLabel: "Follow " + owner.name};
  }
  if (run.state === "running" && pending) {
    const owner = jobOwner(pending.spec, run);
    return {title: owner.name + " is waiting.", work: pending.spec.id, person: owner,
      detail: jobReason(pending, run), focus: owner};
  }
  if (["failed", "blocked"].includes(run.state) && problem) {
    const owner = jobOwner(problem.spec, run);
    const blocked = jobs.filter(job => job.state === "blocked" && job.spec.needs.includes(problem.spec.id));
    const attempt = problem.attempts.at(-1);
    const receipt = attempt?.evidence.find(item => item.kind === "receipt");
    return {title: problem.state === "failed" ? owner.name + "’s job failed." : states[run.state],
      work: problem.spec.id, person: owner, detail: jobReason(problem, run) || run.reason,
      guidance: blocked.length ? "Blocked downstream · " +
        blocked.map(job => jobOwner(job.spec, run).name + " (" + job.spec.id + ")").join(", ") : "",
      focus: owner, retry: eligibleRetry(problem) && problem.spec,
      receipt: receipt && {...receipt, job: problem.spec.id, attempt: attempt.id},
      review: run.plan.review ? "Open blocked review" : null};
  }
  if (run.plan.review && reviewStates.has(run.state)) {
    const ready = ["completed", "satisfied"].includes(run.state);
    return {title: ready ? "Ready for review." : states[run.state],
      person: reviewer, work: reviewer && "Review evidence seat",
      detail: ready ? (state.replay ? "The handoff was awaiting an independent human decision." :
        "An independent human reviewer can inspect the handoff and record a decision.") : run.reason,
      review: ready ? "Open review handoff" : "Open blocked review"};
  }
  return {title: states[run.state] || "Run activity", detail: run.recovery_blocker || run.reason || notes[run.state],
    focus: problem && jobOwner(problem.spec, run)};
}

function renderOverview(run, summary, toolsOpen) {
  const section = element("div", null, "overview");
  const heading = element("h2", summary.title);
  heading.tabIndex = -1;
  section.append(heading);
  if (summary.person) {
    const subject = element("div", null, "overview-person");
    subject.append(portrait(summary.person), element("span", summary.person.name), element("span", summary.work));
    section.append(subject);
  } else if (summary.work) section.append(element("p", summary.work, "overview-work"));
  if (summary.detail) section.append(element("p", summary.detail));
  if (summary.guidance) section.append(element("p", summary.guidance));
  const controls = element("div", null, "job-actions");
  const secondary = element("div", null, "job-actions");
  if (summary.receipt) controls.append(evidenceButton(run, summary.receipt, "failure-receipt", "Open failed receipt"));
  if (summary.focus) controls.append(button((summary.focusLabel || "Inspect " + summary.focus.name) + " →",
    item => selectSeat(summary.focus.id, item), "follow", "text-button"));
  if (state.replay === null) {
    if (summary.successor) controls.append(button("Open successor run", () => openRelatedRun(summary.successor),
      "successor", "primary"));
    if (summary.retry && !run.launch_pending) controls.append(retryButton(summary.retry, summary.retryLabel));
    if (summary.review) controls.append(button(summary.review + " ↗", item => openReview(run.id, item, run.launch_pending),
      "review", summary.retry || summary.successor || run.launch_pending ? "text-button" : "primary"));
    if (run.plan.collective && run.plan.jobs.some(job=>job.kind==="harness")) controls.append(button("Managed request inbox",trigger=>openManagedInbox(run.id,trigger),"managed-inbox"));
    if (run.plan.collective && reviewStates.has(run.state) && run.plan.jobs.some(job=>job.kind==="harness")) secondary.append(button("Prepare fresh action",trigger=>openFreshAction(run,trigger),"fresh-action"));
    if (run.plan.retry_policy) secondary.append(button("Inspect bounded retry policy", trigger=>openRetryPolicy(run.id, trigger), "retry-policy"));
    if (!run.plan.collective && run.plan.jobs.some(job => job.kind === "harness")) {
      secondary.append(button("Inspect task inputs", trigger => openExecutionGraph(run.id, trigger), "execution-graph"));
    }
    if (run.plan.work_contract) secondary.append(button("Inspect attempts and usage", trigger=>openResourceEnvelope(run.id, trigger), "resource-envelope"));
    if (run.plan.review && run.plan.jobs.some(job=>job.candidate && job.kind==="tool")) {
      secondary.append(button("Compare reviewed candidates", trigger=>openCandidateComparison(run.id,trigger),"compare-candidate"));
      secondary.append(button("Candidate checkpoints", trigger=>openCandidateLifecycle(run.id,trigger),"candidate-checkpoints"));
    }
  }
  if (controls.childElementCount) section.append(controls);
  if (run.plan.collective) {
    const topology = element("details");
    topology.id = "run-topology";
    topology.append(element("summary","Planned collective architecture"));
    const channels = element("ul");
    for (const edge of run.plan.collective.channels) channels.append(element("li",edge.source+" → "+edge.target+" · "+edge.kind+" · "+edge.pass_on));
    topology.append(element("p","Configured routes only. Actual prepared and dispatched exchanges appear in Trace."),channels);
    if(state.replay===null)topology.append(button("Inspect job and evidence graph",trigger=>openExecutionGraph(run.id,trigger),"execution-graph"));
    if (!run.plan.collective.channels.length) topology.append(element("p","No configured communication channels."));
    for (const observer of run.plan.collective.observers) {
      if (state.replay === null) topology.append(button("Inspect observer "+observer.seat, trigger=>openObserver(run.id,observer.seat,trigger), "observer-"+observer.seat));
      else topology.append(element("p",observer.seat+" · "+observer.mode+" · "+observer.cadence+" (live inspection not available in replay)"));
    }
    secondary.append(topology);
  }
  if (secondary.childElementCount) {
    const tools = element("details",null,"office-disclosure");
    tools.id = "run-tools";
    tools.open = toolsOpen;
    tools.append(element("summary","Run tools and evidence"),secondary);
    section.append(tools);
  }
  return section;
}

function eligibleRetry(job) {
  return state.run?.controls.includes("retry") &&
    (retryStates.has(job.state) || (job.state === "passed" && state.retryJobs.includes(job.spec.id)));
}

function retryButton(spec, label) {
  const retry = button(label || "Retry " + spec.id, item => confirmControl("retry", spec.id, item), "retry-" + spec.id);
  retry.dataset.mutation = "";
  return retry;
}

function jobRow(job, run) {
  const {spec} = job;
  const row = element("div", null, "job-item");
  const heading = element("h4", spec.id);
  heading.append(badge(job.state));
  row.append(heading, element("p", spec.instruction));
  const blocker = jobReason(job, run);
  if (blocker) row.append(element("p", blocker));
  const links = element("div", null, "job-actions");
  if (job.origin) {
    const {attempt, evidence} = job.origin;
    for (const ref of dependencyEvidence([{job: spec.id, attempt, ...evidence}])) {
      links.append(evidenceButton(run, ref, null, "Original " + evidenceNames[ref.kind]));
    }
  }
  const owners = new Map();
  for (const prerequisite of spec.needs) {
    const source = specById(prerequisite, run);
    const owner = source && seatById(source.seat, run);
    if (!owner || owner.id === spec.seat) continue;
    if (!owners.has(owner.id)) owners.set(owner.id, {owner, jobs: []});
    owners.get(owner.id).jobs.push(prerequisite);
  }
  for (const {owner, jobs} of owners.values()) {
    const dependencies = jobs.map(id => id + " (" + describe(run.jobs[id].state).toLowerCase() + ")").join(", ");
    const action = button(owner.name + " · " + dependencies + " →",
      trigger => selectSeat(owner.id, trigger), "dependency-" + spec.id + "-" + owner.id, "text-button");
    links.append(action);
  }
  if (job.attempts.length) {
    const elapsed = element("span", elapsedText(job.attempts.at(-1).elapsed_ms), "elapsed");
    elapsed.dataset.jobElapsed = spec.id;
    links.append(elapsed, button("Inspect attempts ↗", item => openAttempts(run, spec.id, item), "attempts-" + spec.id, "text-button"));
  }
  if (!state.replay && eligibleRetry(job)) links.append(retryButton(spec));
  if (!state.replay && job.withdrawable) {
    const withdraw = button("Withdraw optional slot", item => confirmControl("withdraw", spec.id, item), "withdraw-" + spec.id);
    withdraw.dataset.mutation = "";
    links.append(withdraw);
  }
  if (!state.replay && job.cancellable_slot) {
    const cancel = button("Cancel active optional slot", item => confirmControl("cancel-slot", spec.id, item), "cancel-slot-" + spec.id);
    cancel.dataset.mutation = "";
    links.append(cancel);
  }
  if (job.cancellation_pending) links.append(element("span", "Cancellation requested; awaiting verified exit", "hint"));
  row.append(links);
  return row;
}

function renderSeat(seat, run) {
  const group = element("div");
  const jobs = seatsJobs(seat, run);
  const top = element("div", null, "focus-header");
  top.append(button("← Whole office", wholeOffice, "whole-office", "text-button"), badge(mainState(jobs)));
  const item = element("div", null, "focus-person");
  const title = element("div");
  const name = element("h2", seat.name, "work-heading");
  name.tabIndex = -1;
  title.append(name, element("small", seatRole(seat)));
  item.append(portrait(seat), title);
  group.append(top, item);
  const manager = seatById(seat.parent, run);
  if (manager) group.append(button("Reports to " + manager.name + " →",
    trigger => selectSeat(manager.id, trigger), "parent-" + manager.id, "text-button"));
  if (seat.scope) group.append(element("p", seat.scope));
  if (jobs.length) group.append(element("h3", "Assigned work"), ...jobs.map(job => jobRow(job, run)));
  else group.append(element("p", "No job was assigned to this seat in the approved plan."));
  return group;
}

function meaningful(event) {
  return !["attempt-dispatched", "control-stale", "control-rejected", "direct-stream"].includes(event.kind) &&
    event.details.stage !== "tool-observations";
}

function buildInspector(run, events, verdict) {
  const seat = seatById(state.selection, run);
  const thread = events.filter(event => meaningful(event) && (!seat ||
    specById(event.job, run)?.seat === seat.id ||
    event.details.inputs?.some(input => specById(input.job, run)?.seat === seat.id)));
  const visible = thread.slice(-5).reverse();
  const summary = !seat && runSummary(run, verdict);
  const jobKey = JSON.stringify(seat ? seatsJobs(seat, run).map(job =>
    [job.spec.id, job.state, job.reason, job.queue, job.withdrawable, job.cancellable_slot, job.cancellation_pending, job.attempts.map(attempt => [attempt.id, attempt.state])]) :
    summary);
  const catchingUp = state.replay === null && state.catchingUp;
  const key = JSON.stringify([run.id, state.replay !== null, run.state, seat?.id, jobKey,
    catchingUp, visible.map(event => event.id), events.length, state.retryJobs]);
  const inspector = $("inspector");
  const same = inspector.dataset.run === run.id;
  const toolsOpen = same && inspector.querySelector("#run-tools")?.open;
  const topologyOpen = same && inspector.querySelector("#run-topology")?.open;
  const activityOpen = same && inspector.querySelector("#recent-activity")?.open;
  inspector.dataset.run = run.id;
  replaceView(inspector, key, () => {
    const section = seat ? renderSeat(seat, run) : renderOverview(run, summary, toolsOpen);
    const topology = section.querySelector("#run-topology");
    if (topology) topology.open = topologyOpen;
    if (catchingUp) return section;
    const provisional = events.filter(event => event.kind === "direct-stream" && event.details.stage === "text" &&
      (!seat || specById(event.job, run)?.seat === seat.id) &&
      run.jobs[event.job]?.attempts.some(attempt => attempt.id === event.attempt && attempt.state === "running"));
    const current = provisional.at(-1);
    if (current) {
      const source = provisional.filter(event => event.details.call === current.details.call);
      const streaming = element("section", null, "activity");
      streaming.append(element("h3", "Provisional response"),
        element("p", source.map(event => event.details.text || "").join("").slice(-2048)));
      section.append(streaming);
    }
    const activity = element("details", null, "activity office-disclosure");
    activity.id = "recent-activity";
    activity.open = activityOpen;
    activity.append(element("summary", seat ? "Work and handoffs" : "Recent activity"), activityRows(visible, run));
    if (thread.length > visible.length || events.some(event => !visible.includes(event))) {
      activity.append(button("Open event history ↗", trigger => openHistory(run, thread, events, trigger),
        "event-history", "text-button"));
    }
    section.append(activity);
    return section;
  }, () => $("inspector").querySelector("h2"));
  for (const item of $("inspector").querySelectorAll("[data-job-elapsed]")) {
    setText(item, elapsedText(run.jobs[item.dataset.jobElapsed].attempts.at(-1).elapsed_ms));
  }
}

function roomGroups(run) {
  return run.plan.collective?.groups || [];
}
function roomRoster(run) {
  const all = seats(run);
  const members = ApolloJourney.groupMembers(roomGroups(run), state.roomGroup, all);
  return all.filter(seat => members.has(seat.id));
}
function renderRoomGroups(run, tracing) {
  const groups = roomGroups(run), picker = $("room-group");
  if (state.roomGroup && !groups.some(g => g.id === state.roomGroup)) state.roomGroup = "";
  const key = JSON.stringify(groups);
  if (picker.renderedKey !== key) {
    picker.replaceChildren(new Option("All team members", ""), ...groups.map(g =>
      new Option(`${g.label} · ${ApolloJourney.groupMembers(groups,g.id,seats(run)).size} members (incl. nested) · ${g.id}`,g.id)));
    picker.renderedKey = key;
  }
  picker.value = state.roomGroup;
  $("room-group-field").hidden = tracing || !groups.length;
}
function searchRoster(run) {
  const query = $("seat-search").value.trim().toLowerCase();
  const group = state.roomGroup;
  if (rosterSearch?.plan === run.plan && rosterSearch.query === query && rosterSearch.group === group) return rosterSearch;
  const {people} = planIndex(run.plan);
  if (!query && !group) return rosterSearch = {plan: run.plan, query, group};
  const words = query.split(/\s+/u).filter(Boolean);
  const results = roomRoster(run).filter(seat => {
    const label = `${seat.name} ${seat.role} ${seat.id} ${seatRole(seat)}`.toLowerCase();
    return words.every(word => label.includes(word));
  });
  const matches = new Set(results.map(seat => seat.id));
  const branches = new Set(matches);
  for (const seat of results) {
    let parent = seat.parent;
    while (parent && !branches.has(parent)) {
      branches.add(parent);
      parent = people.get(parent)?.parent;
    }
  }
  const first = results.find(seat => seat.id.toLowerCase() === query || seat.name.toLowerCase() === query) || results[0];
  return rosterSearch = {plan: run.plan, query, group, matches, branches, first};
}

function buildHierarchy(run) {
  const all = seats(run);
  const members = new Map();
  for (const seat of all) {
    if (!members.has(seat.parent)) members.set(seat.parent, []);
    members.get(seat.parent).push(seat);
  }
  const rows = new Map();
  const dense = all.length > 30;
  function appendBranch(list, parent, depth) {
    for (const seat of members.get(parent) || []) {
      const row = element("li");
      const select = button(null, trigger => selectSeat(seat.id, trigger), seat.id);
      const who = element("span", null, "hierarchy-person");
      const role = element("small");
      const work = element("span", null, "hierarchy-job");
      const reason = element("small");
      const returned = element("small", null, "returned-jobs");
      const status = badge("not-assigned");
      who.append(element("strong", seat.name), role, work, reason, returned);
      select.append(portrait(seat, !dense), who, status);
      row.append(select);
      list.append(row);
      rows.set(seat.id, {row, select, role, work, reason, returned, status, depth});
      if (!members.has(seat.id)) continue;
      const nested = depth < 7 ? element("ul") : list;
      if (nested !== list) row.append(nested);
      appendBranch(nested, seat.id, Math.min(depth + 1, 7));
    }
  }
  const list = element("ul");
  appendBranch(list, null, 0);
  $("hierarchy").classList.toggle("dense", dense);
  $("hierarchy").replaceChildren(list);
  return {plan: run.plan, rows};
}

function hierarchy(run, returnedJobs, search) {
  if (hierarchyView?.plan !== run.plan) hierarchyView = buildHierarchy(run);
  const filtered = Boolean(search.matches);
  const changed = hierarchyView.search !== search;
  if (changed) $("hierarchy").classList.toggle("filtered", filtered);
  for (const seat of seats(run)) {
    const {row, select, role, work, reason, returned, status, depth} = hierarchyView.rows.get(seat.id);
    if (changed) {
      row.hidden = filtered && !search.branches.has(seat.id);
      select.hidden = filtered && !search.matches.has(seat.id);
      const manager = (filtered || depth === 7) && seatById(seat.parent, run);
      setText(role, seatRole(seat) + (manager ? " · reports to " + manager.name : ""));
    }
    if (select.hidden) continue;
    const pressed = String(seat.id === state.selection);
    if (select.getAttribute("aria-pressed") !== pressed) select.setAttribute("aria-pressed", pressed);
    const jobs = seatsJobs(seat, run);
    const value = mainState(jobs);
    const job = jobs.find(item => item.state === value);
    const returnedIds = jobs.filter(item => returnedJobs.has(item.spec.id)).map(item => item.spec.id);
    setText(work, job?.spec.id || "");
    setText(reason, (job && jobReason(job, run)) || "");
    setText(returned, returnedIds.length ? "Returned for changes · " + returnedIds.join(", ") : "");
    if (status.dataset.state !== value) status.dataset.state = value;
    setText(status, describe(value));
  }
  hierarchyView.search = search;
}

function renderCapacity(run) {
  const {plan, capacity} = run;
  const limit = maxConcurrent(plan);
  const roster = seats(run).length;
  const jobs = plan.jobs.length;
  setText($("capacity-effective"), capacity ? `${capacity.run.active} / ${limit} occupied` : `Up to ${limit} at once`);
  setText($("capacity-roster"), `${roster} ${roster === 1 ? "seat" : "seats"} · ${jobs} planned ${jobs === 1 ? "job" : "jobs"}`);
  for (const scope of slotScopes) {
    const slots = capacity?.[scope];
    setText($("capacity-" + scope), slots ? `${slots.active} / ${slots.limit} occupied` : `${plan.limits[scope]} max`);
  }
}

function runDetails(run) {
  const {plan} = run;
  const capacity = Object.entries(run.capacity || {}).map(([scope, slots]) =>
    scope + " " + slots.active + "/" + slots.limit).join(" · ");
  const details = facts([
    ["Assignment", plan.assignment.title + " · revision " + plan.assignment.revision],
    ["Criteria", plan.assignment.criteria], ["Commit", plan.commit], ["Digest", run.id],
    ["Recorded slots", capacity], ["Started", clock(run.started_at, false)],
    ["Ended", clock(run.ended_at, false)], ["Observed", clock(run.captured_at, false)],
    ["Run reason", run.reason],
    ["Delegation requester", plan.delegation?.requester], ["Delegation target", plan.delegation?.target],
    ["Result recipient", plan.delegation?.recipient], ["Request correlation", plan.delegation?.correlation],
    ["Delegation proposal", plan.delegation?.id], ["Managed question digest", plan.delegation?.question?.message_sha256],
    ["Managed question bytes", plan.delegation?.question?.message_bytes], ["Child template digest",plan.delegation?.fanout_template_sha256],
    ["Admission", run.recovery_blocker], ["Predecessor run", run.parent], ["Successor run", run.superseded_by],
  ]);
  replaceView($("run-facts"), details.textContent, () => details);
  replaceView($("run-lineage"), JSON.stringify([run.parent, run.superseded_by]), () => {
    const links = document.createDocumentFragment();
    if (run.parent) links.append(button("Open predecessor run", () => openRelatedRun(run.parent), "predecessor"));
    if (run.superseded_by) links.append(button("Open successor run", () => openRelatedRun(run.superseded_by), "successor"));
    return links;
  });
}

function officeJourney() {
  const planning = $("plan-dialog").open;
  $("office-steps").hidden = Boolean(state.run);
  const current = planning || state.run?.state === "approved" && !state.run.launch_pending ? 3 : state.run ? 4 : state.assignments.length ? 3 : 1;
  const assignment = (planning ? $("assignment-select").value : state.run?.plan.assignment.id) || planLink.get("assignment");
  const key = current + ":" + assignment;
  if ($("office-steps").renderedKey === key) return;
  $("office-steps").renderedKey = key;
  ApolloJourney.drawSteps($("office-steps"), current, () => {
    if (assignment) sessionStorage.setItem(ApolloProjects.key("builder-assignment"), assignment);
    location.assign(ApolloProjects.url("/"));
  }, [1,2]);
}
function renderOfficeCards() {
  const panel = $("office-switcher");
  panel.hidden = !state.runs.length;
  const entries = state.runs.map(entry => entry.id === state.run?.id ? {...entry, state:state.run.launch_pending ? "launch" : state.run.state, current:true} : entry);
  if (state.run && !entries.some(entry => entry.id === state.run.id)) entries.push({id:state.run.id,title:state.run.plan.assignment.title,state:state.run.state,current:true});
  const filter = $("office-filter").value;
  const shown = entries.filter(entry => ApolloJourney.sessionFilter(entry,filter));
  setText($("office-filter-summary"), `${shown.length} of ${entries.length} sessions · last listed states`);
  for (const entry of shown) {
    if (entry.current && state.run?.jobs) {
      entry.task_counts = {};
      for (const job of Object.values(state.run.jobs)) {
        entry.task_counts[job.state] = (entry.task_counts[job.state] || 0) + 1;
      }
    }
  }
  const key = JSON.stringify([state.id,filter,shown.map(entry => [entry.id,entry.title,entry.state,entry.review,entry.task_counts])]);
  replaceView($("office-cards"), key, () => {
    const group = document.createDocumentFragment();
    if (!shown.length) group.append(element("p", "No listed sessions match this filter."));
    for (const entry of shown) {
      const card = button(entry.title, () => { if (entry.id !== state.id) chooseSession(entry.id); }, "office-" + entry.id);
      card.dataset.run = entry.id;
      card.setAttribute("aria-pressed", String(entry.id === state.id));
      card.append(element("small", describe(entry.state) + (entry.review ? " · Review workflow" : "") + " · " + entry.id.slice(0,8)));
      const counts = entry.task_counts;
      if (counts) {
        const total = Object.values(counts).reduce((a,b) => a+b,0);
        const attention = ["failed","blocked","interrupted","lease-unconfirmed"].reduce((n,s) => n+(counts[s]||0),0);
        card.append(element("span", (counts.passed || 0) + " of " + total + " tasks passed · " +
          (counts.running || 0) + " running", "session-progress"));
        if (attention) card.append(element("strong",attention + (attention === 1 ? " task needs attention" : " tasks need attention"),"session-attention"));
      }
      group.append(card);
    }
    return group;
  }, () => $("office-switcher").querySelector("summary"));
}
function renderDependencies(run) {
  const panel = $("office-dependencies");
  const rows = ApolloJourney.dependencies(run.plan.jobs, seats(run), true);
  const key = JSON.stringify([run.id,state.selection,state.replay?.index, rows.map(({job}) => {
    const current = run.jobs[job.id];
    return [job.id,current.state,current.queue,current.reason,current.attempts.at(-1)?.id,current.attempts.at(-1)?.inputs];
  })]);
  replaceView(panel,key,() => {
    const group = document.createDocumentFragment();
    group.append(element("h3","Work dependencies"),element("p","Frozen prerequisites and recorded input evidence for this work session. Reporting relationships do not imply work or information sharing."));
    const list = element("div",null,"journey-dependencies");
    for (const row of rows) {
      const current = run.jobs[row.job.id];
      const item = element("article"); item.dataset.job = row.job.id;
      const heading = element("h4",row.job.id); heading.append(badge(current.state));
      item.append(heading, button(row.owner?.name || row.job.seat, trigger => selectSeat(row.job.seat,trigger),"work-owner-"+row.job.id,"text-button"),element("p",row.job.instruction));
      const reason = jobReason(current,run); if (reason) item.append(element("p",reason));
      const unresolved = row.job.unresolved_dependencies;
      if (unresolved?.seats?.length) item.append(element("p", "Missing tasks for prerequisite seats: " + unresolved.seats.join(", ")));
      const latest = current.attempts.at(-1);
      const needs = element("ul");
      for (const edge of row.edges) {
        const line = element("li",edge.id + " · " + (edge.owner?.name || edge.source?.seat || "Unresolved") + " → " + row.job.id + " · " + edge.content + " · " + describe(run.jobs[edge.id]?.state || "unknown"));
        const refs = dependencyEvidence(latest?.inputs?.filter(input => input.job === edge.id));
        if (refs.length) for (const ref of refs) line.append(evidenceButton(run,ref,"work-input-"+row.job.id+"-"+edge.id+"-"+ref.kind,"Recorded input: " + evidenceNames[ref.kind]));
        else line.append(element("small","No input artifact reference recorded for the latest attempt. Inspect trace for coverage."));
        needs.append(line);
      }
      if (needs.childElementCount) item.append(needs); else item.append(element("small","No prerequisites."));
      list.append(item);
    }
    if (!rows.length) list.append(element("p","No tasks in this plan."));
    group.append(list); return group;
  }, () => $("view-dependencies"));
}

function renderDecisions(run, online) {
  const panel = $("decision-panel"), rows = $("decision-items");
  const decisions = (run?.decisions || []).filter(item => ["task","inspect"].includes(item.action));
  panel.hidden = !decisions.length;
  rows.inert = !online;
  if (!decisions.length) {
    rows.replaceChildren();
    rows.renderedKey = null;
    panel.dataset.run = "";
    panel.open = false;
    return;
  }
  if (panel.dataset.run !== run.id) {
    panel.dataset.run = run.id;
    panel.open = true;
  }
  const labels = {task:"Review task hold",inspect:"Inspect blocker"};
  setText($("decision-heading"), (online ? "Needs you" : "Last known decisions") + " · " + decisions.length);
  replaceView(rows,JSON.stringify(decisions),() => {
    const content = document.createDocumentFragment();
    for (const item of decisions) {
      const row = element("div",null,"decision-row");
      const act = item.action;
      const open = button(labels[act] + (act === "inspect" ? " · " + item.target : ""),trigger => {
        if (!controlsReady() || state.catchingUp || state.replay || state.run?.id !== run.id ||
            !state.run.decisions?.some(d => d.id === item.id)) return;
        if (act === "inspect") {
          const seat = planIndex(run.plan).jobs.get(item.target)?.seat;
          if (seat && seatById(seat,run)) selectSeat(seat,trigger);
          else $("inspector").querySelector("h2").focus();
        } else if (!$("live-inbox").hidden) {
          $("live-inbox").open = true;
          $("inbox-heading").focus();
        } else {
          const setup = new URL(ApolloProjects.url("/"), location.origin);
          setup.searchParams.set("inspect_task", run.task.current.id);
          location.assign(setup);
        }
      },item.id);
      row.append(open);
      if (item.jobs.length) {
        const recipients = element("details");
        recipients.append(element("summary",item.jobs.length + (item.jobs.length === 1 ? " affected job" : " affected jobs")),
          element("p",item.jobs.join(", ")));
        row.append(recipients);
      }
      content.append(row);
    }
    return content;
  },() => $("decision-heading"));
}

function render() {
  if (!state.run) return;
  const isReplay = state.replay !== null;
  const {run, events} = isReplay ? replayProjection() : state;
  const verdict = isReplay || !state.catchingUp ? recordedVerdict(events) : null;
  const returnedJobs = new Set(!run.superseded_by && verdict?.verdict === "changes-requested" ? verdict.jobs : []);
  $("run").hidden = false;
  $("empty").hidden = true;
  const status = run.launch_pending ? "launch" : run.state;
  setText($("work-title"), run.plan.assignment.title);
  const interactive = state.online && !state.catchingUp && !state.busy;
  renderDecisions(isReplay ? null : run,interactive);
  const ownerSeat = seatById(run.task?.current.agent, run);
  ApolloInbox.render(isReplay ? null : run,interactive,verdict,
    {api,openReview,recipient:ownerSeat?.display_name || ownerSeat?.name});
  if (typeof TaskContinuity !== "undefined") TaskContinuity.render(isReplay ? null : run,interactive);
  const review = $("run-decision");
  const decision = run.superseded_by ? null : verdict?.verdict;
  review.hidden = !["approved", "changes-requested"].includes(decision);
  review.dataset.review = decision || "";
  setText(review, review.hidden ? "" : decision === "approved" ? "Candidate accepted" :
    "Changes requested" + (returnedJobs.size ? " · " + returnedJobs.size + (returnedJobs.size === 1 ? " job returned" : " jobs returned") : ""));
  $("run-state").dataset.state = status;
  setText($("run-state"), describe(status));
  const runOption = [...$("run-select").options].find(item => item.value === run.id);
  const currentStatus = state.run.launch_pending ? "launch" : state.run.state;
  if (runOption) setText(runOption, runOptionText(run.plan.assignment.title, run.id, currentStatus));
  setText($("run-elapsed"), elapsedText(run.elapsed_ms));
  const live = !isReplay && state.online && !state.catchingUp && runningStates.has(run.state);
  $("stage-mode").classList.toggle("is-live", live);
  setText($("stage-mode"), isReplay ? "Recorded replay" : !state.online ? "Last observed state" : live ?
    "Live journal" : "");
  $("stage-mode").hidden = !$("stage-mode").textContent;
  setText($("connection"), isReplay ? "" : !state.online ? "Connection lost. Refresh runs to reconnect." :
    state.catchingUp ? "Reading recorded history…" : "");
  setText($("control-hold"), isReplay ? "" : state.busy ? "Waiting for the current action…" :
    run.recovery_blocker || run.task_blocker || "");
  const asOf = isReplay ? events.at(-1)?.at : run.captured_at;
  $("stage-time").dateTime = asOf || "";
  $("stage-time").title = clock(asOf, false);
  setText($("stage-time"), asOf ? "As of " + clock(asOf) : "");
  renderCapacity(run);
  const controls = (state.replay === null ? state.run.controls : []).filter(action => action !== "retry" &&
    !(run.launch_pending && ["start", "resume"].includes(action)));
  if (state.replay === null && run.launch_pending) {
    const intent = state.events.findLast(event => event.id === run.revision);
    if (intent?.details.expected) controls.unshift("launch");
  }
  replaceView($("run-controls"), controls.join(","), () => {
    const group = document.createDocumentFragment();
    for (const action of controls) {
      const item = button(action === "launch" ? "Retry launch" : actions[action],
        trigger => confirmControl(action, null, trigger), action,
        ["start", "resume"].includes(action) ? "primary" : undefined);
      item.dataset.control = action;
      item.dataset.mutation = "";
      group.append(item);
    }
    return group;
  }, () => $("work-title"));
  for (const item of $("run-controls").querySelectorAll("[data-mutation]")) {
    const disabled = !controlsReady() || (state.catchingUp && item.dataset.control === "launch");
    const reason = disabled && (!state.online || state.catchingUp) ? "connection" : "control-hold";
    item.setAttribute("aria-disabled", String(disabled));
    if ($(reason).textContent) item.setAttribute("aria-describedby", reason);
    else item.removeAttribute("aria-describedby");
  }
  $("notice").hidden = isReplay;
  $("plan-open").setAttribute("aria-disabled", isReplay);
  $("replay").hidden = !isReplay;
  $("replay-toggle").setAttribute("aria-pressed", isReplay);
  $("replay-toggle").setAttribute("aria-disabled", String(!isReplay && (state.catchingUp || !events.length)));
  setText($("replay-toggle"), isReplay ? "Return to current run" : "Replay run");
  $("room-surface").hidden = state.view !== "room";
  $("hierarchy").hidden = state.view !== "team";
  $("office-dependencies").hidden = state.view !== "dependencies";
  const tracing = state.view === "trace";
  $("run-trace").hidden = !tracing;
  $("office-details").hidden = tracing;
  $("inspector").hidden = tracing;
  $("run-trace").closest(".office").classList.toggle("trace-active", tracing);
  $("view-room").setAttribute("aria-pressed", state.view === "room");
  $("view-team").setAttribute("aria-pressed", state.view === "team");
  $("view-dependencies").setAttribute("aria-pressed", state.view === "dependencies");
  $("view-trace").setAttribute("aria-pressed", tracing);
  const all = seats(run);
  renderRoomGroups(run, tracing || state.view === "dependencies");
  const search = searchRoster(run);
  $("roster-filters").hidden = tracing || state.view === "dependencies" || !all.length;
  setText($("seat-matches"), search.matches ? `${search.matches.size} of ${all.length} team members match` : "");
  if (state.view === "team") hierarchy(run, returnedJobs, search);
  if (state.view === "dependencies") renderDependencies(run);
  renderOfficeCards();
  officeJourney();
  if (state.view === "room") renderStudio(run, events, returnedJobs);
  else setText($("room-hint"), !room && !tracing ? "Studio graphics are unavailable. Use Hierarchy to select a seat." : "");
  $("room-pages").hidden = !room || state.view !== "room" || roomRoster(run).length <= desksPerView;
  if (isReplay) renderReplay(events);
  if (tracing) {
    const frame = isReplay ? events.at(-1) : null;
    trace.show(run.id, frame?.cursor, frame?.at);
    return;
  }
  runDetails(run);
  buildInspector(run, events, verdict);
  for (const item of $("inspector").querySelectorAll("[data-mutation]")) {
    item.setAttribute("aria-disabled", String(!controlsReady() || state.catchingUp || state.run.launch_pending));
  }
}

function renderStudio(run, events, returnedJobs) {
  const {jobs, people} = planIndex(run.plan);
  const all = roomRoster(run), allowed = new Set(all.map(seat => seat.id));
  const offset = state.deskOffset;
  const automatic = offset === null && all.length > desksPerView;
  let displayed = all.slice(offset || 0, (offset || 0) + desksPerView);
  if (automatic) {
    const ordered = new Set();
    for (const spec of run.plan.jobs) if (allowed.has(spec.seat) && run.jobs[spec.id]?.state === "running") ordered.add(spec.seat);
    for (let index = events.length - 1; index >= 0 && ordered.size < desksPerView; index--) {
      const event = events[index];
      if (jobs.has(event.job) && allowed.has(jobs.get(event.job).seat)) ordered.add(jobs.get(event.job).seat);
      if (event.kind === "dependency-handoff") {
        for (const input of event.details.inputs || []) {
          if (jobs.has(input.job) && allowed.has(jobs.get(input.job).seat)) ordered.add(jobs.get(input.job).seat);
        }
      }
    }
    for (const spec of run.plan.jobs) if (allowed.has(spec.seat)) ordered.add(spec.seat);
    for (const seat of all) ordered.add(seat.id);
    displayed = [...ordered].map(id => people.get(id)).filter(Boolean).slice(0, desksPerView);
  }
  room?.show(displayed, state.selection, new Map(displayed.map(seat => {
    const jobs = seatsJobs(seat, run);
    const status = mainState(jobs);
    return [seat.id, {state: status, label: describe(status),
      returned: jobs.some(job => returnedJobs.has(job.spec.id))}];
  })));
  const scope = state.roomGroup ? `${roomGroups(run).find(g=>g.id===state.roomGroup)?.label || "Group"} · ${all.length} team members including nested groups. Display filter only, not an access boundary. ` : "";
  const occupied = displayed.filter(person => seatsJobs(person, run).some(job => job.state === "running")).length;
  setText($("room-hint"), scope + (all.length ? displayed.length + " visible · " + occupied + " working here. " : "") + (!all.length ? "No members in this room." : all.length > desksPerView ? (automatic ? "Following activity across " + all.length + " seats." :
    "Seats " + (offset + 1) + "–" + (offset + displayed.length) + " of " + all.length + " in the studio.") : ""));
  $("room-previous").disabled = offset === 0;
  $("room-next").disabled = offset !== null && offset + desksPerView >= all.length;
  $("room-follow").setAttribute("aria-pressed", String(offset === null));
}

function replayProjection() {
  if (state.replay.renderedFrame === state.replay.index) return state.replay.projection;
  const events = state.replay.events.slice(0, state.replay.index + 1);
  const jobs = Object.fromEntries(state.run.plan.jobs.map(spec =>
    [spec.id, {state: "pending", reason: null, queue: null, attempts: []}]));
  const run = {id: state.id, plan: state.run.plan, jobs, state: "approved", launch_pending: false,
    reason: null, started_at: null, ended_at: null, elapsed_ms: null};
  const attempts = new Map();
  for (const event of events) {
    const job = Object.hasOwn(jobs, event.job) ? jobs[event.job] : null;
    const missing = !event.attempt || !attempts.has(event.attempt);
    const {kind, details, at} = event;
    if (kind === "attempt-started" && job) {
      const attempt = {id: event.attempt, state: "running", started_at: at, started_event: event.id, ended_at: null,
        evidence: [], inputs: [], progress: [], elapsed_ms: null};
      job.state = "running";
      job.reason = null;
      job.attempts.push(attempt);
      attempts.set(event.attempt, attempt);
    } else if (job && !missing) {
      const attempt = attempts.get(event.attempt);
      if (kind === "dependency-handoff") attempt.inputs = details.inputs;
      else if (kind === "attempt-dispatched") {
        attempt.dispatched_at = at;
        attempt.dispatched_event = event.id;
        for (const field of ["harness", "version", "requested", "confirmed"]) attempt[field] = details[field];
      } else if (kind === "attempt-progress" && harnessStages[details.stage]) {
        attempt.progress.push({stage: details.stage, advice: details.advice, provisional: details.provisional, at});
        if (details.usage) attempt.usage = details.usage;
      } else if (kind.startsWith("attempt-") && attemptOutcomes.has(kind.slice(8))) {
        attempt.state = kind.slice(8);
        attempt.ended_at = at;
        attempt.ended_event = event.id;
        attempt.reason = details.reason;
        if (details.confirmed) attempt.confirmed = details.confirmed;
        if (details.acp_options) attempt.acp_options = details.acp_options;
        attempt.evidence = ownEvidence(event);
        job.state = attempt.state === "deferred" ? "pending" : attempt.state;
        job.reason = details.reason;
      }
    } else if (job && kind.startsWith("job-")) {
      job.state = kind === "job-carried" ? "passed" : kind.slice(4);
      job.reason = details.reason;
      job.origin = kind === "job-carried" ? details.origin : null;
    }
    if (kind === "amendment-approved") run.parent = details.parent;
    if (kind === "run-superseded") run.superseded_by = details.successor;
    if (kind === "run-started") {
      run.state = "running";
      run.started_at ||= at;
      run.ended_at = null;
      run.launch_pending = false;
      run.reason = null;
    } else if (kind === "run-launch-failed") {
      run.launch_pending = false;
      run.reason = details.reason;
      if (run.state === "approved") run.ended_at = at;
    } else if (kind === "run-cancel-requested") {
      run.state = "cancelling";
      run.reason = details.reason;
    } else if (kind.startsWith("run-") && Object.hasOwn(labels, kind.slice(4))) {
      if (kind !== "run-interrupted" || run.state !== "cancelling") run.state = kind.slice(4);
      run.reason = details.reason;
      run.launch_pending = false;
      if (run.state !== "cancelling") run.ended_at = at;
    } else if (kind === "control-accepted") {
      if (["start", "resume", "retry"].includes(details.action)) {
        run.launch_pending = true;
        if (!details.pending_admission) {
          run.state = "approved";
          run.ended_at = null;
          run.reason = null;
        }
      } else if (details.action === "pause") {
        run.launch_pending = false;
        run.state = run.state === "running" ? "pausing" : "paused";
        if (run.state === "paused") run.ended_at = at;
      } else if (details.action === "cancel" && run.state !== "cancelled") {
        run.state = "cancelling";
      }
    } else if (kind === "control-unknown" && details.action === "recover" && details.attempts?.length) {
      if (run.state !== "cancelling") run.state = "interrupted";
      run.reason = details.reason;
      run.launch_pending = false;
    }
  }
  const frameTime = events.at(-1)?.at;
  run.captured_at = frameTime;
  for (const attempt of attempts.values()) {
    attempt.elapsed_ms = Math.max(0, Date.parse(attempt.ended_at || frameTime) - Date.parse(attempt.started_at));
  }
  const elapsedEnd = run.ended_at || (runningStates.has(run.state) ? frameTime : null);
  if (elapsedEnd && run.started_at) run.elapsed_ms = Math.max(0, Date.parse(elapsedEnd) - Date.parse(run.started_at));
  for (const spec of run.plan.jobs) {
    const job = jobs[spec.id];
    if (job.state !== "pending") continue;
    const deps = spec.needs.filter(id => jobs[id]?.state !== "passed");
    const reason = run.state === "approved" ? "approval-to-start" :
      run.state === "running" ? deps.length ? "dependencies" : "recorded" : run.state;
    job.queue = {reason: run.launch_pending ? "launch" : reason, waiting_for: reason === "dependencies" ? deps : []};
  }
  state.replay.renderedFrame = state.replay.index;
  return state.replay.projection = {run, events};
}

function walkFor(events, run) {
  if (state.view !== "room") return;
  const arrivals = new Map();
  for (const event of events) {
    const spec = specById(event.job, run);
    if (!spec) continue;
    if (event.kind === "attempt-started" && !spec.needs.length) arrivals.set(spec.seat, null);
  }
  for (const [receiver, sender] of arrivals) room?.walk(receiver, sender);
}

function renderReplay(events) {
  const replay = state.replay;
  const item = events.at(-1);
  const atStart = replay.index === 0;
  const atEnd = replay.index >= replay.events.length - 1;
  $("replay-frame").max = replay.events.length - 1;
  $("replay-frame").value = replay.index;
  $("replay-frame").setAttribute("aria-valuetext", "Event " + (replay.index + 1) + " of " + replay.events.length);
  $("replay-prev").setAttribute("aria-disabled", atStart);
  $("replay-next").setAttribute("aria-disabled", atEnd);
  $("replay-play").setAttribute("aria-pressed", Boolean(playTimer));
  setText($("replay-play"), playTimer ? "Pause replay" : atEnd ? "Play from beginning" : "Play replay");
  setText($("replay-caption"), (replay.index + 1) + " of " + replay.events.length + " · " + eventMessage(item));
}

function stopReplay() {
  clearInterval(playTimer);
  playTimer = undefined;
}

function toggleReplay() {
  room?.stop();
  if (state.replay !== null) {
    stopReplay();
    state.replay = null;
  } else {
    if (state.catchingUp || !state.events.length) return;
    state.replay = {events: [...state.events], index: 0};
  }
  render();
}

function seek(index, animate) {
  const replay = state.replay;
  if (!replay || index < 0 || index >= replay.events.length) return;
  if (!animate) room?.stop();
  replay.index = index;
  if (index >= replay.events.length - 1) stopReplay();
  render();
  if (animate) walkFor([replay.events[index]], state.run);
}

function playReplay() {
  if (playTimer) {
    stopReplay();
    render();
    return;
  }
  if (!state.replay || state.replay.events.length < 2) return;
  if (state.replay.index === state.replay.events.length - 1) seek(0, false);
  playTimer = setInterval(() => seek(state.replay.index + 1, true), 1550);
  render();
}

let pollGeneration = 0, pollRequest;

function stopPoll() {
  ++pollGeneration;
  clearTimeout(pollTimer);
  pollRequest?.abort();
}

async function sync(id, generation, first = false) {
  const request = new AbortController();
  pollRequest = request;
  try {
    const events = [];
    let result;
    do {
      result = await api("status", {id, after: state.cursor, limit: first || state.catchingUp ? 500 : 100}, request.signal);
      if (generation !== pollGeneration) return;
      events.push(...result.events);
      state.events.push(...result.events);
      state.cursor = result.cursor;
      // A status page includes the latest snapshot even while its event history is paginated.
      const firstPage = !state.run;
      const changed = state.run?.revision !== result.revision;
      if (!firstPage) result.plan = state.run.plan;
      state.run = result;
      state.online = true;
      const wasCatchingUp = state.catchingUp;
      state.catchingUp = result.has_more;
      if (firstPage) updateRunPicker();
      if (state.catchingUp && (!wasCatchingUp || changed)) render();
    } while (result.has_more);
    const verdict = recordedVerdict(state.events);
    state.retryJobs = verdict?.verdict === "changes-requested" ? verdict.jobs : [];
    render();
    trace.refresh();
    if (!first && state.replay === null) walkFor(events, result);
  } catch (error) {
    if (generation !== pollGeneration) return;
    state.online = false;
    if (state.run) render();
    else setEmpty("The selected run is unavailable", error.message);
  } finally {
    if (pollRequest === request) pollRequest = undefined;
    if (generation === pollGeneration) pollTimer = setTimeout(() => sync(id, generation), 1500);
  }
}

function restartPoll() {
  if (!state.id) return;
  stopPoll();
  return sync(state.id, pollGeneration);
}

async function chooseRun(id) {
  ++runSelection;
  trace.reset();
  stopReplay();
  room?.stop();
  stopPoll();
  ApolloInbox.render(null, false);
  if (typeof TaskContinuity !== "undefined") TaskContinuity.render(null,false);
  Object.assign(state, {run: null, id, events: [], cursor: 0, selection: null, deskOffset: null, roomGroup: "", replay: null,
    retryJobs: [], online: false, catchingUp: false});
  $("seat-search").value = "";
  rosterSearch = hierarchyView = selectTrigger = null;
  sessionStorage.setItem(ApolloProjects.key("office-run"), id);
  $("run").hidden = true;
  setEmpty("Opening the run", "Reading the approved plan and recorded events.");
  await sync(id, pollGeneration, true);
}

async function chooseSession(id) {
  notice();
  $("office-switcher").open = false;
  await chooseRun(id);
  if (state.run?.id === id && !document.querySelector("dialog[open]")) $("work-title").focus();
}

function setEmpty(title, text, setup = false, plan = false) {
  $("run").hidden = true;
  $("empty").hidden = false;
  $("notice").hidden = false;
  setText($("empty-title"), title);
  setText($("empty-text"), text);
  $("empty-setup").hidden = !setup;
  $("empty-plan").hidden = !plan;
}

function runOptionText(title, id, status) {
  return title + " · " + describe(status) + " · " + id.slice(0, 8);
}

function updateRunPicker(keep = state.id) {
  $("run-picker").hidden = state.runs.length === 0;
  const current = state.run?.id === keep ? state.run : null;
  const status = current && (current.launch_pending ? "launch" : current.state);
  const values = state.runs.map(run => new Option(runOptionText(run.title, run.id,
    (run.id === keep && status) || run.state), run.id));
  const picker = $("run-select");
  picker.replaceChildren(...values);
  const found = state.runs.find(run => run.id === keep);
  if (!found && current) {
    picker.append(new Option(runOptionText(current.plan.assignment.title, keep, status), keep));
  }
  if (keep && [...picker.options].some(option => option.value === keep)) picker.value = keep;
  else if (values.length) {
    const placeholder = new Option("Choose an approved run", "", true, true);
    placeholder.disabled = true;
    picker.prepend(placeholder);
    picker.value = "";
  }
  $("run-more").hidden = state.runBefore === null;
  renderOfficeCards();
}

async function loadRuns(older = false) {
  const result = await api("list", older ? {before: state.runBefore} : {});
  state.runs = older ? state.runs.concat(result.runs) : result.runs;
  state.runBefore = result.next_before;
  updateRunPicker();
}

function activePlan(ticket) {
  return $("plan-dialog").open && planTicket === ticket;
}

async function loadAssignments(older = false, ticket) {
  const result = await api("projects", older ? {before: state.assignmentBefore} : {});
  if (ticket !== undefined && !activePlan(ticket)) return;
  state.planningLimits = result.planning_limits;
  if (state.planningLimits) {
    for (const scope of ["workspace", "project"]) $("plan-" + scope + "-slots").max = state.planningLimits.slots;
  }
  const previous = $("assignment-select").value;
  state.assignments = older ? state.assignments.concat(result.assignments) : result.assignments;
  state.assignments = [...new Map(state.assignments.map(item => [item.id, item])).values()];
  state.assignmentBefore = result.next_before;
  $("plan-open").hidden = !state.assignments.length;
  $("assignment-select").replaceChildren(...state.assignments.map(assignmentOption));
  if (state.assignments.some(assignment => assignment.id === previous)) $("assignment-select").value = previous;
  $("assignment-more").hidden = state.assignmentBefore === null;
}

function assignmentOption(assignment) {
  return new Option(assignment.title + " · revision " + assignment.revision, assignment.id);
}

async function openSetupHandoff() {
  const id = planLink.get("assignment");
  const revision = planLink.get("assignment_revision");
  const draftRevision = planLink.get("draft_revision");
  if (id === null && revision === null) return;
  const returnToSetup = "Return to Setup to preview the saved plan again.";
  if (!id || !/^[1-9]\d*$/.test(revision || "") || (draftRevision !== null && (!/^[1-9]\d*$/.test(draftRevision) || !Number.isSafeInteger(Number(draftRevision))))) {
    notice("The plan link is missing an assignment or revision. " + returnToSetup);
    return;
  }
  try {
    let assignment = state.assignments.find(item => item.id === id);
    if (!assignment) {
      const {ok, data} = await ApolloProjects.request("get", {id}, {signal: AbortSignal.timeout(12000)});
      if (!ok) throw Error(data.error || "Could not find the linked assignment.");
      assignment = {id: data.id, title: data.title, revision: data.revision};
    }
    if (String(assignment.revision) !== revision) {
      notice("The saved assignment changed since this plan link was opened. " + returnToSetup);
      return;
    }
    await openPlan($("plan-open"), assignment);
    if (draftRevision !== null) linkedDraftRevision = Number(draftRevision);
    if (planLink.get("journey") === "review") await previewPlan();
  } catch (error) {
    notice(error.message + " " + returnToSetup);
  }
}

async function init() {
  try {
    await ApolloProjects.init(() => state.busy ? "Wait for the current operation before switching projects." : "");
    const filter = sessionStorage.getItem(ApolloProjects.key("office-filter"));
    if ([...$("office-filter").options].some(option => option.value === filter)) $("office-filter").value = filter;
    await Promise.all([loadAssignments(), loadRuns()]);
    $("delegation-open").hidden = false;
    if (state.runs.length) {
      const last = planLink.get("run") || sessionStorage.getItem(ApolloProjects.key("office-run")) || state.runs[0].id;
      await chooseRun(last);
      const target = planLink.get("inspect"), expectedTask = planLink.get("inspect_task");
      if (target && expectedTask) {
        if (target === "review" && state.run?.task?.current.id === expectedTask && state.run.task.active_run === last) {
          await openReview(last, $("run-select"),!controlsReady());
        } else {
          const panel = target === "inbox" ? $("live-inbox") : $("task-continuity");
          if (state.run?.task?.current.id === expectedTask && state.run.task.active_run === last && !panel.hidden) {
            if (panel.id === "task-continuity") $("office-details").open = true;
            panel.open = true;
            panel.querySelector("summary")?.focus();
          } else notice("This task changed. Refresh Tasks needing attention.");
        }
      }
    } else if (state.assignments.length) {
      setEmpty("The office is ready to plan.", "Choose a saved assignment and preview its jobs before approving a run.",
        false, true);
    } else {
      setEmpty("Set up your first assignment.", "Save an assignment in Setup. Its approved runs and evidence will appear here.", true);
    }
    await openSetupHandoff();
    officeJourney();
    if (history.state?.attention?.project === ApolloProjects.key("attention")) $("project-attention").open = true;
  } catch (error) {
    setEmpty("The office couldn’t open.", error.message, true);
  }
}

function replaceDialog(title, content) {
  setText($("dialog-title"), title);
  if (dialogTrail.length) {
    const back = button("← Back to " + dialogTrail.at(-1).title.toLowerCase(), () => {
      ++dialogTicket;
      const previous = dialogTrail.pop();
      $("dialog-title").textContent = previous.title;
      $("dialog-body").replaceChildren(...previous.content);
      previous.trigger.focus();
    }, null, "text-button");
    $("dialog-body").replaceChildren(back, content);
    return;
  }
  $("dialog-body").replaceChildren(content);
}

function openDialog(title, content, trigger) {
  const dialog = $("inspect-dialog");
  if (!dialog.open) {
    dialogTrail.length = 0;
    dialog.trigger = trigger;
    replaceDialog(title, content);
    dialog.showModal();
  } else {
    dialogTrail.push({title: $("dialog-title").textContent, content: [...$("dialog-body").children], trigger});
    replaceDialog(title, content);
  }
  $("dialog-title").focus();
}

function describeResourceGate(gate) {
  if (!gate) return null;
  const unit = {reported_input_tokens: "reported input tokens", reported_output_tokens: "reported output tokens",
    prompt_bytes: "verified prompt bytes", dispatch_elapsed_ms: "ms from dispatch to settlement"}[gate.metric];
  const range = gate.maximum === undefined ? "At least " + gate.minimum : gate.minimum + " to " + gate.maximum;
  return range + " " + unit + (gate.window ? " across the last " + gate.window + " settlements" : "") +
    (gate.minimum_drop ? ", down at least " + gate.minimum_drop + " from the preceding window" : "");
}

function taskHistory(view) {
  const section = element("details");
  section.append(element("summary", "Task identity and attempts"));
  const label = element("label", "Approved task");
  const picker = element("select");
  const records = element("div");
  for (const task of view.identities) {
    const option = element("option", task.job + " (" + task.seat + ")");
    option.value = task.job;
    picker.append(option);
  }
  function showTask() {
    const task = view.identities[picker.selectedIndex];
    if (!task) return;
    const attempts = view.attempts.filter(item => item.task === task.task);
    const lineage = view.agent_lineage?.[task.seat];
    const identity = element("details", null, "identity-digests");
    identity.append(element("summary", "View exact identifiers"), facts([
      ["Logical task", task.task], ["Agent version",lineage?.agent_sha256],
      ["Settings from",Object.entries(lineage?.setting_sources || {}).map(([key,value]) => key+" ("+value+")").join(", ")],
      ["Instruction default",lineage?.instructions_default], ["Context default",lineage?.context_default],
      ["Context mode",lineage?.context_mode],
      ["Assignment overrides",Object.entries(lineage?.overrides || {}).map(([key,value]) =>
        key.replace("_override","")+" ("+value+")").join(", ")],
      ["Role version", task.role_sha256], ["Team snapshot", task.team_sha256],
      ["Saved profile", task.profile], ["Work contract", task.contract_sha256]
    ]));
    records.replaceChildren(facts([["Seat", task.seat], ["Role", task.role]]),
      element("h4", "Recorded attempts (" + attempts.length + ")"));
    for (const attempt of attempts) records.append(facts([
      ["Attempt", attempt.id], ["State", attempt.state],
      ["Reported session reference", attempt.native_session || (task.kind === "harness" ? "Unobserved" : null)]
    ]));
    records.append(identity);
  }
  picker.onchange = showTask;
  label.append(picker);
  section.append(label, records);
  showTask();
  return section;
}

async function openResourceEnvelope(id, trigger) {
  const ticket = ++dialogTicket, selection = runSelection;
  openDialog("Attempts and usage", element("p", "Reading retained claim evidence…"), trigger);
  try {
    const view = await api("foundation", {id});
    if (!inspectIsCurrent(id, selection, ticket)) return;
    const body = element("div", null, "attempt-budget");
    const reservation = view.reservation;
    body.append(element("h3", reservation.claimed + " of " + reservation.max_activations + " attempts used"),
      element("p", "Each retry counts toward the limit. Approved child runs keep their reserved attempts."), facts([
      ["New attempts before", view.claim_before],
      ["Used by earlier plans", reservation.prior_claims], ["Remaining", reservation.remaining],
      ["Unreserved", reservation.discretionary], ["Reserved for verification", reservation.protected_verification], ["Protected managed children", reservation.protected_managed_children], ["Protected conditional observers", reservation.protected_observers], ["Protected adaptive actions", reservation.protected_actions],
      ["Evidence coverage", view.coverage], ["Claim replay", view.claim_replay],
      ["Scheduler active (ms)", view.admission_time?.total_ms], ["Timing coverage", view.admission_time?.coverage]
    ]));
    if (view.participants) body.append(facts([
      ["Required seats", view.participants.required.length], ["Required seats with a pass", view.participants.completed.length],
      ["Required tasks still open", view.participation.missing.length]
    ]));
    const account = view.accounting;
    if (account) body.append(element("h4", "Usage across approved revisions"), facts([
      ["Plans", account.runs.length], ["Settled attempts", account.settled ?? "Unknown"],
      ["Outstanding attempts", account.held ?? "Unknown"], ["Reported cost (USD)", account.reported_usd ?? "Unknown"],
      ["Attempts without cost data", account.unknown_cost_attempts ?? "Unknown"], ["Record coverage", account.coverage]
    ]), element("p", "Reported costs can be incomplete. Apollo limits attempts and cannot enforce a billing limit."));
    if (view.exposure) body.append(facts([["Recorded handoffs at dispatch", view.exposure.count],
      ["Handoff coverage", view.exposure.coverage]]));
    body.append(taskHistory(view));
    const occupancy = view.bottlenecks.occupancy;
    body.append(element("h4", "Time with active attempts"), facts([
      ["Coverage", occupancy.coverage], ["At least one attempt (ms)", occupancy.busy_ms ?? "Unknown"],
      ["Overlapping attempts (ms)", occupancy.overlap_ms ?? "Unknown"], ["All slots occupied (ms)", occupancy.at_capacity_ms ?? "Unknown"]
    ]), element("p", "Concurrent attempts count once toward elapsed time. A full set of slots can occur even when no task is waiting."));
    for (const [id, group] of Object.entries(reservation.groups || {})) body.append(element("h4", id), facts([
      ["Members", group.jobs.join(", ")], ["Claims", group.claimed], ["Maximum claims", group.max_activations],
      ["Maximum concurrent", group.max_parallel], ["Protected claims", group.protected], ["Discretionary", group.discretionary]
    ]));
    const accounting = view.bottlenecks;
    const contention = accounting.tool_contention;
    if (contention?.coverage === "complete") body.append(facts([
      ["Attempts waiting on the same seat and tool", contention.affected],
      ["Combined waiting time (ms)", contention.wait_ms]
    ]));
    if (accounting.dispatch_by_route) {
      const local = accounting.dispatch_by_route.local_tool;
      const harness = accounting.dispatch_by_route.harness;
      body.append(element("h4", "Dispatch to settlement"), facts([
        ["Local tools (ms)",local.observed_ms ?? "Unknown"],
        ["Harness tasks (ms)",harness.observed_ms ?? "Unknown"],
        ["Local tool times missing",local.latency.unknown], ["Harness times missing",harness.latency.unknown]
      ]), element("p", "Totals add each attempt separately. Overlapping attempts can exceed elapsed time."));
    }
    if (accounting.failure_links?.links.length) {
      const blockers = element("details");
      blockers.append(element("summary", "Blocked tasks and earlier failures"));
      for (const link of accounting.failure_links.links) blockers.append(facts([
        ["Blocked task",link.job], ["Event",link.event],
        ["Prerequisites",link.prerequisites.map(source=>source.job + " · " + source.event).join("\n")]
      ]));
      body.append(blockers);
    }
    const path = view.bottlenecks.observed_path;
    if (path?.steps.length) body.append(element("h4","Last prerequisite to finish at each step"),
      facts([["Task order", path.jobs.join(" → ")], ["Admission to last completion (ms)",path.elapsed_ms],
        ["Steps with tied finish times",path.steps.filter(step=>step.tied_with.length).length]]));
    for (const tool of view.bottlenecks.tool_overlap || []) body.append(facts([
      ["Tool version",tool.tool_sha256], ["Overlapping dispatches (ms)",tool.overlap_ms ?? "Unknown"]
    ]));
    const children = view.managed_children;
    if (children) {
      body.append(element("h4", "Managed descendants"), facts([["Reserved approvals", children.reserved + " / " + children.limit],
        ["Remaining approvals", children.remaining], ["Actual child claims", children.claimed], ["Active descendants", children.active], ["Maximum concurrent descendants", children.max_parallel]]));
      if (children.limit > 0 && children.children.length) {
        const panel = element("div");
        async function cancelChildren(approval) {
          if (!inspectIsCurrent(id, selection, ticket)) return;
          panel.replaceChildren(element("p", approval ? "Requesting cancellation…" : "Checking descendants…"));
          try {
            const result = await api("managed-cancel", approval ? {id,approval} : {id});
            if (!inspectIsCurrent(id, selection, ticket)) return;
            panel.replaceChildren(element("p", result.applied ?
              "Cancellation requested. Reopen this view to check outstanding attempts." :
              "This leaves the root run and future approvals unchanged. Running attempts keep their slots until exit is confirmed."));
            for (const child of result.applied ? result.controls : result.targets)
              panel.append(facts([["Run", child.run], ["State", child.state]]));
            if (!result.applied && result.targets.length)
              panel.append(button("Request cancellation for " + result.targets.length + " listed runs",
                () => cancelChildren(result.id), "confirm-child-cancel"));
            else if (!result.applied) panel.append(element("p","No descendants can be cancelled."));
          } catch (error) {
            panel.replaceChildren(element("p",error.message));
          }
        }
        body.append(button("Preview descendant cancellation", () => cancelChildren(), "preview-child-cancel"), panel);
      }
      for (const child of children.children) body.append(facts([["Run", child.run], ["Parent", child.parent], ["Depth", child.depth], ["Claims", child.claimed]]));
    }
    if (view.subtree_resources) {
      const tree = view.subtree_resources;
      body.append(element("h4", "Root and verified descendants"), facts([
        ["Combined claims", tree.claimed + " / " + tree.max_activations], ["Outstanding claims", tree.outstanding],
        ["Protected unclaimed child claims", tree.protected_unclaimed_child_claims], ["Coverage", tree.coverage],
        ["Resource checkpoint", tree.checkpoint]
      ]));
    }
    const observed = view.resource_observation;
    if (observed) {
      const usage = element("details");
      usage.append(element("summary", "Provider usage"), element("p", "Providers may count the same tokens in more than one field. Check how many attempts reported each value."));
      for (const [name, field] of Object.entries(observed.fields)) usage.append(facts([
        [name.replaceAll("_", " "), field.reported ?? "Unknown"],
        ["Attempts reporting", field.attempts_reported + " of " + (field.attempts_reported + field.attempts_missing)]
      ]));
      body.append(usage);
    }
    replaceDialog("Attempts and usage", body);
  } catch (error) { if (inspectIsCurrent(id, selection, ticket)) replaceDialog("Attempts and usage", element("p", error.message)); }
}

async function openRetryPolicy(id, trigger) {
  const ticket = ++dialogTicket, selection = runSelection;
  openDialog("Bounded retry policy", element("p", "Checking current evidence and protected capacity…"), trigger);
  try {
    const view = await api("policy-preview", {id});
    if (!inspectIsCurrent(id, selection, ticket)) return;
    const body = element("div");
    body.append(element("p", view.reason), facts([
      ["Policy", view.policy?.mode], ["Used retry steps", view.used_steps],
      ["Selected job", view.action?.job], ["Repeated observable failures", view.action?.repeated_failures],
      ["Exact proposal digest", view.digest], ["Blocked jobs", view.blocked?.map(item=>item.job+": "+item.reason).join("\n")]
    ]));
    if (view.action && ["rule", "automatic"].includes(view.policy.mode)) {
      body.append(element("p", "Advance one approved retry step using the existing scheduler. No other work is admitted. Repeated failure and capacity guards remain active."));
      const status = element("p"); status.setAttribute("role", "status");
      const submit = button("Advance this exact retry step", async () => {
        if (!controlsReady() || state.catchingUp || state.replay || !inspectIsCurrent(id, selection, ticket)) return;
        submit.disabled = true; state.busy = true; setText(status, "Revalidating and admitting…");
        try {
          const response = await api("policy-apply", {id, digest:view.digest});
          if (!inspectIsCurrent(id, selection, ticket)) return;
          if (response.control.outcome === "accepted") { $("inspect-dialog").close(); notice("Approved retry step accepted."); }
          else setText(status, response.control.reason || response.control.outcome);
        } catch (error) { if (inspectIsCurrent(id, selection, ticket)) setText(status,error.message); }
        finally { state.busy = false; if (state.id === id && runSelection === selection) await restartPoll(); else render(); }
      }, null, "primary");
      body.append(submit,status);
    } else if (view.action) body.append(element("p", "Propose-only: use the ordinary manual retry control if you choose to proceed."));
    replaceDialog("Bounded retry policy",body);
  } catch(error) { if(inspectIsCurrent(id,selection,ticket)) replaceDialog("Bounded retry policy",element("p",error.message)); }
}

function openFreshAction(run, trigger) {
  const ticket=++dialogTicket, selection=runSelection;
  const current=()=>inspectIsCurrent(run.id,selection,ticket);
  const body=element("div"), output=element("div"), status=element("p");status.setAttribute("role","status");
  body.append(element("p","Prepare a separate report plan. This cannot steer or cancel the origin, copy its report, or start work. Import the exact specification in Setup, preview and approve it separately."));
  function field(label,tag="input"){const wrap=element("label",label),input=element(tag);wrap.append(input);body.append(wrap);return input;}
  function option(select,value,label){const opt=element("option",label||value);opt.value=value;select.append(opt);}
  const kind=field("Action","select");
  for(const name of ["replicate","investigate","retrieve","reassign-settled","escalate-fresh"])option(kind,name);
  const origin=field("Settled origin report","select");
  for(const job of run.plan.jobs.filter(job=>job.kind==="harness"&&!job.acceptance&&!job.mcp&&!job.observe_jobs&&!job.managed_reply&&!job.fresh_action))option(origin,job.id,job.id+" · "+job.seat);
  const target=field("Different configured seat","select"), instruction=field("Explicit task (leave blank to replicate)","textarea"), paths=field("Approved source paths (one per line; leave blank to replicate)","textarea"), query=field("Optional lexical query");
  const refreshTargets=()=>{
    const previous=target.value,owner=run.plan.jobs.find(job=>job.id===origin.value)?.seat;
    target.replaceChildren();for(const seat of run.plan.assignment.seats.filter(seat=>seat.id!==owner))option(target,seat.id,seat.display_name||seat.name||seat.id);
    if(Array.from(target.options).some(item=>item.value===previous))target.value=previous;
    output.replaceChildren();setText(status,"");
  };
  origin.onchange=refreshTargets;refreshTargets();
  for(const input of [kind,target,instruction,paths,query])input.addEventListener("input",()=>{output.replaceChildren();setText(status,"");});
  const prepare=button("Preview fresh action specification",async()=>{
    if(!current()||!controlsReady())return;prepare.disabled=true;output.replaceChildren();
    try{
      const options={kind:kind.value,job:origin.value,target:target.value.trim()};
      if(instruction.value.trim()||kind.value!=="replicate")options.instruction=instruction.value;
      if(paths.value.trim()||kind.value!=="replicate")options.paths=paths.value.split("\n").map(value=>value.trim()).filter(Boolean);
      if(query.value.trim())options.query=query.value.trim();
      const action={"reassign-settled":"reassign","escalate-fresh":"escalate"}[options.kind]||options.kind;
      delete options.kind;
      const proposal=await api("action-proposal",{id:run.id,kind:action,options});
      if(!current())return;
      const data=proposal.preview;
      const spec=element("textarea");spec.rows=10;spec.readOnly=true;spec.value=JSON.stringify(data.spec,null,2);spec.setAttribute("aria-label","Fresh action import specification");
      const download=button("Download specification JSON",()=>{
        if(!current())return;const url=URL.createObjectURL(new Blob([spec.value],{type:"application/json"}));
        const link=element("a");link.href=url;link.download="apollo-fresh-action-"+data.id.slice(0,12)+".json";link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
      });
      output.append(facts([["Proposal",proposal.id],["Exact preview",data.id],["Origin attempt",data.origin.attempt],["Target",data.origin.target],["Coverage",data.origin.coverage]]),element("p","Download the JSON, then use Setup's specification import. Nothing is saved, approved or started."),spec,download);
      setText(status,"Preview ready.");
    }catch(error){if(current())setText(status,error.message);}finally{prepare.disabled=false;}
  });
  body.append(prepare,status,output);openDialog("Prepare fresh action",body,trigger);
}

// Project-scoped operator queue also works before any run has been approved.
// No bearer credentials are issued, stored or shown by this UI.
async function openDelegationQueue(trigger) {
  const ticket=++dialogTicket, selection=runSelection;
  const current=()=>dialogTicket===ticket && runSelection===selection && $("inspect-dialog").open;
  const body=element("div"), entries=element("section"), status=element("p");
  status.setAttribute("role","status");
  body.append(element("p","Inspect requests for this project. Preview and approve exact plans, release exact reviewed excerpts, or revoke future grant access. Approval never starts execution. Issue or rotate credentials privately using the CLI."),status,entries);
  openDialog("Delegation inbox",body,trigger);
  let pageCursor=null, loading=false, pageGeneration=0;
  async function load(before=null){
    if(!current()||loading)return;loading=true;setText(status,"Checking grants…");
    const generation=++pageGeneration, active=()=>current()&&generation===pageGeneration;
    entries.replaceChildren();
    try{
      const page=await api("delegation-queue",before===null?{}:{before});if(!active())return;
      pageCursor=before;setText(status,page.entries.length?"":"No grants on this page.");
      const refresh=button("Refresh inbox",()=>{if(!state.busy)load(pageCursor);});entries.append(refresh);
      for(const entry of page.entries){
        const g=entry.grant,p=entry.proposal, item=element("section",null,"candidate-item"), panel=element("div"), note=element("p");
        note.setAttribute("role","status");
        item.append(element("h3",g.requester+" → "+g.target),facts([["Grant",g.id],["Recipient",g.recipient],["Assignment",g.assignment],["Source run",g.managed_source?.run],["Source job",g.managed_source?.job],["Target job",g.job],["Channel",g.request_kind||"delegate"],["Expires",new Date(g.expires*1000).toLocaleString()],["Grant status",entry.state],["Proposal",p?.id],["Correlation",p?.correlation],["Run",entry.admitted?.state|| (p?"Awaiting approval": "Not proposed or collected")]]));
        // Each new preview invalidates earlier pending confirmations in this item.
        let operation=0;
        function previewAction(label,action,args,confirmLabel,onSuccess){
          const control=button(label,async()=>{
            if(!active()||state.busy)return;
            const op=++operation;panel.replaceChildren();setText(note,"Checking exact preview…");control.disabled=true;
            try{
              const data=await api(action,args);if(!active()||op!==operation)return;
              setText(note,"");panel.replaceChildren(element("pre",JSON.stringify(data,null,2),"readiness-paths"));
              const approve=button(confirmLabel,async()=>{
                if(!active()||op!==operation||state.busy)return;approve.disabled=true;state.busy=true;
                try{const result=await api(action,{...args,approval:data.id});if(active()&&op===operation){++operation;await onSuccess(result);}}
                catch(error){if(active()&&op===operation){setText(note,error.message);approve.disabled=false;}}
                finally{state.busy=false;}
              });panel.append(approve);
            }catch(error){if(active()&&op===operation)setText(note,error.message);}finally{control.disabled=false;}
          });item.append(control);
        }
        if(entry.state==="current"){
          const registration=element("details");
          registration.append(element("summary","Connect a local client"));
          const actor=element("select"), client=element("select");
          for(const id of new Set([g.requester,g.recipient])) actor.append(new Option(id,id));
          for(const name of ["codex","claude","copilot","cline","opencode","other"]) client.append(new Option(name,name));
          labeled(registration,"Participant",actor);
          labeled(registration,"Native client",client);
          const config=element("section");
          let generation=0;
          actor.onchange=client.onchange=()=>{generation++;config.replaceChildren();};
          registration.append(button("Prepare local stdio settings",async()=>{
            const selected=++generation;
            config.replaceChildren();
            try{
              const data=await api("delegation-registration",{grant:g.id,actor:actor.value,harness:client.value});
              if(!active()||generation!==selected)return;
              config.append(element("p",data.instructions),element("p",data.note),
                facts([["Client",data.harness],["Registration guide",data.guide],["Allowed tools",data.tools.join(", ")],["Private environment variable",data.required_environment[0]]]),
                element("pre",JSON.stringify({command:data.command,args:data.args},null,2),"readiness-paths"));
            }catch(error){if(active()&&generation===selected)config.replaceChildren(element("p",error.message));}
          }),config);
          item.append(registration);
        }
        if(entry.admitted)item.append(button("Open approved run",()=>openRelatedRun(entry.admitted.id)));
        if(entry.state==="current"&&!entry.admitted){
          if(p)previewAction("Preview proposed plan","delegation-proposal",{proposal:p.id},"Approve exact plan (do not start)",()=>load(pageCursor));
          else if(g.managed_source)previewAction("Preview reviewed request","managed-collect",{id:g.managed_source.run,grant:g.id},g.admit_on_collect?"Collect and approve exact child (do not start)":"Collect exact request",()=>load(pageCursor));
        }
        if(entry.state==="current"&&p&&g.evidence_queries){
          const queries=button("Evidence requests",async()=>{
            if(!active()||state.busy)return;
            const op=++operation;queries.disabled=true;panel.replaceChildren();setText(note,"Checking requested excerpts…");
            try{
              const list=await api("delegation-evidence-list",{proposal:p.id});if(!active()||op!==operation)return;
              setText(note,list.length?"":"No evidence requests.");
              for(const q of list){
                const query=element("section",null,"candidate-item"), qstatus=element("p"), detail=element("div");qstatus.setAttribute("role","status");
                query.append(facts([["Query",q.query],["ID",q.id],["State",q.state]]));
                const prepare=button("Preview exact redacted excerpt",async()=>{
                  if(!active()||op!==operation)return;prepare.disabled=true;detail.replaceChildren();
                  try{const data=await api("delegation-evidence-release",{query:q.id});if(!active()||op!==operation)return;
                    detail.append(element("pre",JSON.stringify(data,null,2),"readiness-paths"));
                    const release=button("Release exact excerpt",async()=>{
                      if(!active()||op!==operation||state.busy)return;release.disabled=true;state.busy=true;
                      try{await api("delegation-evidence-release",{query:q.id,approval:data.id});if(active()&&op===operation)await load(pageCursor);}
                      catch(error){if(active()&&op===operation){setText(qstatus,error.message);release.disabled=false;}}finally{state.busy=false;}
                    });detail.append(release);
                  }catch(error){if(active()&&op===operation)setText(qstatus,error.message);}finally{prepare.disabled=false;}
                });query.append(prepare,qstatus,detail);panel.append(query);
              }
            }catch(error){if(active()&&op===operation)setText(note,error.message);}finally{queries.disabled=false;}
          });item.append(queries);
        }
        if(entry.state!=="revoked")previewAction("Preview revoke grant","delegation-revoke",{grant:g.id},"Revoke access (approved runs unchanged)",()=>load(pageCursor));
        item.append(note,panel);entries.append(item);
      }
      if(before!==null)entries.append(button("Newest grants",()=>{if(!state.busy)load();}));
      if(page.next_before!==null)entries.append(button("Older grants",()=>{if(!state.busy)load(page.next_before);}));
    }catch(error){if(active()){setText(status,error.message);entries.append(button("Retry inbox",()=>load(before)));}}
    finally{loading=false;}
  }
  await load();
}

async function openManagedInbox(run, trigger) {
  const ticket=++dialogTicket, selection=runSelection;
  const current=()=>inspectIsCurrent(run,selection,ticket);
  const body=element("div");
  body.append(element("p","Only operator-issued grants bound to this managed report are listed. Use the CLI to issue and protect credentials. Collect a reviewed request and approve its exact child plan. An opted-in bounded grant may combine both in one exact approval; execution is another action."));
  const entries=element("section");body.append(entries);openDialog("Managed requests",body,trigger);
  async function load(){
    entries.replaceChildren(element("p","Checking scoped requests…"));
    try{
      const view=await api("managed-inbox",{id:run});if(!current())return;
      entries.replaceChildren();if(!view.entries.length)entries.append(element("p","No bound grants in the most recent 100. Issue a grant using the managed source run and job in the CLI."));
      for(const entry of view.entries){
        const g=entry.grant, item=element("section",null,"candidate-item"),status=element("p"),preview=element("div");status.setAttribute("role","status");
        item.append(element("h3",g.requester+" → "+g.target),facts([["Grant",g.id],["Source job",g.managed_source.job],["Recipient",g.recipient],["Request channel",g.request_kind||"delegate"],["Request content",g.fanout_template_sha256?"Reviewed selected fan-out slot":g.addressed_request?"Reviewed addressed question":"Fixed target only"],["Admission",g.admit_on_collect?"Combined exact approval":"Separate approval"],["Proposal",entry.proposal?.id],["Correlation",entry.proposal?.correlation],["Question digest",entry.proposal?.question?.message_sha256],["Status",entry.admitted?entry.admitted.state:entry.current?(entry.proposal?"Awaiting approval":"Not collected"):"Historical or stale"]]));
        if(entry.admitted)item.append(button("Open child run",()=>openRelatedRun(entry.admitted.id)));
        if(entry.current&&!entry.admitted){
          const action=entry.proposal?"managed-child":"managed-collect";
          const prepare=button(entry.proposal?"Preview child plan":"Preview reviewed request",async()=>{
            if(!current()||!controlsReady())return;prepare.disabled=true;
            try{
              const args={id:run,grant:g.id},data=await api(action,args);if(!current())return;
              preview.replaceChildren(element("pre",JSON.stringify(data,null,2),"readiness-paths"));
              const confirm=button(entry.proposal?"Approve exact child plan (do not start)":data.child?"Collect and approve exact child plan (do not start)":"Collect exact reviewed request",async()=>{
                if(!current()||!controlsReady())return;confirm.disabled=true;
                try{await api(action,{...args,approval:data.id});if(current())await load();}catch(error){if(current()){setText(status,error.message);confirm.disabled=false;}}
              });preview.append(confirm);
            }catch(error){if(current())setText(status,error.message);}finally{prepare.disabled=false;}
          });item.append(prepare,preview);
        }
        item.append(status);entries.append(item);
      }
    }catch(error){if(current())entries.replaceChildren(element("p",error.message));}
  }
  await load();
}

function openCandidateComparison(run, trigger) {
  const ticket=++dialogTicket, selection=runSelection;
  const body=element("div");
  body.append(element("p","Compare this run with one to seven other same-project run IDs. Protected evaluator contracts must match. A decision is advice only; it cannot accept, merge or delete a candidate."));
  const field=(parent,label,tag="input")=>{const wrap=element("label",label);const input=element(tag);wrap.append(input);parent.append(wrap);return input;};
  const ids=field(body,"Alternative run IDs (one per line)","textarea");ids.rows=3;
  const excluded=field(body,"Exclude candidate run IDs from this decision (optional)","textarea");excluded.rows=2;
  const method=field(body,"Decision method","select");
  for(const [value,label] of [["evidence-only","Protected evidence only"],["preference","Plurality preference"],["majority","More than half of contributing sources"],["ranked","Ranked preference"],["distinguishing-checks","Separately executed distinguishing checks"]]) {const option=element("option",label);option.value=value;method.append(option);}
  const advanced=element("fieldset");advanced.append(element("legend","Preference sources"),element("p","Use declared preferences or exact reviewed report activations. Matching effective preferences do not create extra independent evidence."));
  const mode=field(advanced,"Ballot source","select");
  for(const [value,label] of [["declared","Operator-declared"],["reports","Reviewed report jobs"]]){const option=element("option",label);option.value=value;mode.append(option);}
  const required=field(advanced,"Required voter IDs (space separated)");
  const veto=field(advanced,"Veto voter IDs (subset of required voters)");
  const minimum=field(advanced,"Minimum distinct cited preference sources");minimum.type="number";minimum.min=1;minimum.max=32;minimum.value=1;
  const sensitivity = element("input");
  sensitivity.type = "checkbox";
  const checkSources = element("label");
  checkSources.append(sensitivity, " Check whether removing one source changes the result");
  advanced.append(checkSources);
  function checkOption(parent, text) {
    const label = element("label");
    const check = element("input");
    check.type = "checkbox";
    label.append(check," "+text);
    parent.append(label);
    return check;
  }
  method.dataset.decisionMethod = "";
  mode.dataset.ballotMode = "";
  const support = field(advanced,"Minimum sources ranking the winner first (optional)");
  support.type = "number"; support.min = 1; support.max = 32;
  const lead = field(advanced,"Minimum winning margin (optional)");
  lead.dataset.margin = "";
  lead.type = "number"; lead.min = 1; lead.max = 256;
  const stable = checkOption(advanced,"Abstain if removing one source changes the winner");
  const consensus = checkOption(advanced,"Require agreement from all voters");
  const ballots=element("div");advanced.append(ballots);
  const rows=[];
  function addBallot(){
    if(rows.length>=32)return;
    const row=element("fieldset");row.append(element("legend","Ballot"));
    const item={voter:field(row,"Voter ID"),source:field(row,"Cited source SHA-256"),origins:field(row,"Shared upstream digests (optional, one per line)","textarea"),ranking:field(row,"Ranked run IDs (best first)","textarea"),veto:field(row,"Vetoed run IDs","textarea")};
    rows.push(item);row.append(button("Remove ballot",()=>{rows.splice(rows.indexOf(item),1);row.remove();}));ballots.append(row);
  }
  const add=button("Add ballot",addBallot);advanced.append(add);
  const reportFields=element("div");const reportRefs=field(reportFields,"Reviewed source run and job (RUN JOB, one per line)","textarea");
  const specialists = field(reportFields,"Required specialists (voter ID and exact role label, one per line)","textarea");
  const paired = checkOption(reportFields,"Check each voter again with the candidates in reverse order");
  const reverseRefs = field(reportFields,"Reverse-order run and job (RUN JOB, one per line)","textarea");
  const reverseInput = field(reportFields,"Reverse-order ballot instruction","textarea");
  reverseInput.readOnly = true;
  const prepareReverse = button("Prepare reversed ballot input", async () => {
    try {
      const data = await api("candidate-ballot-input",{id:run,alternatives:split(ids),reverse:true});
      if (current()) reverseInput.value = data.instruction;
    } catch (error) { if (current()) reverseInput.value = error.message; }
  });
  reportFields.append(prepareReverse);
  paired.onchange = () => {
    reverseRefs.parentElement.hidden = reverseInput.parentElement.hidden = prepareReverse.hidden = !paired.checked;
  };
  paired.onchange();
  const ballotInstruction=field(reportFields,"Exact metadata-only ballot instruction","textarea");ballotInstruction.readOnly=true;ballotInstruction.rows=5;
  reportFields.append(button("Prepare pinned ballot input",async()=>{
    try{const data=await api("candidate-ballot-input",{id:run,alternatives:split(ids)});if(current())ballotInstruction.value=data.instruction;}
    catch(error){if(current())ballotInstruction.value=error.message;}
  }),element("p","Paste the exact instruction into separately approved isolated report jobs with role-only context and one attempt each. Review the resulting JSON before citing the run and job. No votes are automatically generated."));
  advanced.append(reportFields);const syncMode=()=>{reportFields.hidden=mode.value!=="reports";ballots.hidden=mode.value==="reports";add.hidden=mode.value==="reports";};mode.onchange=syncMode;syncMode();advanced.hidden=true;body.append(advanced);
  const investigations=field(body,"Investigation run IDs (same exact trees, separately pinned checks)","textarea");investigations.rows=3;investigations.parentElement.hidden=true;
  const factRules = field(body,"Required facts (fact ID, check digest and 1–4 fresh runs per tree, one per line, up to 8 runs total)","textarea");
  factRules.parentElement.hidden = true;
  const assessment = field(body,"Compare with saved parent preference","select");
  assessment.append(new Option("Do not compare",""),new Option("Require agreement","require-agreement"),
    new Option("Use checks if they disagree","use-checks"));
  assessment.parentElement.hidden = true;
  method.onchange = () => {
    advanced.hidden = ["evidence-only","distinguishing-checks"].includes(method.value);
    factRules.parentElement.hidden = assessment.parentElement.hidden = investigations.parentElement.hidden = method.value !== "distinguishing-checks";
  };
  const parent=field(body,"Parent decision digest (optional, same ordered candidate pool)");
  const result=element("section");const current=()=>inspectIsCurrent(run,selection,ticket);const split=input=>input.value.trim().split(/\s+/).filter(Boolean);
  function reuseRules(policy) {
    // Copy decision requirements only. Every witness and candidate must be selected again.
    method.value=policy.method;
    mode.value=policy.report_ballots ? "reports" : "declared";
    required.value=(policy.required_voters||[]).join(" ");
    veto.value=(policy.veto_voters||[]).join(" ");
    minimum.value=policy.minimum_sources ?? 1;
    sensitivity.checked=Boolean(policy.diagnostics);
    support.value=policy.safeguards?.minimum_first_choices ?? "";
    lead.value=policy.safeguards?.minimum_lead ?? "";
    stable.checked=Boolean(policy.safeguards?.require_stability);
    consensus.checked=Boolean(policy.safeguards?.require_consensus);
    paired.checked=Boolean(policy.reverse_ballots);
    specialists.value=Object.entries(policy.specialists||{}).map(([id,role])=>id+" "+role).join("\n");
    factRules.value=(policy.required_facts||[]).map(f=>[f.id,f.check,f.minimum_runs].join(" ")).join("\n");
    assessment.value=policy.escalation || "";
    for(const input of [ids,excluded,parent,investigations,reportRefs,reverseRefs,reverseInput,ballotInstruction]) input.value="";
    rows.length=0;
    ballots.replaceChildren();
    method.onchange();
    syncMode();
    paired.onchange();
    result.replaceChildren(element("p","Rules copied. Choose the candidate runs and supply new evidence before previewing."));
    ids.focus();
  }
  function show(data,args){
    const outcome=data.outcome, comparison=data.comparison;
    result.replaceChildren(element("h3",outcome.reason),element("p",data.current===false?"Historical decision; no longer current.":"Advice only; human review is still required."),facts([
      ["Decision digest",data.id],["Saved",data.saved?"Yes":null],["Parent",data.parent],["Distinct eligible trees",comparison.distinct_eligible_trees],
      ["Parent comparison",outcome.parent_assessment?.coverage],
      ["Parent choice passed",outcome.parent_assessment ? String(outcome.parent_assessment.selected_success ?? "Unknown") : null],
      ["Any tree passed",outcome.parent_assessment ? String(outcome.parent_assessment.oracle_success ?? "Unknown") : null],
      ["Recommended tree",outcome.selected_tree||"Abstain"],["Recommended run IDs",outcome.selected_runs.join("\n")],
      ["Distinct contributing sources",outcome.distinct_contributing_sources],["Missing required voters",outcome.missing_voters.join(", ")],
      ["Conflicting sources",outcome.conflicting_sources.join("\n")],["Vetoed trees",outcome.vetoed_trees.join("\n")],
      ["Reviewed report sources",outcome.report_sources?.map(item=>item.voter+" · "+item.run+" / "+item.job+" / "+item.attempt).join("\n")],
      ["Tree scores",Object.entries(outcome.scores).map(([key,value])=>key+": "+value).join("\n")]
    ]));
    if (outcome.audit) {
      const audit = outcome.audit;
      for (const specialist of audit.specialists || []) {
        const source = outcome.report_sources.find(item => item.voter === specialist.voter);
        result.append(facts([["Required specialist",specialist.voter+" · "+specialist.role],
          ["Role match",specialist.state], ["Recorded role",source?.role], ["Rubric digest",source?.rubric_sha256]]));
      }
      result.append(element("h4","Decision safeguards"),facts([
        ["First-choice sources",audit.first_choice_sources], ["Eligible trees",audit.protected_eligible_trees], ["Leading tree before safeguards",audit.provisional_tree],
        ["Held-out result",audit.selected_success], ["Winning margin",audit.margin], ["Reasons to abstain",audit.holds.join(", ")],
        ["Voters grouped by source",audit.source_groups.map(group=>group.voters.join(", ")+" · "+group.source).join("\n")],
        ["Dissent",audit.dissent.map(item=>[item.voter,item.kind,item.tree].filter(Boolean).join(" · ")).join("\n")],
        ["Order checks",audit.order_checks.map(item=>item.voter+" · "+item.state).join("\n")]
      ]));
    }
    if (outcome.diagnostics) {
      const audit = outcome.diagnostics;
      const changed = audit.leave_one_source_out.filter(item => item.changes_selection);
      const panel = element("details");
      panel.append(element("summary", "Source sensitivity (" + changed.length + " of " +
        audit.source_groups.length + " removals changed the selection)"));
      panel.append(element("p", "The same voter and veto rules apply to each recalculation. " +
        "Voters could see candidate identities. Matching votes alone cannot establish independence."));
      panel.append(element("p", audit.reversed_ballot_order_changes_selection ?
        "Reversing the ballots changed the selection." : "Reversing the ballots kept the same selection."));
      for (const item of audit.leave_one_source_out) {
        panel.append(facts([["Omitted voters", item.voters.join(", ")],
          ["Selected tree", item.selected_tree || "None"], ["Reason", item.reason.replaceAll("-", " ")]]));
      }
      result.append(panel);
    }
    if(outcome.distinguishing_matrix){
      for (const slot of outcome.distinguishing_matrix.filter(item => item.fact)) {
        result.append(facts([["Required fact",slot.fact.id],["Tree",slot.tree],["Check",slot.check],
          ["Fresh runs",slot.fact.runs.length+" of "+slot.fact.minimum_runs+" required"],
          ["Coverage",slot.fact.covered?"Complete":"Incomplete"],["Observed result",slot.state]]));
      }
      for (const request of outcome.evidence_requests || []) {
        result.append(element("p","Separate approval needed for "+request.additional_runs+" additional run(s) of "+request.fact+" on "+request.tree+"."));
      }
      result.append(element("h4","Distinguishing check evidence"),element("p","Separate protected check executions; not a new approval or a claim of universal correctness."));
      for(const slot of outcome.distinguishing_matrix)result.append(facts([["Exact tree",slot.tree],["Check",slot.check],["State",slot.state],["Fresh receipts",slot.observations.map(item=>item.disposition+" · "+item.run+" / "+item.job+" / "+item.receipt).join("\n")],["Contradictory retained receipts",slot.conflicting_observations?.map(item=>item.disposition+" · "+item.run+" / "+item.job+" / "+item.receipt).join("\n")]]));
    }
    for(const conflict of comparison.protected_conflicts||[]) {
      result.append(element("h4","Conflicting protected checks"),facts([
        ["Disputed tree",conflict.tree],["Check identity",conflict.check],
        ["Verified receipts",conflict.observations.map(item=>item.disposition+" · "+item.run+" / "+item.job+" / "+item.attempt+" / "+item.receipt).join("\n")]
      ]));
    }
    for(const candidate of comparison.candidates) {
      const item=element("section",null,"candidate-item");item.append(element("strong",candidate.run),facts([
        ["Eligibility",candidate.eligible?"Eligible":"Ineligible"],["Excluded in this decision",outcome.request.excluded.includes(candidate.run)?"Yes":null],["Tree",candidate.candidate?.target],
        ["Criteria",Object.entries(candidate.criteria).map(([key,value])=>key+": "+value).join("\n")],
        ["Review",candidate.human_verdict||"No human verdict"],["Issues",candidate.issues.join("\n")]]));result.append(item);
    }
    if(!args) result.append(button("Reuse rules and clear evidence",()=>reuseRules(outcome.request)));
    if(args){const status=element("p");status.setAttribute("role","status");const save=button("Save exact decision preview",async()=>{
      if(!current()||!controlsReady())return;save.disabled=true;
      try{const saved=await api("candidate-decision",{...args,approval:data.id});if(current())show(saved);}
      catch(error){if(current()){setText(status,error.message);save.disabled=false;}}
    });result.append(element("p","Save records this exact preview, not subsequent edits to the form."),save,status);}
  }
  const compare=button("Verify and preview decision",async()=>{
    compare.disabled=true;result.replaceChildren(element("p","Revalidating recorded evidence…"));
    try {
      const policy={method:method.value,excluded:split(excluded)};
      if (method.value === "distinguishing-checks") {
        policy.investigations = split(investigations);
        if (factRules.value.trim()) policy.required_facts = factRules.value.trim().split(/\r?\n/).map(line => {
          const parts = line.trim().split(/\s+/);
          if (parts.length !== 3) throw Error("Enter a fact ID, check digest and minimum run count per line");
          return {id:parts[0],check:parts[1],minimum_runs:Number(parts[2])};
        });
        if (assessment.value) Object.assign(policy,{assess_parent:true, escalation:assessment.value});
      }
      else if(method.value!=="evidence-only"){
        if (sensitivity.checked) policy.diagnostics = true;
        Object.assign(policy,{required_voters:split(required),veto_voters:split(veto),minimum_sources:Number(minimum.value)});
        if (support.value || lead.value || stable.checked || consensus.checked) {
          policy.safeguards = {minimum_lead:Number(lead.value || 1), require_stability:stable.checked, require_consensus:consensus.checked};
          if (support.value) policy.safeguards.minimum_first_choices = Number(support.value);
        }
        if (mode.value === "reports") {
          const refs = input => input.value.split(/\r?\n/).filter(line=>line.trim()).map(line=>{
            const parts = line.trim().split(/\s+/);
            if (parts.length !== 2) throw Error("Enter RUN JOB for each reviewed report ballot");
            return {run:parts[0],job:parts[1]};
          });
          policy.report_ballots = refs(reportRefs);
          if (specialists.value.trim()) {
            const roles = specialists.value.trim().split(/\r?\n/).map(line => {
              const match = line.trim().match(/^(\S+)\s+(.+)$/);
              if (!match) throw Error("Enter a voter ID and expected role label on each line");
              return match.slice(1);
            });
            policy.specialists = Object.fromEntries(roles);
            if (Object.keys(policy.specialists).length !== roles.length) throw Error("Use distinct specialist voter IDs");
          }
          if (paired.checked) policy.reverse_ballots = refs(reverseRefs);
        }
        else policy.ballots=rows.map(row=>({voter:row.voter.value.trim(),source:row.source.value.trim(),...(row.origins.value.trim()?{origins:split(row.origins)}:{}),ranking:split(row.ranking),veto:split(row.veto)}));
      }
      const args={id:run,alternatives:split(ids),policy,...(parent.value.trim()?{parent:parent.value.trim()}:{})};
      const data=await api("candidate-decision",args);if(current())show(data,args);
    }catch(error){if(current())result.replaceChildren(element("p",error.message));}
    finally{compare.disabled=false;}
  });body.append(compare);
  const loadId=field(body,"Saved decision digest");const load=button("Reopen saved decision",async()=>{
    load.disabled=true;try{const data=await api("candidate-decision-load",{id:run,decision:loadId.value.trim()});if(current())show(data);}
    catch(error){if(current())result.replaceChildren(element("p",error.message));}finally{load.disabled=false;}
  });body.append(load,result);openDialog("Compare candidates",body,trigger);
}

async function openCandidateLifecycle(run, trigger) {
  const ticket=++dialogTicket, selection=runSelection;
  const current=()=>inspectIsCurrent(run,selection,ticket);
  const writable=()=>current()&&controlsReady()&&!state.catchingUp&&state.replay===null;
  openDialog("Candidate checkpoints",element("p","Verifying candidate history…"),trigger);
  async function load() {
    try {
      const view=await api("candidate-history",{id:run});if(!current())return;
      const body=element("div"), result=element("section");
      body.append(element("p","Capture, prune or restore availability of this verified candidate. Pruning does not delete original run evidence or reset resource use."),facts([
        ["Current checkpoint",view.head||"Not captured"],["Available",view.available?"Yes":"No"],["Evidence current",view.current?"Yes":"No"],
      ]));
      if(view.fallback) {
        const recovery=view.fallback;
        body.append(element("h3","Recovery after a failed check"),facts([
          ["Decision",recovery.state],["Reason",recovery.reason],["Retained tree",recovery.target],
          ["Checkpoint",recovery.checkpoint?.checkpoint],["Failed receipts",recovery.counterexamples?.map(item=>item.receipt).join(", ")]
        ]),element("p","The failed run stays intact. Review a new plan and run fresh checks before delivery."));
      }
      for(const entry of view.checkpoints){
        const item=element("section",null,"candidate-item");item.append(element("strong",entry.sequence+" · "+entry.action),facts([
          ["Checkpoint",entry.id],["State",entry.state],["Tree",entry.snapshot.candidate.target],["Handoff",entry.snapshot.handoff],
          ["Charged attempts",entry.snapshot.execution?.charged_attempts ?? "Unrecorded"],
          ["Reported session openings",entry.snapshot.execution?.reported_openings ?? "Unrecorded"],
          ["Protected evidence",Object.keys(entry.snapshot.execution?.checks || {}).join(", ") || "See handoff"]
        ]));body.append(item);
      }
      const latest=view.checkpoints.at(-1);
      const action=!latest?"capture":latest.state==="active"?"prune":"restore";
      const request={id:run,action,...(latest?{parent:latest.id}:{})};
      body.append(button("Preview "+action,async()=>{
        if(!writable())return;
        result.replaceChildren(element("p","Checking exact checkpoint…"));
        try {
          const preview=await api("candidate-checkpoint",request);if(!current())return;
          const status=element("p");status.setAttribute("role","status");
          const confirm=button("Confirm "+action,async()=>{
            if(!writable())return;confirm.disabled=true;
            try{await api("candidate-checkpoint",{...request,approval:preview.id});if(current())await load();}
            catch(error){if(current()){setText(status,error.message);confirm.disabled=false;}}
          },null,"primary");
          result.replaceChildren(facts([["Exact preview",preview.id],["Tree",preview.snapshot.candidate.target],["New state",preview.state]]),confirm,status);
        }catch(error){if(current())result.replaceChildren(element("p",error.message));}
      }));
      if(view.available){
        body.append(button("Preview reviewed Git fork",async()=>{
          try{
            const preview=await api("candidate-fork-preview",{id:run,checkpoint:view.head});if(!current())return;
            result.replaceChildren(element("p","From the Apollo checkout, replace PROJECT with the selected project path and export this exact bundle. Import into a separate repository with the base commit; this does not create a new run or transfer grants."),facts([
              ["Fork preview",preview.id],["Base",preview.prerequisite],["Ref",preview.ref]
            ]),element("pre",`python -I orchestrate.py run ${run} --project "PROJECT" --candidate-fork ${view.head} --fork-approve ${preview.id} > candidate.bundle`));
          }catch(error){if(current())result.replaceChildren(element("p",error.message));}
        }));
        body.append(button("Preview exact candidate recheck",async()=>{
          try{
            const checkpoints=[{run,checkpoint:view.head}];
            const preview=await api("candidate-merge",{id:run,checkpoints,recheck:true});if(!current())return;
            result.replaceChildren(element("p","Reconstruct this exact tree without a model. Keep all original protected criteria and run their checks again; add separately pinned distinguishing checks. Approve the new plan separately."),facts([["Recheck preview",preview.id],["Tree",preview.target],["Executable text edit",preview.edit.blocked||"Within existing limits"]]));
            if(!preview.edit.blocked)result.append(element("pre",JSON.stringify({kind:"edit",paths:preview.edit.write_paths,write_paths:preview.edit.write_paths,new_paths:preview.edit.new_paths,merge:{checkpoints,recheck:true,approval:preview.id}},null,2)));
          }catch(error){if(current())result.replaceChildren(element("p",error.message));}
        }));
        const label=element("label","Other active candidate checkpoints (run ID and checkpoint ID per line)");
        const refs=element("textarea");refs.rows=3;label.append(refs);body.append(label);
        body.append(button("Preview compatible merge",async()=>{
          result.replaceChildren(element("p","Checking parent evidence and disjoint edit paths…"));
          try{
            const lines=refs.value.trim().split(/\n/).filter(line=>line.trim()).map(line=>line.trim().split(/\s+/));
            if(lines.some(parts=>parts.length!==2))throw Error("Use one run ID and one checkpoint ID per line.");
            const checkpoints=[{run,checkpoint:view.head},...lines.map(([run,checkpoint])=>({run,checkpoint}))];
            const preview=await api("candidate-merge",{id:run,checkpoints});if(!current())return;
            result.replaceChildren(element("p","Unverified combined tree. A fresh exact plan, protected evaluator and human review are required before export."),facts([
              ["Merge preview",preview.id],["Target tree",preview.target],["Paths",preview.paths.join("\n")],
              ["Executable text edit",preview.edit.blocked||"Within existing limits"],["Protected evaluator",preview.evaluator]
            ]));
            if(!preview.edit.blocked){
              result.append(element("p","Use this job fragment in a fresh execution specification with an eligible edit seat and the same protected candidate checks. Review and approve that full plan separately."),element("pre",JSON.stringify({kind:"edit",paths:preview.edit.write_paths,write_paths:preview.edit.write_paths,new_paths:preview.edit.new_paths,merge:{checkpoints,approval:preview.id}},null,2)));
            }
          }catch(error){if(current())result.replaceChildren(element("p",error.message));}
        }));
      }
      const recoveryLabel=element("label","Retained alternatives (one run and checkpoint ID per line, or leave blank to find matching checkpoints)");
      const recoveryRefs=element("textarea");recoveryRefs.rows=3;recoveryLabel.append(recoveryRefs);body.append(recoveryLabel);
      const decisionLabel = element("label","Saved decision ID for multiple eligible trees (optional)");
      const decisionId = element("input");
      decisionLabel.append(decisionId);
      body.append(decisionLabel);
      body.append(button("Preview retained candidate recovery",async()=>{
        result.replaceChildren(element("p","Checking counterexample and retained alternatives…"));
        try{
          const lines=recoveryRefs.value.trim().split(/\n/).filter(line=>line.trim()).map(line=>line.trim().split(/\s+/));
          if(lines.some(parts=>parts.length!==2))throw Error("Use one run ID and one checkpoint ID per line.");
          const checkpoints=lines.map(([run,checkpoint])=>({run,checkpoint}));
          const request = {checkpoints,recheck:true,rollback_from:run};
          if (decisionId.value.trim()) request.recovery_decision = decisionId.value.trim();
          if (!checkpoints.length && request.recovery_decision) throw Error("List the exact ordered checkpoints for a saved decision.");
          const preview=checkpoints.length ? await api("candidate-merge",{id:run,...request}) :
            (await api("action-proposal",{id:run,kind:"rollback",options:{}})).preview;
          if(!current())return;
          request.checkpoints=preview.recovery.checkpoints;
          result.replaceChildren(element("p","Recovery reconstructs the selected eligible tree in a fresh plan. It does not rewrite this run, restore a native session, or revert the working repository."),facts([["Recovery preview",preview.id],["Failed tree",preview.recovery.failed_tree],["Selected tree",preview.target],["Failed check receipts",preview.recovery.counterexamples.map(item=>item.receipt).join("\n")],["Executable text edit",preview.edit.blocked||"Within existing limits"]]));
          if(!preview.edit.blocked)result.append(element("pre",JSON.stringify({kind:"edit",paths:preview.edit.write_paths,write_paths:preview.edit.write_paths,new_paths:preview.edit.new_paths,merge:{...request,approval:preview.id}},null,2)));
        }catch(error){if(current())result.replaceChildren(element("p",error.message));}
      }));
      body.append(result);replaceDialog("Candidate checkpoints",body);
    }catch(error){if(current())replaceDialog("Candidate checkpoints",element("p",error.message));}
  }
  await load();
}

function contextLookup(run, job, current) {
  const form = element("form");
  form.className = "context-lookup";
  const label = element("label", "Find text in approved inputs");
  const input = element("input");
  input.type = "search";
  input.maxLength = 128;
  input.required = true;
  label.append(input);
  const submit = element("button", "Search");
  submit.type = "submit";
  const output = element("div");
  output.setAttribute("role", "status");
  form.append(label, submit, button("Search saved citations", () => citations(), "saved-citations"), output);
  async function citations(after = null, viewId = null) {
    if (!input.reportValidity()) return;
    const serial = ++request;
    output.textContent = "Checking saved evidence...";
    try {
      if (!viewId) {
        const page = await api("memory-list", {id: run, job, ...(after ? {after} : {})});
        if (!current() || serial !== request) return;
        output.replaceChildren(element("p", page.records.length ? "Choose a saved view." : "No saved views for this task."));
        for (const record of page.records) {
          const choice = button(record.id.slice(0, 12) + " (" + record.status.replaceAll("-", " ") + ")",
            () => citations(null, record.id), "citation-view");
          choice.title = record.id;
          choice.disabled = record.status !== "current";
          output.append(choice);
        }
        if (page.next_after) output.append(button("More views", () => citations(page.next_after)));
        return;
      }
      const result = await api("memory-search", {id: run, job, view_id: viewId, query: input.value, include_related:true});
      if (!current() || serial !== request) return;
      output.replaceChildren(element("p", result.matches.length ? "Cited lines selected by the operator." : "No match in cited lines."));
      for (const match of result.matches) {
        const source = match.file || match.holder || "Handoff";
        const details = element("details");
        details.append(element("summary", "Claim references"), facts([["Claim", match.claim],
          ["Alternative to", match.alternative_to], ["Alternatives", match.alternatives.join("\n")],
          ["Opposes", match.opposes.join("\n")], ["Opposed by", match.opposed_by.join("\n")]]));
        output.append(element("strong", match.kind + " from " + source + ", line " + match.evidence.line),
          element("pre", match.text + (match.truncated ? " [excerpt]" : "")), details);
      }
      if (result.related?.length) {
        const related = element("details");
        related.append(element("summary","Alternative and opposing claims (" + result.related.length + ")"));
        for (const entry of result.related) {
          const source = entry.file || entry.holder || "Handoff";
          related.append(element("strong",entry.kind + " from " + source + ", line " + entry.evidence.line),
            element("pre", entry.text + (entry.truncated ? " [excerpt]" : "")), facts([["Claim",entry.claim]]));
        }
        if (result.omitted_related) related.append(element("p",result.omitted_related + " more references omitted."));
        output.append(related);
      }
      if (result.omitted_matches) output.append(element("p", result.omitted_matches + " more matches omitted."));
      output.append(facts([["Saved view", viewId], ["Checkpoint", result.checkpoint]]));
    } catch (error) {
      if (current() && serial === request) output.textContent = error.message;
    }
  }
  let request = 0;
  input.oninput = () => {
    request++;
    output.replaceChildren();
  };
  form.onsubmit = async event => {
    event.preventDefault();
    const serial = ++request;
    output.replaceChildren(element("p", "Checking source and handoffs…"));
    try {
      const view = await api("context-map", {id: run, job, query: input.value});
      if (!current() || serial !== request) return;
      const count = view.matches_returned;
      output.replaceChildren(element("p", count + (count === 1 ? " match" : " matches") +
        (view.retrieval_coverage.status === "partial" ? " in a partial search" : " in approved inputs")));
      if (view.evidence_lookup?.status === "insufficient-coverage") {
        output.append(element("p", "Some inputs were unavailable or shortened. The missing text may still appear in the original report."));
      }
      for (const call of view.repository?.lookup?.calls || []) {
        const hint = call.inferred_definition;
        if (hint) output.append(element("p",call.source + ":" + call.line + " · " + call.callee +
          " may refer to " + hint.path + ":" + hint.line + " (static import match)"));
      }
      for (const entry of [...view.source, ...view.handoffs]) {
        const name = entry.path || entry.job + " from " + entry.holder;
        if (entry.status && entry.status !== "verified-retained") {
          output.append(element("p", name + " — " + entry.status.replaceAll("-", " ")));
        }
        if (!entry.matches.length) continue;
        output.append(element("strong", name));
        for (const match of entry.matches) {
          output.append(element("pre", "Line " + match.redacted_view_line + "  " + match.text +
            (match.truncated ? " [excerpt]" : "")));
        }
      }
      output.append(facts([["Source revision", view.manifest.source_revision],
        ["Excluded ordering dependencies", view.retrieval_coverage.excluded_order_only],
        ["Checkpoint", view.checkpoint]]));
    } catch (error) {
      if (current() && serial === request) output.replaceChildren(element("p", error.message));
    }
  };
  return form;
}

function taskInputs(node, run, current) {
  const item = element("li");
  const scope = node.scope;
  const details = element("details");
  details.append(element("summary", node.job + " (" + node.seat + ") — " + (node.state || "unknown")));
  details.append(facts([
    ["Task", node.kind], ["Source files", node.source_files], ["Write paths", scope.writes],
    ["Approved inputs", scope.context.map(name => name.replaceAll("_", " ")).join(", ")],
    ["Check", scope.tool], ["Native CSV check", scope.native_csv ? "One approved input" : null],
    ["Candidate check", scope.candidate ? "Yes" : null], ["Independent acceptance", scope.protected ? "Yes" : null],
    ["Request from", scope.request_from], ["Maximum requests", scope.max_requests], ["Replies needed", scope.quorum],
    ["Observes", scope.observer_subjects.join(", ")], ["Decision sources", scope.adaptive_sources.join(", ")]
  ]));
  if (node.exposure) {
    const exposure = node.exposure;
    details.append(facts([["Observed tasks",exposure.jobs.join(", ")],
      ["Lifecycle events delivered",exposure.events + " of " + exposure.total], ["Delivery event",exposure.event]]));
  }
  if (node.intervention) {
    const action = node.intervention;
    const result = action.dispatch ? "Dispatched" : action.selected ? "Selected, dispatch unconfirmed" : "Held";
    details.append(element("h4","Conditional task"), facts([
      ["Decision",result], ["Decision evidence",action.sources.join("\n")],
      ["Trigger",action.trigger.events.join(", ")], ["Minimum matches",action.trigger.minimum],
      ["Vetoed by",action.vetoed.join(", ")], ["Council",action.council?.reason.replaceAll("-"," ")],
      ["Usage threshold",action.resource?.policy.minimum], ["Measured usage",action.resource?.value],
      ["Dispatch event",action.dispatch], ["Settlement event",action.terminal], ["Elapsed (ms)",action.elapsed_ms],
      ["Reported cost (USD)",action.usage?.reported_cost_usd], ["Record coverage",action.coverage]
    ]));
  }
  if (node.series) {
    const stage = node.series;
    const reason = {"awaiting-reset":"Waiting for a lower measurement", "repeated-report":"Previous reports matched",
      "unknown-progress":"No valid milestone report", "reported-regression":"A previously reported milestone is missing",
      "no-new-milestone":"No new milestone reported", "all-milestones-reported":"All milestones reported. Verification still required.",
      cooldown:"Skipping the configured number of stages", "resource-increase":"Measured usage increased",
      "prior-failure":"Earlier stage failed", "activation-limit":"Shared limit reached",
      eligible:stage.selected ? "Stage admitted" : "Conditions not met"};
    details.append(facts([["Stage",stage.position],["Earlier starts",stage.used],["Shared limit",stage.limit],
      ["Decision",reason[stage.reason]], ["Decision event",stage.event], ["Matching jobs",stage.matched.join(", ")]]));
  }
  if (state.run?.plan.preservation?.jobs.includes(node.job)) {
    const output = element("div");
    details.append(button("Check saved references", async trigger => {
      trigger.disabled = true;
      try {
        const status = await api("preservation-status", {id:run, job:node.job});
        if (!current()) return;
        output.replaceChildren(facts([["Checkpoints used across plans",status.used], ["From earlier plans",status.inherited], ["Retired for this task",status.retired], ["Remaining",status.remaining],
          ["Missing checkpoint",status.settled_without_checkpoint.length ? status.missing_reason : null]]));
        for (const entry of status.checkpoints) {
          const result = element("p");
          result.setAttribute("role","status");
          const verify = button("Verify saved references", async control => {
            control.disabled = true;
            try {
              const proof = await api("preservation-verify", {id:run,job:node.job,checkpoint:entry.id});
              if (current() && proof.id === entry.id && proof.state === "references-verified")
                result.textContent = "References verified through event " + proof.captured_through + ".";
            } catch (error) { if (current()) result.textContent = error.message; }
            finally { control.disabled = false; }
          }, "verify-checkpoint");
          output.append(facts([["Attempt",entry.attempt], ["Through event",entry.through], ["State",entry.state],
            ["Source revision",entry.source_revision], ["Trigger",entry.trigger],
            ["Verified prompt bytes",entry.prompt_bytes], ["Context pressure",entry.pressure]]), verify, result);
        }
      } catch (error) { if (current()) output.textContent = error.message; }
      finally { trigger.disabled = false; }
    }, "checkpoint-status"), output);
  }
  if (scope.lookup) details.append(contextLookup(run, node.job, current));
  item.append(details);
  return item;
}

async function openExecutionGraph(run,trigger){
  const ticket=++dialogTicket,selection=runSelection;
  const current=()=>inspectIsCurrent(run,selection,ticket);
  openDialog("Job and evidence graph",element("p","Replaying bounded journal metadata…"),trigger);
  try{
    const data=await api("collective",{id:run});if(!current())return;
    const view=data.execution,body=element("div");
    body.append(element("p","Expand a task to check its approved inputs. Observed exchanges below show what Apollo recorded."),facts([["Journal cursor",view.through],["Planned coverage",view.planned.coverage],["Observed coverage",view.observed.coverage]]));
    if (view.sessions) {
      const panel = element("details");
      panel.append(element("summary","Reported sessions · "+view.sessions.coverage+" journal coverage"),
        element("p","Counts cover report dispatches. Nested groups overlap. Reuse counts every dispatch sharing a reference in this run. Distinct references cannot establish isolation or concurrency."));
      for (const [key, record] of [["Whole run",view.sessions.run],...Object.entries(view.sessions.groups)]) {
        panel.append(element("p", key+" · "+record.dispatches+" dispatches · "+record.distinct+
          " distinct references · "+record.unknown+" unknown · "+record.repeated_in_run+" with reuse"));
      }
      body.append(panel);
    }
    if (view.views) {
      const label = element("label","Show relationships ");
      const select = element("select");
      const list = element("ul");
      const coverage = element("p");
      const layers = new Map();
      for (const [prefix, group] of [["Planned",view.views],["Recorded",view.recorded_views || {}]]) {
        const options = element("optgroup");
        options.label = prefix;
        for (const [key, layer] of Object.entries(group)) {
          const id = prefix + "-" + key;
          layers.set(id, layer);
          options.append(new Option(prefix + " · " + key, id));
        }
        select.append(options);
      }
      select.onchange = () => {
        const layer = layers.get(select.value);
        coverage.textContent = layer.edges.length + " of " + layer.total + " relationships · " + layer.coverage;
        list.replaceChildren(...layer.edges.map(edge => element("li",edge.source+" → "+edge.target+" ("+edge.relation+")" +
          (edge.event ? " · Event " + edge.cursor + " · " + edge.event : ""))));
      };
      select.onchange();
      label.append(select);
      body.append(label,coverage,list);
    }
    const series = state.run?.plan.series;
    if (series) body.append(facts([["Stage order",series.jobs.join(" → ")],["Peer fallback",series.first_success ? "Stop at first passing report" : "Stop on failure"],["Maximum starts",series.max_activations],
      ["Progress milestones",series.milestones?.join(", ")],
      ["Stop on identical reports",series.stop_on_repeat ? "Yes" : null], ["Reset below",series.rearm_below],
      ["Cooldown (stages)",series.cooldown_stages], ["Stop on rising usage",series.stop_on_increase ? "Yes" : null]]));
    const jobs = element("ul", null, "task-inputs");
    for (const node of view.nodes) jobs.append(taskInputs(node, run, current));
    body.append(element("h4","Jobs"),jobs,element("h4",`Ordering and disclosure (${view.planned.edges.length} of ${view.planned.total})`));
    const edges = element("ul");
    for (const edge of view.planned.edges) {
      const ordering = {"optional-quorum": "optional reply", "settled-metadata": "wait for outcome",
        "required-pass": "must pass"}[edge.ordering];
      const disclosure = edge.disclosure === "order-only" ? "no content" : edge.route?.kind || "approved content";
      edges.append(element("li", edge.source + " → " + edge.target + " (" + ordering + ", " + disclosure + ")"));
    }
    if (edges.children.length) body.append(edges);
    else body.append(element("p", "No task dependencies."));
    body.append(element("h4",`Observed exchanges (${view.observed.exchanges.length} of ${view.observed.exchange_total})`));
    for(const entry of view.observed.exchanges)body.append(facts([["Route",`${entry.origin.job} → ${entry.recipient.job}`],["Kind",entry.kind],["Phase",entry.phase],["Event",entry.event],["Payload digest",entry.sha256],["Bytes",entry.bytes],["Truncated",entry.phase==="dispatched"?(entry.truncated?"Yes":"No"):null]]));
    const references=element("details");references.append(element("summary",`Output references (${view.observed.references.length} of ${view.observed.reference_total})`),element("pre",JSON.stringify(view.observed.references,null,2)));body.append(references);
    replaceDialog("Job and evidence graph",body);
  }catch(error){if(current())replaceDialog("Job and evidence graph",element("p",error.message));}
}

async function openObserverControl(run,seat,trigger,job=null){
  const ticket=++dialogTicket,selection=runSelection;
  const current=()=>inspectIsCurrent(run,selection,ticket);
  const title=job?"Cancel an observed optional slot":"Observer-linked retry";
  const action=job?"observer-cancel-slot":"observer-retry";
  const args={id:run,observer:seat,...(job?{job}:{})};
  openDialog(title,element("p","Checking scoped observation and approved policy…"),trigger);
  try{
    const view=await api(action,args);if(!current())return;
    const body=element("div"),status=element("p");status.setAttribute("role","status");
    body.append(element("p",job?"Request cancellation of this active optional attempt. Its charge remains and the required participation threshold still applies.":"Confirm one bounded retry within the approved scheduler and capacity limits."),facts([
      ["Observer",view.observer],["Subject",view.subject],[job?"Start event":"Failure event",view.observation],
      ["Attempt",view.action.attempt],
      ["Job",view.action.job],["Proposal",view.id],["Policy proposal",view.policy_proposal]
    ]));
    const confirm=button(job?"Confirm optional slot cancellation":"Confirm exact observed retry",async()=>{
      if(!current()||!controlsReady()||state.catchingUp||state.replay!==null)return;
      confirm.disabled=true;state.busy=true;
      try{
        const response=await api(action,{...args,approval:view.id});if(!current())return;
        if(response.control.outcome==="accepted"){$("inspect-dialog").close();notice(job?"Optional slot cancellation requested.":"Observer-linked retry accepted.");}
        else setText(status,response.control.reason||response.control.outcome);
      }catch(error){if(current()){setText(status,error.message);confirm.disabled=false;}}
      finally{state.busy=false;if(state.id===run&&runSelection===selection)await restartPoll();else render();}
    },null,"primary");body.append(confirm,status);replaceDialog(title,body);
  }catch(error){if(current())replaceDialog(title,element("p",error.message));}
}

async function openObserver(run, seat, trigger) {
  const ticket = ++dialogTicket;
  openDialog("Observer · " + seat, element("p","Reading recorded lifecycle metadata…"), trigger);
  async function load(after=0, through) {
    try {
      const result = await api("collective", {id:run, observer:seat, after, ...(through===undefined?{}:{through})});
      if(ticket!==dialogTicket)return;
      const body=element("div");
      body.append(element("p",result.status+" · Operator inspection sends no messages to observers."));
      const subscription = result.observer;
      const placement = result.placement;
      const runtime = placement.runtime;
      body.append(facts([["Mode",subscription.mode], ["When",subscription.cadence],
        ["Subjects",subscription.subjects.join(", ")], ["Allowed events",subscription.events.join(", ")],
        ["Observation channels", subscription.edge_ids?.join(", ") || "All incoming observation channels"],
        ["Conditional decisions",subscription.decisions ? "Selected or held" : "Excluded"],
        ["Events per page",subscription.limit],
        ["Audience",(subscription.controls?.audience==="isolated-observer"||placement.jobs.length)?"Operator and approved isolated observer jobs":"Operator only"],
        ["Actions",placement.actions.join(", ") || (subscription.mode==="advisory"?"Advice only":"Observe only")],
        ["Activation limit",subscription.controls?.max_activations ?? "Work contract"],
        ["Intervention limit",subscription.controls?.max_interventions ?? "Approved retry policy"],
        ["Configured harness",runtime.harness], ["Configured model",runtime.model], ["Reasoning effort",runtime.reasoning],
        ["Seat context",placement.context.join(", ") || "No optional inputs"]]));
      for (const job of placement.jobs) body.append(facts([["Observer job",job.job],["Watches",job.subjects.join(", ")],
        ["Trigger",job.trigger ? job.trigger.minimum+" matching · "+job.trigger.events.join(", ") : "After successful prerequisites"],
        ["Recent settlements",job.trigger?.event_window],["Resource condition",describeResourceGate(job.trigger?.resource_gate)],
        ["Timeout (seconds)",job.timeout_seconds], ["Council vote",job.council?"Requested":"None"]]));
      for (const event of result.activations) body.append(facts([["Observer job",event.job],["Activity",event.kind],
        ["Elapsed (ms)",event.elapsed_ms],["Metadata events delivered",event.exposure?.events]]));
      for (const vote of result.votes) body.append(facts([["Council recommendation",vote.recommendation],
        ["Proposal",vote.proposal],["Action",vote.job],["Decision",vote.selected?"Selected":"Held"],["Decision event",vote.event]]));
      for (const effect of result.effects) body.append(facts([["Operator-approved action",effect.action],
        ["Job",effect.job],["Observation",effect.observation],["Proposal",effect.proposal],["Approval event",effect.approval]]));
      const list=element("ul");
      for (const item of result.observations) {
        const decision = item.decision ? " · " + (item.decision.kind === "adaptive_gate" ? "Action" : "Observation") +
          (item.decision.selected ? " selected" : " held") : "";
        list.append(element("li",item.kind+" · "+item.job+" · "+item.subject+decision+(item.advice?" · proposed "+item.advice.action:"")));
      }
      body.append(list);
      if(!result.observations.length)body.append(element("p","No matching events in this page."));
      if(placement.actions.includes("retry")&&result.observations.some(item=>item.kind==="attempt-failed")&&state.replay===null)
        body.append(button("Inspect eligible retry",item=>openObserverControl(run,seat,item),"observer-retry"));
      if(placement.actions.includes("cancel-slot")&&state.replay===null) {
        for (const item of result.observations) {
          if(item.kind==="attempt-started"&&state.run?.jobs?.[item.job]?.cancellable_slot)
            body.append(button("Inspect cancellation of "+item.job,trigger=>openObserverControl(run,seat,trigger,item.job),"observer-cancel-slot"));
        }
      }
      if(result.next_after!==null&&result.next_after!==undefined)body.append(button("Next observed event page",()=>load(result.next_after,result.through),"observer-next"));
      replaceDialog("Observer · "+seat,body);
    } catch(error) {if(ticket===dialogTicket)replaceDialog("Observer · "+seat,element("p",error.message));}
  }
  await load();
}

async function openEvidence(id, reference, trigger) {
  const ticket = ++dialogTicket;
  const title = reference.kind === "combined" ? "Combined patch" : reference.kind === "committed" ? "Committed candidate" :
    ({receipt: "Tool receipt", candidate: "Candidate report", patch: "Source patch"}[reference.kind]);
  openDialog(title, element("p", "Verifying the recorded digest…"), trigger);
  const {kind, sha256, attempt, path} = reference;
  try {
    const evidence = await api("evidence", kind === "committed" ? {id, kind, sha256, path} : {id, kind, sha256, attempt});
    if (ticket !== dialogTicket) return;
    const body = element("div");
    body.append(facts([
      ["Job", evidence.job], ["Attempt", evidence.attempt], ["Path", evidence.path],
      ["Original run", evidence.id !== id ? evidence.id : null],
      ["Commit", evidence.commit], ["Tool", evidence.receipt?.tool], ["Result", evidence.receipt?.disposition],
      ["Native MCP call", evidence.mcp?.call],
      ["Refused calls", evidence.mcp && (evidence.mcp.denials.map(denial => mcpDenials[denial]).join("\n") || "None recorded")],
      ["Owner", evidence.owner], ["Event", evidence.event], ["Base commit", evidence.base], ["Target tree", evidence.target],
      [evidence.kind === "combined" ? "Candidate digest" : evidence.patch_sha256 ? "Receipt digest" : "Digest", evidence.sha256],
      ["Patch digest", evidence.patch_sha256], ["Patch bytes", evidence.patch_sha256 ? evidence.bytes : null],
    ]));
    const {redacted, truncated, text} = evidence.preview;
    if (redacted || truncated) body.append(element("p",
      "Local preview · " + [redacted && "sensitive fields hidden", truncated && "excerpt"].filter(Boolean).join(" · ")));
    body.append(element("pre", text));
    replaceDialog(title, body);
  } catch (error) {
    if (ticket === dialogTicket) replaceDialog(title, element("p", error.message));
  }
}

function formatSettings(record) {
  return Object.entries(record || {}).filter(([, value]) => value).map(([key, value]) => key + " " + value).join(" · ");
}

function openAttempts(run, id, trigger) {
  ++dialogTicket;
  // Inspect a projection from the selected replay frame, or the newest observed live snapshot.
  const attempts = (state.replay ? run : state.run).jobs[id].attempts;
  const body = element("div");
  for (const attempt of [...attempts].reverse()) {
    const section = element("section", null, "candidate-item");
    const usage = Object.entries(attempt.usage?.tokens || {}).map(([key, value]) =>
      key.replaceAll("_", " ") + " " + value.toLocaleString()).join(" · ");
    const estimate = attempt.usage?.reported_cost_usd;
    section.append(badge(attempt.state), facts([
      ["Attempt", attempt.id], ["Start", clock(attempt.started_at, false)], ["End", clock(attempt.ended_at, false)],
      ["Elapsed", elapsedText(attempt.elapsed_ms)], ["Dispatched", clock(attempt.dispatched_at, false)],
      ["Harness", attempt.harness], ["Version", attempt.version], ["Requested", formatSettings(attempt.requested)],
      ["Confirmed", formatSettings(attempt.confirmed)],
      ["Session model selection",attempt.acp_options?.model],
      ["Session reasoning selection",attempt.acp_options?.thought_level],
      ["Reported tokens", attempt.harness && (usage || "Unknown")],
      ["CLI cost estimate", estimate === undefined ? null : estimate.toLocaleString(undefined, {maximumFractionDigits: 8}) + " USD"],
      ["Billed cost", attempt.harness && "Unknown"], ["Reason", attempt.reason],
      ["Start event", attempt.started_event], ["Dispatch event", attempt.dispatched_event], ["Finish event", attempt.ended_event],
    ]));
    if (attempt.navigation) {
      const nav = attempt.navigation;
      section.append(element("h3","Code intelligence"), facts([
        ["Source",nav.backend + " · " + nav.operation],
        ["Delivery",nav.delivery === "managed" ? "Report context" : nav.observed ? "MCP read observed" : "MCP read unverified"],
        ["Locations",nav.locations + " · " + nav.coverage],["Digest",nav.sha256]]));
    }
    if (attempt.context_proof) {
      const context = element("details");
      context.append(element("summary","Observed context manifest"),
        element("pre",JSON.stringify(attempt.context_proof,null,2),"readiness-paths"));
      section.append(context);
    }
    if (attempt.progress?.length) {
      section.append(element("h3", "Harness progress"), facts(attempt.progress.map(progress => {
        const advice = progress.advice && !attempt.reason?.includes(progress.advice) ? progress.advice : null;
        return [clock(progress.at), [harnessStages[progress.stage], progress.provisional ? "Provisional" : null, advice].filter(Boolean).join(" · ")];
      })));
    }
    const links = element("div", null, "job-actions");
    for (const ref of attempt.evidence) links.append(evidenceButton(run, {...ref, attempt: attempt.id}));
    for (const ref of dependencyEvidence(attempt.inputs)) links.append(evidenceButton(run, ref, null,
      ({receipt: "Receipt", candidate: "Report", patch: "Patch"}[ref.kind]) + " from " + ref.job));
    section.append(links);
    body.append(section);
  }
  openDialog("Attempts for " + id, body, trigger);
}

function openHistory(run, thread, all, trigger) {
  ++dialogTicket;
  const body = element("div");
  const selected = seatById(state.selection, run);
  const history = element("div");
  const toggle = selected ? button("Show all events", () => {
    const allEvents = toggle.getAttribute("aria-pressed") !== "true";
    toggle.setAttribute("aria-pressed", allEvents);
    setText(toggle, allEvents ? "Show only seat activity" : "Show all events");
    page(allEvents ? all : thread);
  }) : null;
  if (toggle) {
    toggle.setAttribute("aria-pressed", "false");
    body.append(toggle);
  }
  body.append(history);
  function page(events, count = 30) {
    const rows = [...events].slice(-count).reverse();
    history.replaceChildren(activityRows(rows, run));
    if (count < events.length) history.append(button("Show older events", () => {
      page(events, count + 30);
      const firstNew = history.querySelectorAll(".activity-row")[count];
      firstNew.tabIndex = -1;
      firstNew.focus();
    }));
  }
  page(selected ? thread : all);
  openDialog(selected ? "Event history · " + selected.name : "Run event history", body, trigger);
}

function retryImpact(run, job, returned) {
  const roots = new Set([job, ...returned]);
  const impact = new Set(roots);
  let count;
  do {
    count = impact.size;
    for (const spec of run.plan.jobs) {
      if (spec.needs.some(id => impact.has(id))) impact.add(spec.id);
    }
  } while (impact.size > count);
  const skipped = run.plan.satisfaction.some(id => roots.has(id)) ?
    Object.keys(run.jobs).filter(id => run.jobs[id].state === "skipped") : [];
  return facts([
    ["Selected job", job],
    ["Other returned jobs", returned.filter(id => id !== job).join(", ")],
    ["Dependent jobs", [...impact].filter(id => !roots.has(id) && !skipped.includes(id)).sort().join(", ")],
    ["Previously skipped jobs", skipped.sort().join(", ")],
  ]);
}

function inspectIsCurrent(id, selection, ticket) {
  return state.id === id && runSelection === selection && dialogTicket === ticket && $("inspect-dialog").open;
}

function confirmControl(action, job, trigger) {
  if (!controlsReady() || state.replay || state.run.launch_pending && action === "start") return;
  if (state.catchingUp && ["launch", "retry", "withdraw", "cancel-slot"].includes(action)) return;
  const {id, revision} = state.run;
  let args = job ? {id, action, revision, job} : {id, action, revision};
  if (state.run.state === "running" && ["pause", "cancel"].includes(action)) args.allow_attempt_progress = true;
  if (action === "launch") {
    const intent = state.events.findLast(event => event.id === revision);
    const previous = intent?.details.action;
    if (!intent?.details.expected || !["start", "resume", "retry"].includes(previous)) return;
    args = {id, action: previous, revision: intent.details.expected};
    if (previous === "retry") args.job = intent.job;
  }
  const label = action === "launch" ? "Retry launch" : actions[action];
  const messages = {
    start: "Dispatch the jobs from this approved plan.",
    pause: "Stop dispatching new jobs and let active attempts settle.",
    resume: "Continue pending work using the same approved inputs.",
    cancel: "Cancel pending jobs and stop active work. Earlier evidence stays in the journal.",
    retry: "Requeue the jobs below and restart dispatch using the same frozen plan.",
    withdraw: "Withdraw " + job + " before it is claimed. This is irreversible for this approval and may make its optional quorum unreachable. No running process is stopped.",
    "cancel-slot": "Request cancellation of " + job + " only. Its activation remains charged and its slot occupied until verified exit. The optional quorum threshold is unchanged.",
    recover: "Verify the last scheduler has exited and reconcile the recorded process lifecycle before releasing its admission.",
    launch: "Resend the recorded launch request with its original revision.",
  };
  const body = element("div");
  body.append(element("p", messages[action]));
  if (["start", "resume", "retry", "launch"].includes(action)) {
    const {plan} = state.run;
    body.append(facts([
      ["Maximum concurrent attempts", maxConcurrent(plan)], ["Slot limits", formatLimits(plan)],
    ]));
  }
  if (action === "retry") body.append(retryImpact(state.run, job, state.retryJobs));
  const ticket = ++dialogTicket;
  const selection = runSelection;
  const result = element("p");
  result.setAttribute("role", "status");
  const submit = button(label, async () => {
    if (!controlsReady() || !inspectIsCurrent(id, selection, ticket) || state.replay) return;
    if (state.catchingUp && ["launch", "retry", "withdraw", "cancel-slot"].includes(action)) return;
    submit.setAttribute("aria-disabled", "true");
    setText(result, "Sending…");
    state.busy = true;
    render();
    try {
      const response = await api("control", args);
      if (!inspectIsCurrent(id, selection, ticket)) return;
      const decision = response.control;
      if (decision.outcome === "accepted") {
        $("inspect-dialog").close();
        // A retry can finish between refreshes with the same visible run state.
        notice(decision.reason || (action === "retry" ? "Retry accepted." : ""));
      } else {
        const reason = decision.reason || "The journal reported " + decision.outcome + ".";
        setText(result, reason);
        notice(reason);
      }
    } catch (error) {
      if (inspectIsCurrent(id, selection, ticket)) {
        setText(result, error.message);
        notice(error.message);
        submit.setAttribute("aria-disabled", "false");
      }
    } finally {
      state.busy = false;
      if (state.id === id && runSelection === selection) await restartPoll();
      else render();
    }
  }, null, "primary");
  body.append(submit, result);
  openDialog(label + (job ? " " + job : ""), body, trigger);
}

async function openReview(id, trigger, readOnly) {
  if (state.replay) return;
  const ticket = ++dialogTicket;
  openDialog("Review handoff", element("p", "Verifying the frozen candidate and recorded observations…"), trigger);
  try {
    const report = await api("review", {id});
    if (ticket === dialogTicket) replaceDialog("Review handoff", reviewReport(report, id, readOnly));
  } catch (error) {
    if (ticket === dialogTicket) replaceDialog("Review handoff", element("p", error.message));
  }
}

async function openRelatedRun(id) {
  if ($("inspect-dialog").open) $("inspect-dialog").close();
  await chooseRun(id);
  await loadRuns();
  if (state.id === id && state.run && !document.querySelector("dialog[open]")) $("work-title").focus();
}

function labeled(parent, name, control) {
  const field = element("label", name, "field");
  field.append(control);
  parent.append(field);
  return control;
}

const mcpDenials = {"inputs-outside-grant": "Arguments outside the grant", "grant-already-used": "Grant already used"};

function findingsSection(findings, dispositions = {}, resolutions = {}, history = {}) {
  const group = element("section", null, "candidate-item");
  const open = findings.filter(item => !dispositions[item.id] && !resolutions[item.id] && !history[item.id]).length;
  group.append(element("h3", "Review findings"), element("p", open + " open of " + findings.length));
  for (const item of findings) {
    const verified = resolutions[item.id];
    const prior = history[item.id];
    const detail = element("details");
    const status = dispositions[item.id] || prior ? "Reviewer disposition" : verified ? "Verified on successor" : "Open";
    detail.open = item.kind === "reviewer";
    detail.append(element("summary", status + " · " + item.note), facts([
      ["Recorded by", item.by], ["Returned jobs", item.jobs.join(", ")], ["Origin run", item.run],
      ["Finding", item.id], ["Disposition", dispositions[item.id] || prior?.note],
      ["Disposition by", prior?.by], ["Disposition run", prior?.run], ["Disposition handoff", prior?.handoff],
      ["Disposition event", prior?.event],
      ["Fresh attempts", verified && Object.entries(verified).map(([job, attempt]) => job + " · " + attempt).join("\n")],
    ]));
    group.append(detail);
  }
  return group;
}

function openAmendment(id, handoff, trigger) {
  const ticket = ++dialogTicket;
  const selection = runSelection;
  const body = element("div");
  body.append(element("p", "Save a revised plan draft in Crew Portrait, or paste the revised execution specification here."));
  const input = labeled(body, "Execution specification (optional JSON)", element("textarea"));
  input.rows = 5;
  const result = element("p");
  result.setAttribute("role", "status");
  const preview = button("Preview amendment", async control => {
    if (state.busy || !inspectIsCurrent(id, selection, ticket)) return;
    const args = {id, handoff};
    if (input.value.trim()) {
      try {
        args.spec = JSON.parse(input.value);
        if (!args.spec || typeof args.spec !== "object" || Array.isArray(args.spec)) throw Error();
      } catch {
        setText(result, "Enter an execution specification as a JSON object.");
        return;
      }
    }
    state.busy = true;
    control.disabled = true;
    setText(result, "Verifying the original evidence and comparing the revised plan…");
    try {
      const plan = await api("amendment-preview", args);
      if (inspectIsCurrent(id, selection, ticket)) {
        replaceDialog("Amendment preview", amendmentReport(plan, args, selection, ticket));
        $("dialog-title").focus();
      }
    } catch (error) {
      if (inspectIsCurrent(id, selection, ticket)) setText(result, error.message);
    } finally {
      state.busy = false;
      control.disabled = false;
    }
  }, null, "primary");
  body.append(preview, result);
  openDialog("Amend reviewed candidate", body, trigger);
}

function amendmentInputs(changes) {
  const inputPreview = element("details");
  inputPreview.append(element("summary", "Changed approved inputs"));
  const labels = {instruction: "Task instruction", paths: "Read paths", write_paths: "Replace paths",
    new_paths: "New file paths", needs: "Prerequisite jobs", inputs: "Tool inputs", input_file: "Input file",
    observed_file: "Observed file", tool_sha256: "Tool contract digest", mcp: "Approved native tool call",
    acceptance: "Selected acceptance fields", check: "Project check definition"};
  for (const {field, previous, proposed} of changes) {
    const entry = element("section", null, "candidate-item");
    entry.append(element("strong", labels[field] || describe(field.replaceAll("_", "-"))));
    for (const [label, value] of [["Before", previous], ["After", proposed]]) {
      entry.append(facts([[label, value?.text ?? "—"]]));
      if (value?.redacted || value?.truncated) {
        entry.append(element("p", [value.redacted && "Sensitive text hidden", value.truncated && "Excerpt"]
          .filter(Boolean).join(" · ")));
      }
    }
    inputPreview.append(entry);
  }
  return inputPreview;
}

function amendmentReport(plan, args, selection, ticket) {
  const body = element("div");
  const approval = element("h3", "Approve the successor");
  approval.tabIndex = -1;
  const summary = element("section", null, "handoff-status");
  summary.append(element("h3", "The successor needs a fresh independent review."),
    element("p", "Approval creates a successor. Start it from the office to collect fresh evidence."),
    button("Go to successor approval ↓", () => approval.focus(), null, "text-button"));
  body.append(summary);
  if (plan.reservation) {
    const r = plan.reservation;
    body.append(element("h4", "Original attempt budget"), facts([
      ["Previously claimed", r.prior_claims], ["Remaining", r.remaining],
      ["Reserved for unfinished tasks", r.protected_unstarted],
      ["Additional verification attempts", r.protected_verification],
      ["Available for other retries", r.discretionary]
    ]));
  }
  if (plan.approval_changes.length) body.append(amendmentInputs(plan.approval_changes));
  ApolloReadiness.memoryPreview(body, plan);
  const outcome = {carried: "Carry original evidence", rebuild: "Run again", removed: "Remove"};
  body.append(element("h3", "Job and evidence impact"));
  for (const item of plan.jobs) {
    const section = element("section", null, "candidate-item");
    section.dataset.amendmentJob = item.job;
    section.append(element("strong", item.job + " · " + outcome[item.disposition]), element("p", item.reason));
    if (item.input_changes.length) section.append(amendmentInputs(item.input_changes));
    const details = element("details");
    const previous = item.previous;
    details.append(element("summary", "Job and evidence references"), facts([
      ["Previous job", item.previous_job],
      ["Proposed job", item.proposed_job], ["Original run", previous?.run], ["Original attempt", item.previous_attempt],
      ...Object.entries(previous?.evidence || {}).map(([kind, value]) => [describe(kind), value]),
    ]));
    section.append(details);
    body.append(section);
  }
  body.append(element("h3", "Review criteria"));
  for (const item of plan.criteria) {
    const section = element("section", null, "candidate-item");
    section.append(element("strong", item.criterion + " · " + describe(item.disposition)), facts([
      ["Previous criterion", item.previous?.requested], ["Previous jobs", item.previous?.evidence.join(", ")],
      ["Proposed criterion", item.proposed?.requested], ["Proposed jobs", item.proposed?.evidence.join(", ")],
    ]));
    body.append(section);
  }
  if (plan.findings.length) body.append(findingsSection(plan.findings, {}, {}, plan.dispositions));
  const frozen = element("details");
  frozen.append(element("summary", "Amendment references"), facts([
    ["Amendment", plan.depth + " of " + plan.limit], ["Approved inputs", plan.plan],
    ["Previous Git commit", plan.previous_commit], ["New Git commit", plan.commit],
    ["Previous assignment revision", plan.previous_assignment_revision], ["New assignment revision", plan.assignment_revision],
    ["Successor run", plan.successor], ["Previous candidate", plan.previous_candidate],
    ["Previous candidate scope receipt", plan.previous_candidate_scope], ["Preview digest", plan.digest],
  ]));
  const result = element("p");
  result.setAttribute("role", "status");
  body.append(frozen, approval, button("Approve and create successor", async control => {
    if (state.busy || state.replay || !inspectIsCurrent(args.id, selection, ticket)) return;
    state.busy = true;
    control.disabled = true;
    try {
      const response = await api("amendment-apply", {...args, digest: plan.digest});
      if (inspectIsCurrent(args.id, selection, ticket)) {
        await openRelatedRun(response.successor);
        notice("Approved the successor. Start the run to collect fresh evidence.");
      }
    } catch (error) {
      if (inspectIsCurrent(args.id, selection, ticket)) setText(result, error.message);
    } finally {
      state.busy = false;
      control.disabled = false;
      render();
    }
  }, null, "primary"), result);
  return body;
}

function reviewReport(report, id, readOnly = false) {
  const body = element("div");
  const {handoff, handoff_id: digest, verdict} = report;
  const summary = element("section",null,"review-overview");
  const supporting = element("details",null,"office-disclosure");
  supporting.id = "review-evidence";
  supporting.append(element("summary","Evidence"));
  const passed = handoff.criteria.filter(c => c.state === "passed").length;
  const reported = handoff.criteria.filter(c => c.state === "reported").length;
  const missing = handoff.criteria.length - passed - reported;
  if (handoff.delivery) summary.append(element("h3","Changed files"), element("p",handoff.delivery.paths.join(", ")));
  const counts = [passed && passed + " passed with receipts", reported && reported + " reported only",
    missing && missing + " failed or unverified"].filter(Boolean);
  summary.append(element("p",counts.join(" · ") || "No checks recorded"));
  if (state.run?.id === id && !state.replay) {
    const attempts = Object.values(state.run.jobs).flatMap(job => job.attempts || []);
    const native = attempts.filter(attempt => attempt.harness);
    const costs = native.map(a => a.usage?.reported_cost_usd).filter(Number.isFinite);
    const records = attempts.filter(a => a.context_proof);
    const coverage = element("details");
    coverage.append(element("summary","Execution evidence and cost coverage"),
      facts([["Attempts in this session",attempts.length],["Context records",records.length + " of " + attempts.length + " attempts"],
        ["CLI cost estimate",costs.length ? "$" + costs.reduce((sum,v) => sum+v,0).toFixed(6) +
          " USD across " + costs.length + " of " + native.length + " harness attempts" : "Unreported"],
        ["Billed cost","Unknown"],["Evidence revision",handoff.evidence_revision]]));
    for (const [job, data] of Object.entries(state.run.jobs)) {
      if (!data.attempts?.length) continue;
      coverage.append(button("Execution evidence · " + job, trigger => openAttempts(state.run,job,trigger)));
    }
    supporting.append(coverage);
  }
  const reviewStatus = element("section", null, "handoff-status");
  const editable = !readOnly && !report.superseded_by;
  const decision = editable && !verdict && reviewStates.has(handoff.state) ? verdictForm(id, report) : null;
  if (verdict) reviewStatus.append(element("h3", verdict.verdict === "approved" ? "Candidate accepted" : "Changes requested"),
    facts([["Reviewer", verdict.by], ["Decision note", verdict.note], ["Returned jobs", verdict.jobs.join(", ")]]));
  if (handoff.issues.length) {
    const issues = element("ul");
    for (const issue of handoff.issues) issues.append(element("li", issue));
    reviewStatus.append(element("h3", "Review blocked"), issues);
  }
  if (editable && reviewStates.has(handoff.state)) {
    const result = element("div");
    result.setAttribute("role", "status");
    const recheck = button("Recheck evidence", async trigger => {
      trigger.setAttribute("aria-disabled", "true");
      result.textContent = "Checking the current handoff...";
      try {
        const receipt = await api("progress-receipt", {id});
        if (receipt.handoff !== digest || receipt.verdict !== (verdict?.verdict ?? null) || receipt.superseded_by) {
          result.textContent = "The review changed. Reopen it to see the latest evidence.";
          return;
        }
        const states = {"checks-passed": "Checks passed", reported: "Includes unverified reports",
          failed: "Checks failed", unverified: "Evidence incomplete"};
        result.replaceChildren(facts([["Evidence", states[receipt.state] || "Review pending"],
          ["Progress receipt", receipt.id], ["Candidate tree",receipt.candidate_tree],
          ["Source revision",receipt.source_revision]]));
        for (const check of receipt.checks) {
          const detail = element("details");
          detail.append(element("summary",check.id+" · "+check.state));
          for (const proof of check.evidence) detail.append(facts([["Job",proof.job],["Attempt",proof.attempt],
            ["Origin run",proof.run],["Observation digest",proof.observation_sha256]]));
          result.append(detail);
        }
      } catch (error) {
        result.textContent = "Could not recheck evidence. " + error.message;
      } finally {
        trigger.removeAttribute("aria-disabled");
      }
    }, "recheck-evidence", "text-button");
    supporting.append(recheck, result);
  }
  if (reviewStatus.childElementCount) body.append(reviewStatus);
  body.append(summary);
  if (handoff.delivery) {
    body.append(evidenceButton({id}, {kind:"combined",sha256:handoff.delivery.id}, null, "Open combined patch"));
  }
  if (decision) body.append(decision);
  const exports = !readOnly && ApolloIssueWorkflow.approvedExports(api, report, id);
  if (exports) body.append(exports);
  if (report.superseded_by) {
    body.append(element("p", "This historical handoff has a successor."),
      button("Open successor run", () => openRelatedRun(report.superseded_by)));
  } else if (editable && reviewStates.has(handoff.state)) {
    body.append(button("Amend reviewed candidate", trigger => openAmendment(id, digest, trigger)));
  }
  if (handoff.amendment) {
    supporting.append(button("Open predecessor run", () => openRelatedRun(handoff.amendment.parent)));
    if (handoff.amendment.findings.length) {
      body.append(findingsSection(handoff.amendment.findings, verdict?.dispositions, handoff.amendment.resolutions,
        handoff.amendment.dispositions));
    }
  }
  const metadata = element("details");
  metadata.append(element("summary", "Frozen handoff details"), facts([
    ["Run", id], ["Commit", handoff.commit], ["Digest", digest],
    ["Assignment", "Revision " + handoff.assignment.revision], ["Criteria", handoff.assignment.criteria],
  ]));
  if (handoff.delivery) {
    const candidate = handoff.delivery;
    const item = element("section", null, "candidate-item");
    item.append(element("h3", "Combined candidate"), facts([
      ["Base commit", candidate.base], ["Target tree", candidate.target],
      ["Candidate digest", candidate.id], ...(!exports ? [["Changed files", candidate.paths.join(", ")]] : []),
    ]));
    supporting.append(item);
  }
  supporting.append(element("h3", "Criterion evidence"));
  for (const criterion of handoff.criteria) {
    const item = element("div", null, "candidate-item");
    item.append(element("strong", criterion.requested), facts([
      ["Criterion", criterion.id], ["Result", describe(criterion.state)], ["Evidence jobs", criterion.evidence.join(", ")],
    ]));
    const links = element("div", null, "job-actions");
    for (const idOfJob of criterion.evidence) {
      const record = handoff.jobs[idOfJob];
      const observed = record?.observation;
      if (record?.origin) item.append(facts([["Carried from run", record.origin.run], ["Original attempt", record.attempt]]));
      if (observed?.receipt) links.append(evidenceButton({id}, {
        kind: "receipt", attempt: record.attempt, sha256: observed.receipt.id,
      }, null, "Receipt for " + idOfJob));
      if (observed?.report) links.append(evidenceButton({id}, {
        kind: "candidate", attempt: record.attempt, sha256: observed.report.sha256,
      }, null, "Report for " + idOfJob));
      if (observed?.acceptance_proof) item.append(facts([["Tool-free turn proof", observed.acceptance_proof]]));
    }
    item.append(links);
    supporting.append(item);
  }
  if (handoff.candidates.length) {
    supporting.append(element("h3", "Committed candidate files"));
    for (const {path, sha256} of handoff.candidates) {
      const item = element("div", null, "candidate-item");
      item.append(facts([["File", path], ["Digest", sha256]]),
        evidenceButton({id}, {kind: "committed", path, sha256}, null, "Open file"));
      supporting.append(item);
    }
  }
  const patches = Object.entries(handoff.jobs).filter(([, job]) => job.observation?.patch);
  if (patches.length) {
    const items = element("div", null, "job-actions");
    for (const [job, {attempt, observation, origin}] of patches) {
      items.append(evidenceButton({id}, {kind: "patch", attempt, sha256: observation.patch.id},
        null, "Source patch for " + job + (origin ? " (carried)" : "")));
    }
    supporting.append(element("h3", "Source patch receipts"), items);
  }
  supporting.append(metadata);
  body.append(supporting);
  return body;
}

function verdictForm(id, {handoff, handoff_id: digest}) {
  const form = element("section", null, "candidate-item");
  const heading = element("h3", "Record a human decision");
  heading.tabIndex = -1;
  form.append(heading);
  const by = labeled(form, "Reviewer", element("input"));
  by.maxLength = 80;
  const note = labeled(form, "Decision note", element("textarea"));
  note.rows = 3;
  note.maxLength = 4000;
  const jobs = element("details");
  jobs.id = "review-return-jobs";
  jobs.append(element("summary", "Return jobs with changes"));
  const boxes = Object.keys(handoff.jobs).map(idOfJob => {
    const box = element("input");
    box.type = "checkbox";
    box.value = idOfJob;
    labeled(jobs, idOfJob, box).parentElement.classList.add("compact");
    return box;
  });
  const choices = element("div", null, "job-actions");
  const findings = (handoff.amendment?.findings || []).filter(finding =>
    !handoff.amendment.resolutions[finding.id] && !handoff.amendment.dispositions?.[finding.id])
    .map(finding => {
      const field = labeled(form, "Disposition for finding " + finding.id.slice(0, 12), element("textarea"));
      field.rows = 2;
      field.maxLength = 4000;
      return [finding.id, field];
    });
  const result = element("p");
  result.setAttribute("role", "status");
  async function submit(verdict) {
    if (state.busy || state.replay || id !== state.id) return;
    if (!by.value.trim() || !note.value.trim()) {
      setText(result, "Enter a reviewer name and a note.");
      (by.value.trim() ? note : by).focus();
      return;
    }
    if (verdict === "approved" && findings.some(([, field]) => !field.value.trim())) {
      setText(result, "Record a disposition for each open finding.");
      findings.find(([, field]) => !field.value.trim())[1].focus();
      return;
    }
    state.busy = true;
    for (const item of choices.children) item.setAttribute("aria-disabled", "true");
    setText(result, "Saving decision…");
    const args = {id, handoff: digest, verdict, by: by.value, note: note.value};
    if (verdict === "changes-requested") args.jobs = boxes.filter(box => box.checked).map(box => box.value);
    if (findings.length) args.dispositions = Object.fromEntries(findings.filter(([, field]) => field.value.trim())
      .map(([key, field]) => [key, field.value]));
    const ticket = dialogTicket;
    const selection = runSelection;
    try {
      const report = await api("verdict", args);
      if (inspectIsCurrent(id, selection, ticket)) {
        replaceDialog("Review handoff", reviewReport(report, id));
        $("dialog-title").focus();
        notice(verdict === "approved" ? "Accepted this exact reviewed handoff." : "Recorded changes for this reviewed handoff.");
      }
    } catch (error) {
      if (inspectIsCurrent(id, selection, ticket)) {
        setText(result, error.message);
        for (const item of choices.children) item.setAttribute("aria-disabled", "false");
      }
    } finally {
      state.busy = false;
      if (state.id === id && runSelection === selection) await restartPoll();
      else render();
    }
  }
  if (!handoff.issues.length && ["completed", "satisfied"].includes(handoff.state)) {
    choices.append(button("Accept this candidate", () => submit("approved"), null, "primary"));
  }
  choices.append(button("Request changes", () => submit("changes-requested")));
  form.append(jobs, choices, result);
  return form;
}

async function openPlan(trigger, assignment, chat) {
  const dialog = $("plan-dialog");
  if (state.replay || dialog.open) return;
  const ticket = ++planTicket;
  linkedDraftRevision = undefined;
  linkedChat = chat;
  $("assignment-select").disabled = Boolean(chat);
  $("assignment-select").title = chat ? "This preview continues the current chat." : "";
  $("plan-title").textContent = chat ? "Continue this chat" : "Plan a run";
  resetPlanFields();
  $("plan-custom").open = false;
  dialog.trigger = trigger;
  $("plan-status").textContent = "";
  dialog.showModal();
  officeJourney();
  const picker = $("assignment-select");
  if (assignment) {
    if (!state.assignments.some(item => item.id === assignment.id)) {
      state.assignments.push(assignment);
      picker.append(assignmentOption(assignment));
    }
    picker.value = assignment.id;
    officeJourney(); picker.focus();
    if (chat) await previewPlan();
  } else {
    try {
      await loadAssignments(false, ticket);
    } catch (error) {
      if (activePlan(ticket)) setText($("plan-status"), error.message);
    }
  }
}

function invalidatePlan() {
  planInput = undefined;
  const result = $("plan-result");
  if (result.childElementCount) {
    result.replaceChildren();
    setText($("plan-status"), "Preview the edited specification before approval.");
  }
}

function resetPlanFields() {
  for (const id of ["plan-file", "plan-spec", "plan-workspace", "plan-workspace-slots", "plan-project-slots"]) {
    $(id).value = "";
  }
  invalidatePlan();
}

function planningArgs() {
  const assignment = state.assignments.find(item => item.id === $("assignment-select").value);
  if (!assignment) throw Error("Choose a saved assignment.");
  const args = {assignment: assignment.id, revision: assignment.revision};
  const specification = $("plan-spec").value.trim();
  if (linkedDraftRevision !== undefined) {
    if (specification || assignment.id !== planLink.get("assignment")) throw Error("This review is linked to a saved plan. Close it and open a new plan to change its inputs.");
    args.draft_revision = linkedDraftRevision;
    if (planLink.has("task")) args.task = planLink.get("task");
  }
  if (linkedChat) {
    if (state.run?.task?.current.conversation !== linkedChat.conversation ||
        state.run.task.active_run !== state.run.id || assignment.id !== state.run.plan.assignment.id)
      throw Error("The active chat changed. Reopen its memory to preview again.");
    args.task = linkedChat.id;
  } else if (planLink.has("occurrence")) {
    if (assignment.id !== planLink.get("assignment") || !planLink.has("task"))
      throw Error("The occurrence is linked to a specific task and assignment.");
    args.task = planLink.get("task");
    args.occurrence = planLink.get("occurrence");
  }
  try {
    if (specification) args.spec = JSON.parse(specification);
  } catch {
    throw Error("Enter the execution specification as valid JSON.");
  }
  const workspace = $("plan-workspace").value.trim();
  if (workspace) args.workspace = workspace;
  for (const key of ["workspace", "project"]) {
    const slots = $("plan-" + key + "-slots");
    if (!slots.validity.valid) throw Error("Enter valid " + key + " slots. " + slots.validationMessage);
    if (slots.value) args[key + "_slots"] = Number(slots.value);
  }
  return args;
}

async function previewPlan() {
  const ticket = planTicket;
  if (!activePlan(ticket) || planOperation?.ticket === ticket || state.replay) return;
  const operation = {ticket};
  planOperation = operation;
  try {
    const args = planningArgs();
    const key = JSON.stringify(args);
    invalidatePlan();
    setText($("plan-status"), "Reading the saved assignment and verifying plan inputs…");
    const result = await api("plan", args);
    if (!activePlan(ticket)) return;
    if (key !== JSON.stringify(planningArgs())) {
      setText($("plan-status"), "The plan fields changed. Preview the current values.");
      return;
    }
    if (linkedChat && result.plan.task?.conversation !== linkedChat.conversation)
      throw Error("This chat changed. Refresh the run before continuing.");
    planInput = {...args, digest: result.id};
    if (result.draft_revision != null) planInput.draft_revision = result.draft_revision;
    $("plan-result").replaceChildren(planPreview(result));
    setText($("plan-status"), "");
    $("plan-result").querySelector("h3").focus();
  } catch (error) {
    if (activePlan(ticket)) setText($("plan-status"), error.message);
  } finally {
    if (planOperation === operation) planOperation = undefined;
  }
}

function planPreview(result) {
  const node = element("section", null, "candidate-item");
  const input = planInput;
  const heading = element("h3", "Frozen plan preview");
  heading.tabIndex = -1;
  const plan = result.plan;
  node.append(heading, ApolloReadiness.accessSummary(plan), element("p", "Review the goal, tasks, approved access and expected result. Local checks do not call a model; native account usage and charges depend on the selected route and are not estimated here."), facts([
    ["Assignment", plan.assignment.title + " · revision " + plan.assignment.revision],
    ["Task owner", plan.task ? plan.task.agent + " · generation " + plan.task.generation + " · " + plan.task.id : "New task on approval"],
    ["Criteria", plan.assignment.criteria], ["Commit", plan.commit], ["Workspace", plan.workspace],
    ["Maximum concurrent attempts", maxConcurrent(plan)], ["Slot limits", formatLimits(plan)],
    ["Planned jobs", plan.jobs.length],
    ["Digest", result.id], ["Satisfaction checks", plan.satisfaction.join(", ")],
    ["Review", plan.review ? "Independent review checkpoint" : "No review checkpoint"],
    ["New attempts before", plan.work_contract?.claim_before],
    ["Subtree resource limits", plan.work_contract?.group_limits ? Object.entries(plan.work_contract.group_limits).map(([id, g]) => id + ": " + (g.max_activations ?? "root") + " claims / " + (g.max_parallel ?? "root") + " concurrent").join("\n") : null],
    ["Protected managed descendants", plan.work_contract?.managed_child_limit !== undefined ? plan.work_contract.managed_child_limit + " approvals · depth " + (plan.work_contract.managed_child_max_depth ?? 1) + (plan.work_contract.managed_child_max_parallel ? " · " + plan.work_contract.managed_child_max_parallel + " concurrent descendants" : "") : null],
    ["Bounded retry policy", plan.retry_policy ? `${plan.retry_policy.mode} · ${plan.retry_policy.jobs.join(", ")} · ${plan.retry_policy.max_retries} steps · ${plan.retry_policy.cooldown_seconds}s cooldown · stop at ${plan.retry_policy.repeat_failure_limit} repeated failures` : null],
  ]));
  ApolloReadiness.planAdvice(node,result);
  const largePlan = plan.jobs.length > 20;
  const jobDetails = largePlan ? element("details", null, "preview-details") : node;
  if (largePlan) jobDetails.append(element("summary", `Review ${plan.jobs.length} planned jobs`));
  for (const job of plan.jobs) {
    const who = planIndex(plan).people.get(job.seat);
    const item = element("div", null, "candidate-item");
    item.append(element("strong", job.id), facts([
      ["Owner", who ? who.name + " · " + who.id : job.seat],
      ["Custom role",who?.custom_role?.label],
      ["Job restriction",who?.custom_role?.binding], ["Required input",who?.custom_role?.required_input],
      ["Required check tool",who?.custom_role?.check_tool], ["Role task limit",who?.custom_role?.max_jobs],
      ["Role attempt limit",who?.custom_role?.max_attempts_per_job],
      ["Task instruction", job.instruction],
      ["Effective seat instructions", ApolloReadiness.seatInstructions(job, who)],
      ["Fixed acceptance instructions", job.acceptance_instructions],
      ...ApolloReadiness.contextFacts(job.context),
      ["Permission profile", job.acceptance_profile],
      ["Approved acceptance fields", ApolloReadiness.acceptanceFields(job.acceptance)],
      ["Wait for tasks", job.needs.filter(key=>!job.quorum?.members.includes(key)).join(", ")],
      ["Request-gated report slot", job.request_gate ? `Selected only by ${job.request_gate} on the approved request/reply route${job.request_payload === "addressed" ? "; recipient-specific text only" : ""}` : null],
      ["Optional result quorum", job.quorum ? `${job.quorum.minimum} of ${job.quorum.members.length}: ${job.quorum.members.join(", ")} · ${job.quorum.selection === "reported-available" ? "first reported-available journal results only (claims, not verified facts)" : "first passing journal results only"}${job.quorum.timeout_seconds ? ` · ${job.quorum.timeout_seconds}s logical deadline` : ""}${job.quorum.max_parallel ? ` · ${job.quorum.max_parallel} concurrent optional reports` : ""}` : null],
      ["Fresh action",job.fresh_action?.request?JSON.stringify(job.fresh_action,null,2):null], ["Reviewed managed reply",job.managed_reply?.proposal],["Reply correlation",job.managed_reply?.correlation],
      ["Released selection",job.managed_reply?.selection?JSON.stringify(job.managed_reply.selection,null,2):null],
      ["Recent settled subjects",job.observer_trigger?.event_window ?? job.adaptive_gate?.event_window],
      ["Resource condition", describeResourceGate(job.observer_trigger?.resource_gate || job.adaptive_gate?.resource_gate)],
      ["Observed metadata",job.observer_input ? job.observer_input.jobs.join(", ")+" · "+job.observer_input.events.join(", ")+" · limit "+job.observer_input.limit : null],
      ["Approved directed exchanges", job.graph_routes ? (Object.entries(job.graph_routes).map(([id,route])=>id+" · "+route.kind+" · "+route.pass_on+(route.correlation?" · "+route.correlation.slice(0,12):"")).join("\n") || "None; order-only") : null],
      ["Permissions", job.permissions.join("\n")],
      ["Deterministic merge",job.merge ? "Exact local reconstruction, no native dispatch · "+job.merge.id:null],
      ["Merge target tree",job.merge?.target], ["Recovery origin",job.merge?.recovery?.current], ["Recovery comparison",job.merge?.recovery?.comparison], ["Merge parent checkpoints",job.merge?.parents.map(item=>item.checkpoint).join("\n")],
      ...ApolloReadiness.accessFacts(job),
      ["Approved files", ApolloReadiness.pathLines(ApolloReadiness.inputFiles(job))],
      ["Approved replacements", ApolloReadiness.pathLines(job.write_paths)], ["Approved new files", ApolloReadiness.pathLines(job.new_paths)],
    ]));
    if (job.navigation) item.append(ApolloReadiness.navigation(job.navigation));
    if (job.native_skill) item.append(ApolloReadiness.nativeSkill(job.native_skill));
    if (job.guidance) {
      const guidance = element("details"); guidance.append(element("summary", "Exact shared guidance · approved text delivery"), element("p", job.guidance.precedence));
      for (const selection of job.guidance.selection) {
        guidance.append(element("p", `${selection.layer} · ${selection.ref} · revision ${selection.revision}`, "readiness-paths"));
      }
      for (const resource of job.guidance.resources) {
        guidance.append(element("h4", resource.name + " · " + resource.origin));
        for (const file of resource.files) guidance.append(element("p", file.path + " · " + file.sha256), element("pre", file.text ?? "Content unavailable", "readiness-paths"));
      }
      item.append(guidance);
    }
    jobDetails.append(item);
  }
  if (largePlan) node.append(jobDetails);
  const checkpoint = plan.review_checkpoint;
  if (checkpoint) {
    const review = element("section", null, "candidate-item");
    review.append(element("h3", "Review checkpoint"), facts([
      ["Author jobs", checkpoint.authors.map(item => item.job + " · " + item.seat).join("\n")],
      ["Reviewer seat", checkpoint.reviewer || "Independent human reviewer"],
    ]));
    for (const criterion of checkpoint.criteria) {
      const notes = [criterion.requested_redacted && "sensitive fields hidden", criterion.requested_truncated && "excerpt"]
        .filter(Boolean).join(" · ");
      const pins = criterion.evidence.map(id => {
        const observation = checkpoint.observations[id];
        return id + (observation ? " · " + observation.seat + " · " + (observation.tool || observation.kind) : "");
      });
      review.append(facts([
        ["Criterion", criterion.id], ["Requested observation", criterion.requested], ["Preview", notes],
        ["Evidence jobs", pins.join("\n")],
      ]));
    }
    for (const file of checkpoint.candidates) review.append(facts([
      ["Candidate file", file.path], ["Preview", file.path_redacted ? "Sensitive path fields hidden" : ""],
      ["Git blob", file.blob], ["Bytes", file.bytes], ["Digest", file.sha256],
    ]));
    node.append(review);
  }
  const readiness = element("div");
  const approve = button("Approve this plan", approvePlan, null, "primary");
  function approvalAvailability() {
    approve.disabled = Object.values(result.readiness).some(report => report.approval_blocked);
  }
  ApolloReadiness.render(readiness, result, {
    prepare: fields => {
      if (input !== planInput || state.replay) throw Error("Preview the current plan before preparing a grant.");
      const {digest: plan_id, ...args} = input;
      return api("prepare-job", {...args, ...fields, plan_id});
    },
    refresh: previewPlan,
    changed: approvalAvailability,
  });
  approvalAvailability();
  if (largePlan) {
    const readinessDetails = element("details", null, "preview-details");
    readinessDetails.append(element("summary", "Task readiness"), readiness);
    node.append(readinessDetails);
  } else node.append(readiness);
  node.append(element("p", "Approval saves this exact plan. Start is a separate control."), approve);
  return node;
}

async function approvePlan(trigger) {
  const ticket = planTicket;
  if (!activePlan(ticket) || planOperation?.ticket === ticket || !planInput || state.replay) return;
  const current = planInput;
  const selection = runSelection;
  const id = state.id;
  const operation = {ticket};
  const active = () => activePlan(ticket) && state.id === id && runSelection === selection && planInput === current;
  planOperation = operation;
  trigger.setAttribute("aria-disabled", "true");
  try {
    const result = await api("approve", current);
    if (!state.runs.some(run => run.id === result.id)) state.runs.unshift({
      id: result.id, state: result.state, title: result.plan.assignment.title,
    });
    updateRunPicker();
    if (!active()) return;
    invalidatePlan();
    $("plan-dialog").close();
    notice("Approved the frozen plan. Start when ready.");
    $("run-select").value = result.id;
    await chooseRun(result.id);
    if (runSelection === selection + 1 && state.id === result.id && !document.querySelector("dialog[open]")) {
      $("work-title").focus();
    }
  } catch (error) {
    if (active()) {
      setText($("plan-status"), error.message);
      trigger.setAttribute("aria-disabled", "false");
    }
  } finally {
    if (planOperation === operation) planOperation = undefined;
  }
}

for (const dialog of document.querySelectorAll("#inspect-dialog, #plan-dialog")) {
  dialog.querySelector(".dialog-close").addEventListener("click", () => dialog.close());
  dialog.addEventListener("close", () => {
    if (dialog.open) return;
    if (dialog.id === "inspect-dialog") {
      ++dialogTicket;
      dialogTrail.length = 0;
    } else { ++planTicket; linkedDraftRevision = undefined; officeJourney(); }
    if (document.querySelector("dialog[open]")) return;
    const trigger = dialog.trigger;
    if (trigger?.isConnected && trigger.getClientRects().length) trigger.focus({preventScroll: true});
    else if (trigger?.dataset.focusKey) {
      const replacement = [...document.querySelectorAll("[data-focus-key]")].find(item =>
        item.dataset.focusKey === trigger.dataset.focusKey && item.getClientRects().length);
      (replacement || $("inspector").querySelector("h2"))?.focus({preventScroll: true});
    }
  });
}

function setView(view, remember = true) {
  if (state.view === "trace" && view !== "trace") trace.reset();
  if (state.view === "room" && view !== "room") room?.stop();
  state.view = view;
  if (remember && view !== "trace") localStorage.setItem("office-view", view);
  render();
}

const trace = OfficeTrace.create({api, evidence: openEvidence, badge, elapsedText, openRun: openRelatedRun,
  seatName: id => seatById(id)?.name || id || "Unassigned seat"});
$("view-room").addEventListener("click", () => { if (room) setView("room"); });
$("view-team").addEventListener("click", () => setView("team"));
$("view-dependencies").addEventListener("click", () => setView("dependencies"));
$("view-trace").addEventListener("click", () => {
  setView("trace");
  $("trace-title").focus({preventScroll: true});
});
$("seat-search").addEventListener("input", event => {
  if (event.target.value.trim() && state.view !== "team") setView("team", false);
  else render();
});
$("seat-finder").addEventListener("submit", event => {
  event.preventDefault();
  if (!state.run) return;
  const {first} = searchRoster(state.run);
  if (first) selectSeat(first.id, $("seat-search"));
});
$("office-filter").addEventListener("change", () => {
  sessionStorage.setItem(ApolloProjects.key("office-filter"), $("office-filter").value);
  renderOfficeCards();
});
$("room-group").addEventListener("change", event => {
  if (!state.run) return;
  state.roomGroup = event.target.value;
  state.deskOffset = null;
  if (!roomRoster(state.run).some(seat => seat.id === state.selection)) state.selection = null;
  render();
});
function browseDesks(offset) {
  state.deskOffset = offset;
  state.selection = null;
  render();
}
$("room-previous").addEventListener("click", () => browseDesks(Math.max(0, (state.deskOffset || 0) - desksPerView)));
$("room-next").addEventListener("click", () => browseDesks((state.deskOffset || 0) + desksPerView));
$("room-follow").addEventListener("click", () => browseDesks(null));
$("replay-toggle").addEventListener("click", toggleReplay);
$("replay-prev").addEventListener("click", () => { stopReplay(); seek(state.replay.index - 1, false); });
$("replay-next").addEventListener("click", () => { stopReplay(); seek(state.replay.index + 1, true); });
$("replay-play").addEventListener("click", playReplay);
$("replay-frame").addEventListener("input", event => { stopReplay(); seek(Number(event.target.value), false); });
$("inbox-scoped-plan").addEventListener("click", event => {
  const run = state.run, chat = run?.task?.current;
  if (!chat || chat.id !== event.currentTarget.dataset.task || run.task.active_run !== run.id || state.replay) return;
  openPlan(event.currentTarget, run.plan.assignment, chat);
});
$("plan-open").addEventListener("click", event => openPlan(event.currentTarget));
$("delegation-open").addEventListener("click", event => openDelegationQueue(event.currentTarget));
$("empty-plan").addEventListener("click", event => openPlan(event.currentTarget));
$("plan-preview").addEventListener("click", previewPlan);
$("plan-fields").addEventListener("input", invalidatePlan);
$("assignment-select").addEventListener("change", () => { resetPlanFields(); officeJourney(); });
$("empty-refresh").addEventListener("click", () => window.location.reload());
$("assignment-more").addEventListener("click", async () => {
  const ticket = planTicket;
  try { await loadAssignments(true, ticket); }
  catch (error) { if (activePlan(ticket)) setText($("plan-status"), error.message); }
});
$("plan-file").addEventListener("change", async event => {
  const file = event.target.files[0];
  if (!file) return;
  const ticket = planTicket;
  try {
    const limit = state.planningLimits?.spec_bytes || 1024 * 1024;
    if (file.size > limit) throw Error(`Use a JSON specification of up to ${limit / (1024 * 1024)} MiB.`);
    const contents = await file.text();
    if (!activePlan(ticket) || event.target.files[0] !== file) return;
    $("plan-spec").value = contents.replace(/^\uFEFF/, "");
    invalidatePlan();
  } catch (error) {
    if (activePlan(ticket)) setText($("plan-status"), error.message);
  }
});
$("run-select").addEventListener("change", event => {
  chooseSession(event.target.value);
});
$("run-more").addEventListener("click", async () => {
  try { await loadRuns(true); } catch (error) { notice(error.message); }
});
$("run-refresh").addEventListener("click", async () => {
  try { await loadRuns(); await restartPoll(); } catch (error) { notice(error.message); }
});
window.addEventListener("pagehide", () => { stopPoll(); trace.reset(); });
window.addEventListener("pageshow", event => {
  if (event.persisted) restartPoll();
});
init();

{
  const panel = $("project-attention"), status = $("attention-status"), rows = $("attention-items");
  let epoch = 0, next = null, loaded = false;
  const filter = $("attention-filter");
  function category(item) {
    if (item.action === "inspect" && item.run_state === "approved") return "ready";
    if (["occurrence","schedule"].includes(item.action)) return "schedule";
    return ["inbox","review"].includes(item.action) ? item.action : "blocked";
  }
  function showListed() {
    const listed = rows.querySelectorAll(".attention-row");
    let shown = 0;
    for (const row of listed) {
      row.hidden = filter.value !== "all" && row.dataset.kind !== filter.value;
      if (!row.hidden) shown++;
    }
    const approved = rows.querySelector("details");
    if (approved) {
      approved.hidden = !["all","ready"].includes(filter.value);
      if (filter.value === "ready") approved.open = true;
    }
    const totals = !listed.length && next == null ? "No tasks need attention." :
      shown ? shown + " of " + listed.length + " listed." : "No matches in the listed tasks.";
    status.textContent = "Project snapshot · " + totals + (next != null ? " More tasks available." : "");
  }
  filter.oninput = () => {
    try { sessionStorage.setItem(ApolloProjects.key("attention-filter"),filter.value); } catch {}
    if (loaded) showListed();
  };
  function link(item) {
    const setup = item.action === "task" || !item.run;
    const url = new URL(ApolloProjects.url(setup ? "/" : "/office"), location.origin);
    const anchor = element("a",setup ? "Review task in Setup" : "Inspect run");
    if (setup) {
      url.searchParams.set("inspect_task",item.task);
      if (item.action === "occurrence") url.searchParams.set("inspect_occurrence",item.occurrence);
      if (item.assignment) anchor.onclick = () => sessionStorage.setItem(ApolloProjects.key("builder-assignment"),item.assignment);
    } else if (item.action === "occurrence") {
      anchor.textContent = "Review occurrence";
      for (const key of ["assignment","assignment_revision","task","occurrence"]) url.searchParams.set(key,item[key]);
    } else {
      url.searchParams.set("run", item.run);
      if (["inbox","wait","schedule","review","reconcile"].includes(item.action)) {
        anchor.textContent = item.action === "inbox" ? "Open messages" : item.action === "review" ? "Open review" : item.action === "reconcile" ? "Check action" : "Review continuity";
        url.searchParams.set("inspect",item.action);
        url.searchParams.set("inspect_task",item.task);
      }
    }
    anchor.href = url.href;
    anchor.addEventListener("click", event => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      history.replaceState({...history.state,attention:{project:ApolloProjects.key("attention"),
        task:item.task,revision:item.revision,run:item.run,action:item.action,occurrence:item.occurrence}}, "");
    });
    return anchor;
  }
  async function refresh(more = false) {
    const request = ++epoch;
    status.textContent = "Reading project tasks…";
    if (!more) {
      rows.replaceChildren();
      loaded = false;
      try {
        const prior = sessionStorage.getItem(ApolloProjects.key("attention-filter"));
        if ([...filter.options].some(option => option.value === prior)) filter.value = prior;
      } catch {}
    }
    const prior = history.state?.attention;
    let restore;
    $("attention-more").hidden = true;
    try {
      const {ok,data} = await ApolloProjects.request("tasks-attention",{after:more ? next : 0,limit:25});
      if (request !== epoch || !panel.open) return;
      if (!ok) throw Error(data.error || "Refresh project tasks.");
      for (const item of data.items) {
        const row = element("article",null,"attention-row");
        row.dataset.kind = category(item);
        const main = element("div");
        const summary = item.owner + " · " + item.reason;
        main.append(element("strong",item.title),element("span",summary));
        if (item.run) main.append(element("small","Run " + item.run.slice(0,8)));
        const action = link(item);
        if (prior?.project === ApolloProjects.key("attention") && prior.task === item.task &&
            prior.revision === item.revision && prior.run === item.run && prior.action === item.action &&
            prior.occurrence === item.occurrence) restore = action;
        action.setAttribute("aria-label", action.textContent + " · " + item.title + " · " + (item.run ? item.run.slice(0,8) : item.task.slice(-8)));
        row.append(main,action);
        if (item.action === "inspect" && item.run_state === "approved") {
          let ready = rows.querySelector("details");
          if (!ready) {
            ready = element("details");
            ready.append(element("summary","Approved runs"));
            rows.append(ready);
          }
          ready.append(row);
          ready.querySelector("summary").textContent = "Approved runs · " + (ready.children.length-1);
        } else rows.insertBefore(row,rows.querySelector("details"));
      }
      next = data.next_after;
      $("attention-more").hidden = next == null;
      loaded = true;
      showListed();
      if (restore && !restore.closest("[hidden]")) {
        const approved = restore.closest("#attention-items details");
        if (approved) approved.open = true;
        restore.focus();
      } else if (prior && !more) {
        status.textContent += " The previous decision is no longer in this view.";
      }
      if (prior && (restore || next == null)) {
        const {attention,...rest} = history.state;
        history.replaceState(rest, "");
      }
    } catch (error) { if (epoch === request) status.textContent = error.message; }
  }
  panel.ontoggle = () => { if (panel.open) refresh(); else epoch++; };
  $("attention-more").onclick = () => refresh(true);
  $("attention-refresh").onclick = () => refresh();
}
})();
