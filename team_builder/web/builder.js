"use strict";

const $ = id => document.getElementById(id);
const roles = ["coordinator", "sub-orchestrator", "worker", "reviewer"];
const labels = {coordinator:"Coordinator", "sub-orchestrator":"Sub-orchestrator", worker:"Worker", reviewer:"Reviewer"};
const presets = {
  Delivery:"Two workers, a coordinator and a reviewer.",
  "Checks only":"Run checks without agent seats.",
  Custom:"Start with a coordinator and add your own seats."
};
const runtime = ["harness", "provider", "model", "reasoning"];
const contextDescriptions = {
  assignment_note:"Background written for this assignment.",
  written_scope:"The seat’s responsibilities in the assignment.",
  source:"Files within the job’s approved read paths.",
  dependency_outputs:"Prerequisites still run in order when their outputs are withheld.",
  native_tool:"Requires a pinned tool and a separate job grant.",
};
const sourceBlind = "source-blind-acceptance";
const standardRoute = "standard";
const optionalGroups = () => catalog.seat_defaults.context.inputs;
const baseRoute = node => node.context?.mode || standardRoute;
const contextRoute = node => node.context_mode || baseRoute(node);
const contextDefault = node => node.context_default?.inputs ?? optionalGroups();
const roleInstructions = node => catalog.seat_defaults.instructions[node.role];
const instructionsDefault = node => node.instructions_default ?? roleInstructions(node);
const defaultSource = (node, field) => node[field + "_default_source"] ?? "role";
const defaultSourceLabel = (node, field) => defaultSource(node, field) === "profile" ?
  "Saved profile default" : labels[node.role] + " role default";
function contextFor(node, override = node.context_override) {
  const inherited = contextDefault(node);
  if (override?.mode === "replace") return override.inputs;
  return optionalGroups().filter(key => inherited.includes(key) || override?.inputs.includes(key));
}
function instructionsFor(node, override = node.instructions_override) {
  const inherited = instructionsDefault(node);
  const text = override?.text.trim();
  if (!text) return inherited;
  return override.mode === "replace" ? text : [inherited, text].filter(Boolean).join("\n\n");
}
let catalog, draft, selected, dirty = false, busy = false;
let submitDialog, dialogTrigger;
let profileChoice = "Delivery", profileRequest = 0, profilePreview;
let boardView = "crew";
let graphState = {};
const graphHistory = ApolloGraph.history();
const typedGraph = () => Boolean(draft?.team.architecture);
const roleLabel = node => node.custom_role?.label || labels[node.role];
let reportObserver, selectionTrigger;
const portraitArt = new WeakMap();
const nodes = () => draft.team.nodes;
const seat = id => nodes().find(node => node.id === id);
const coordinator = () => nodes().find(node => node.role === "coordinator" && node.parent === null);
const manager = node => node && ["coordinator", "sub-orchestrator"].includes(node.role);
const display = node => node.name_mode === "custom" ? (node.name || node.id) :
  node.name_mode === "generated" ? (node.display_name || node.id) : node.id;
const say = message => { $("notice").textContent = message; };
const counted = (count, word) => count + " " + word + (count === 1 ? "" : "s");

function element(tag, value, className) {
  const el = document.createElement(tag);
  if (value !== undefined) el.textContent = value;
  if (className) el.className = className;
  return el;
}
function button(text, fn) {
  const el = element("button", text);
  el.type = "button";
  el.onclick = fn;
  return el;
}
function field(parent, name, control) {
  const label = element("label", name, "field");
  label.append(control);
  parent.append(label);
  return control;
}
function select(items, value) {
  const el = element("select");
  for (const [key, text] of items) el.add(new Option(text, key));
  el.value = value;
  return el;
}
function input(parent, name, value, update, multiline = false) {
  const el = element(multiline ? "textarea" : "input");
  el.value = value || "";
  if (multiline) el.rows = 2;
  el.oninput = () => update(el.value);
  return field(parent, name, el);
}
function identity(node) {
  return ApolloCast.portrait(node);
}
function runtimeFor(team, node) {
  return {...team.defaults, ...team.role_defaults[node.role], ...node.settings};
}
function editableDraft({team, ...assignment}) {
  const nodes = team.nodes.map(({
    display_name, effective, context_default, context_default_source, effective_context,
    instructions_default, instructions_default_source, effective_instructions, ...seat
  }) => seat);
  return {...assignment, team:{...team, nodes}};
}
async function api(action, body = {}) {
  const request = action === "preview" || action === "update" ? editableDraft(body) : body;
  const {ok, status, data} = await ApolloProjects.request(action, request);
  if (action === "tools-list" && status === 404) {
    throw Error("This editor server predates the tool catalog. Save any open drafts, then reopen the editor from the updated CLI.");
  }
  if (!ok) throw Error(data.error || "Request failed");
  return data;
}
const planning = ApolloPlanning.bind(api, () => selected, () => catalog.planning_limits,
  () => catalog.shared_guidance || []);
const taskPanel = ApolloTasks.bind(api, () => draft, () => dirty || busy || planning.isDirty() || planning.isBusy(),
  () => planning.leavePreview());
const issueIntake = ApolloIssueWorkflow.bindIntake(api, {
  project: () => $("project-name").textContent || catalog.project,
  assignment: () => draft?.id,
  refreshAssignments: () => work(async () => {
    await refreshCatalog();
    if (!draft && catalog.tickets.length) accept(await api("get", {id: catalog.tickets[0].id}));
  }),
  selectAssignment: (id, dismiss) => {
    if (id === draft?.id && (dirty || planning.isDirty())) {
      dismiss();
      $("tickets").focus();
      return;
    }
    if (discard()) work(async () => {
      const next = await api("get", {id});
      dismiss();
      accept(next);
      $("subtitle").focus();
      say("");
    });
  },
});
function status() {
  $("status").textContent = dirty ? "Unsaved draft" : "Saved · revision " + draft.revision;
  $("save").hidden = !dirty;
  $("save").disabled = !dirty || busy;
  $("execution-open").disabled = busy;
  $("execution-open").classList.toggle("primary", !dirty);
  $("team-facts").textContent = counted(nodes().length, "seat") +
    " · " + counted(draft.team.slots, "parallel slot");
  planning.sync(draft, dirty, catalog.tools);
}
function changed() { dirty = true; status(); }
function accept(value) {
  if (draft?.id !== value.id) {
    selected = null;
    selectionTrigger = null;
    $("add-seat").open = $("find-seat").open = false;
    boardView = "crew"; graphState = {};
  }
  const changedAssignment = draft?.id !== value.id;
  draft = value; dirty = false;
  if (changedAssignment && typeof guidedMode !== "undefined") {
    setupOptions(false);
    guidedMode = false; editingGoal = false;
    goalPanel.hidden = true;
    $("start").hidden = true;
    $("guided-steps").hidden = !guidedMode;
  }
  $("tickets").value = draft.id;
  sessionStorage.setItem(ApolloProjects.key("builder-assignment"), draft.id);
  rememberNavigation("builder-assignment", draft.id);
  if (!seat(selected)) selected = null;
  render();
}
async function refreshCatalog() {
  const [project, tools, integrations] = await Promise.all([api("list"), api("tools-list"),
    api("runs-integrations").catch(() => null)]);
  catalog = {...project, tools, integrations};
  updateIntegrationHints(integrations);
  $("tickets").replaceChildren(...catalog.tickets.map(t => new Option(t.title, t.id)));
  if (!catalog.tickets.length) $("tickets").add(new Option("No saved assignments", ""));
  $("tickets").disabled = !catalog.tickets.length;
  if (draft) {
    $("tickets").value = draft.id;
    planning.sync(draft, dirty, catalog.tools);
  }
}
function discard() {
  return !(dirty || planning.isDirty()) || window.confirm("Discard the unsaved changes to this assignment or plan?");
}
function lock(value) {
  busy = value;
  $("editor").inert = value;
  document.querySelector(".assignment-bar").inert = value || !catalog;
  document.querySelector(".setup-nav").inert = value || !catalog;
  $("reload").disabled = value;
  if (draft) status();
}
async function work(fn) {
  if (busy) return;
  lock(true);
  try { await fn(); } catch (err) { say(err.message); }
  finally { lock(false); }
}
function modal(title, action, build, submit) {
  dialogTrigger = document.activeElement;
  $("dialog-title").textContent = title; $("confirm").textContent = action;
  $("fields").replaceChildren(); $("dialog-error").textContent = "";
  build($("fields")); submitDialog = submit; $("dialog").showModal();
}
$("close").onclick = () => $("dialog").close();
$("dialog").oncancel = e => { if ($("confirm").disabled) e.preventDefault(); };
$("form").onsubmit = async event => {
  event.preventDefault();
  if ($("confirm").disabled) return;
  $("confirm").disabled = $("close").disabled = true;
  try {
    const destination = await submitDialog();
    $("dialog").close();
    if (destination) destination.focus();
    else if (!dialogTrigger.isConnected) focusSeat();
  }
  catch (err) { $("dialog-error").textContent = err.message; }
  finally { $("confirm").disabled = $("close").disabled = false; }
};
function newTicket(startingProfile = "") {
  if (!discard()) return;
  let title, criteria, profile;
  modal("New assignment", "Create assignment", area => {
    title = input(area, "Title", "", () => {}); title.required = true; title.maxLength = 180;
    criteria = input(area, "Acceptance criteria", "", () => {}, true);
    profile = field(area, "Start from profile", select([["", "Project starting team"], ...catalog.profiles.map(p => [p,p])], startingProfile));
    area.append(element("p", "The profile supplies the starting seats, context choices, runtime and tool pins.", "hint"));
  }, async () => {
    const result = await api("create", {title:title.value, criteria:criteria.value, profile:profile.value || null});
    accept(result); await refreshCatalog(); say("");
    return $("subtitle");
  });
}
$("new").onclick = $("start").onclick = () => newTicket();
$("tickets").onchange = () => {
  const id = $("tickets").value;
  if (draft) $("tickets").value = draft.id;
  if (discard()) work(async () => { accept(await api("get", {id})); say(""); });
};
$("save").onclick = async () => {
  const moveFocus = document.activeElement === $("save");
  await work(async () => {
    const saved = await api("update", draft);
    editingGoal = false;
    accept(saved); await refreshCatalog(); say("");
  });
  if (moveFocus && document.activeElement === document.body) {
    const planTarget = $("execution-editor").hidden ? $("execution-open") : $("execution-heading");
    (dirty ? $("save") : planTarget).focus();
  }
};
$("reload").onclick = () => {
  if (discard()) work(async () => {
    const saved = await api("get", {id:draft.id});
    planning.reset();
    accept(saved); say("");
  });
};
window.addEventListener("beforeunload", event => {
  if (dirty || planning.isDirty()) { event.preventDefault(); event.returnValue = ""; }
});
$("title").oninput = () => { draft.title = $("title").value; renderBrief(); changed(); };
$("criteria").oninput = () => { draft.criteria = $("criteria").value; renderBrief(); changed(); };
$("templates").onclick = () => {
  let name;
  modal("Save team as profile", "Save profile", area => {
    area.append(element("p", "Uses the saved team’s context, instructions, runtime and tool pins as profile defaults. Typed architecture retains seat dependencies and channels; criteria, notes, scope and job-specific exchanges stay with this assignment.", "hint"));
    name = input(area, "Profile name", "", () => {}); name.required = true; name.maxLength = 80;
  }, async () => {
    if (dirty) throw Error("Save the draft before saving a profile.");
    const result = await api("save-profile", {id:draft.id, revision:draft.revision, name:name.value});
    profileChoice = result.name;
    await refreshCatalog(); say("Profile saved. Choose it when creating an assignment.");
  });
};
function addDifference(rows, label, before, after) {
  if (before !== after) rows.push([label, before || "None", after || "None"]);
}
function runtimeDifferences(rows, before, after, prefix = "") {
  for (const key of runtime) {
    addDifference(rows, prefix + key, before[key], after[key]);
  }
}
function describeContext(node) {
  if (contextRoute(node) === sourceBlind) return "Source-blind acceptance only";
  return describeContextGroups(contextFor(node));
}
function describeContextGroups(groups) {
  if (groups.length === optionalGroups().length) return "All optional input groups";
  return groups.map(key => ApolloReadiness.contextLabels[key]).join(", ") || "Required job context only";
}
function customizationLabel(setting) {
  const labels = {add:"Add to default", replace:"Replace default"};
  return labels[setting?.mode] || "Use default";
}
function profileComparison(before, after, label = "Compare with draft") {
  const section = element("details", undefined, "profile-comparison");
  const oldSeats = new Map(before.nodes.map(n => [n.id,n]));
  const newSeats = new Map(after.nodes.map(n => [n.id,n]));
  const describe = (map, id) => map.has(id) ? display(map.get(id)) : "";
  const toolLabel = pins => [...(pins || [])].sort().join(", ");
  const jobs = (map, needs) => [...(needs || [])].sort().map(id => describe(map, id)).join(", ");
  const changes = element("div", undefined, "profile-changes");
  function group(name, rows) {
    if (!rows.length) return;
    const box = element("section", undefined, "profile-change");
    const list = element("dl");
    for (const [label, from, to] of rows) {
      list.append(element("dt", label));
      const value = element("dd");
      value.append(element("span", from, "change-from"), element("span", " → "), element("span", to, "change-to"));
      list.append(value);
    }
    box.append(element("h4", name), list);
    changes.append(box);
  }
  const totals = [];
  addDifference(totals, "Seats", String(before.nodes.length), String(after.nodes.length));
  addDifference(totals, "Parallel slots", String(before.slots), String(after.slots));
  addDifference(totals, "Typed architecture", JSON.stringify(before.architecture || null), JSON.stringify(after.architecture || null));
  runtimeDifferences(totals, before.defaults, after.defaults, "Default ");
  group("Team", totals);
  for (const role of roles) {
    const roleChanges = [];
    runtimeDifferences(roleChanges, before.role_defaults[role] || {}, after.role_defaults[role] || {});
    group(labels[role] + " defaults", roleChanges);
  }
  const ids = new Set([...oldSeats.keys(), ...newSeats.keys()]);
  for (const id of ids) {
    const old = oldSeats.get(id), next = newSeats.get(id);
    const rows = [];
    let label;
    if (old && next) {
      const naming = {id:"Role ID", custom:"Custom name", generated:"Generated name"};
      addDifference(rows, "Name", display(old), display(next));
      addDifference(rows, "Naming", naming[old.name_mode], naming[next.name_mode]);
      addDifference(rows, "Role", roleLabel(old), roleLabel(next));
      for (const [key, label] of Object.entries({required_input:"Required input",check_tool:"Required check tool",
        max_jobs:"Maximum tasks per seat",max_attempts_per_job:"Maximum attempts per task"})) {
        addDifference(rows, label, old.custom_role?.[key], next.custom_role?.[key]);
      }
      addDifference(rows, "Job restriction", old.custom_role?.binding, next.custom_role?.binding);
      addDifference(rows, "Custom behaviors", (old.custom_role?.behaviors || []).join(", "), (next.custom_role?.behaviors || []).join(", "));
      label = display(old) + " · " + labels[old.role];
    } else {
      addDifference(rows, "Seat", old ? labels[old.role] : "", next ? labels[next.role] : "");
      label = (next ? "Add " : "Remove ") + display(next || old);
    }
    if (old?.parent !== next?.parent)
      addDifference(rows, "Reports to", describe(oldSeats, old?.parent), describe(newSeats, next?.parent));
    const instructions = node => {
      if (!node || contextRoute(node) === sourceBlind) return "";
      const effective = instructionsFor(node);
      return (old && next) || effective !== roleInstructions(node) ? effective : "";
    };
    const previousInstructions = instructions(old);
    const nextInstructions = instructions(next);
    addDifference(rows, "Effective instructions", previousInstructions, nextInstructions);
    addDifference(rows, ApolloReadiness.contextLabels.assignment_note, old?.note || "", next?.note || "");
    addDifference(rows, "Assignment scope", old?.scope || "", next?.scope || "");
    const previousContext = old && describeContext(old);
    const nextContext = next && describeContext(next);
    if (old?.context || next?.context || old?.context_override || next?.context_override ||
        old?.context_mode || next?.context_mode)
      addDifference(rows, "Seat context", previousContext, nextContext);
    if (old && next) {
      addDifference(rows, "Context customization", customizationLabel(old.context_override), customizationLabel(next.context_override));
      if (defaultSource(old, "context") !== defaultSource(next, "context"))
        addDifference(rows, "Context default source", defaultSourceLabel(old, "context"), defaultSourceLabel(next, "context"));
      if (old.context_override || next.context_override || previousContext === nextContext)
        addDifference(rows, "Context default", describeContextGroups(contextDefault(old)), describeContextGroups(contextDefault(next)));
      addDifference(rows, "Instructions customization", customizationLabel(old.instructions_override), customizationLabel(next.instructions_override));
      if (defaultSource(old, "instructions") !== defaultSource(next, "instructions"))
        addDifference(rows, "Instructions default source", defaultSourceLabel(old, "instructions"), defaultSourceLabel(next, "instructions"));
      if (old.instructions_override || next.instructions_override || previousInstructions === nextInstructions)
        addDifference(rows, "Instructions default", instructionsDefault(old), instructionsDefault(next));
    }
    if ([...(old?.needs || [])].sort().join(",") !== [...(next?.needs || [])].sort().join(","))
      addDifference(rows, "Job dependencies", jobs(oldSeats, old?.needs), jobs(newSeats, next?.needs));
    addDifference(rows, "Shared guidance", (old?.guidance || []).map(guidanceLabel).join("; "),
      (next?.guidance || []).map(guidanceLabel).join("; "));
    addDifference(rows, "Permitted tools", toolLabel(old?.tools), toolLabel(next?.tools));
    runtimeDifferences(rows, old?.settings || {}, next?.settings || {}, "Runtime override · ");
    group(label, rows);
  }
  const count = changes.querySelectorAll("dt").length;
  section.append(element("summary", label + " · " + counted(count, "change")));
  section.append(count ? changes : element("p", "The team settings match.", "hint"));
  return section;
}
function renderProfile(name, team) {
  const area = $("profile-content");
  const heading = element("div", undefined, "profile-heading");
  heading.append(element("h3", name),
    element("p", counted(team.nodes.length, "seat") + " · " + counted(team.slots, "parallel slot"), "hint"));
  area.append(heading);
  if (team.architecture) area.append(element("p", "Typed architecture · " + counted(team.architecture.groups.length,"group") + " · " + counted(team.architecture.edges.length,"channel"), "hint"));
  if (team.nodes.length) {
    const names = new Map(team.nodes.map(n => [n.id,display(n)]));
    const roster = element("ul", undefined, "profile-roster");
    for (const node of team.nodes) {
      const card = element("li");
      const text = element("div");
      text.append(element("small", roleLabel(node)), element("strong", display(node)));
      if (node.parent) text.append(element("small", "Reports to " + names.get(node.parent)));
      const {harness} = runtimeFor(team, node);
      if (harness) text.append(element("small", "Harness · " + harness));
      if (contextRoute(node) === sourceBlind || contextFor(node).length !== optionalGroups().length)
        text.append(element("small", describeContext(node)));
      if (node.tools?.length) text.append(element("small", node.tools.join(", ")));
      card.append(identity(node), text); roster.append(card);
    }
    area.append(roster);
  } else {
    area.append(element("p", "Checks only. This profile has no agent seats.", "profile-no-seats"));
  }
  if (draft) area.append(profileComparison(draft.team, team));
  const effective = element("details", undefined, "profile-comparison");
  effective.append(element("summary", "Effective capability preview"),
    element("p", "Requested profile settings are not native observations or job grants.", "hint"));
  for (const node of team.nodes) {
    const settings = runtimeFor(team, node);
    const route = catalog.integrations?.harnesses.find(item => item.harness === settings.harness);
    const info = element("div", undefined, "profile-change");
    info.append(element("h4", display(node)), element("p", ["Harness: " + (settings.harness || "Not selected"),
      "Provider: " + (settings.provider || "Native/default unresolved"), "Model: " + (settings.model || "Native/default unresolved"),
      "Effort: " + (settings.reasoning || "Native/default unresolved")].join(" · ")),
      element("p", route?.reason || "No current route observation."),
      element("p", "Apollo guidance: " + defaultSourceLabel(node, "instructions") + " · " + customizationLabel(node.instructions_override)),
      element("p", "Shared team/seat guidance: " + [...new Set([...(team.guidance || []), ...(node.guidance || [])])].map(guidanceLabel).join("; ")),
      element("p", "Native instruction precedence, tool visibility and actual account/model remain unknown."),
      element("p", "Tool pins: " + (node.tools?.join(", ") || "None") + " · Job authorization not granted"));
    effective.append(info);
  }
  area.append(effective);
  const alternatives = catalog.profiles.filter(other => other !== name);
  if (alternatives.length) {
    const comparison = element("details", undefined, "profile-comparison");
    comparison.append(element("summary", "Compare with another saved or built-in profile"));
    const field = element("label", "Comparison profile", "field");
    const choice = element("select");
    choice.setAttribute("aria-label", "Comparison profile");
    choice.append(new Option("Choose a profile…", ""), ...alternatives.map(other => new Option(other, other)));
    const output = element("div");
    let comparisonRequest = 0;
    choice.onchange = async () => {
      const request = ++comparisonRequest;
      const other = choice.value;
      output.replaceChildren();
      if (!other) return;
      output.textContent = "Loading comparison…";
      try {
        const {team:otherTeam} = await api("export", {name:other});
        const {team:baseline} = await api("preview", {
          id:draft?.id || "profile", title:draft?.title.trim() || "Profile preview", criteria:"", team:otherTeam
        });
        if (request !== comparisonRequest || !comparison.isConnected || !profileDialog.open) return;
        const result = profileComparison(baseline, team, "Compare with " + other);
        result.open = true;
        output.replaceChildren(result);
      } catch (error) {
        if (request === comparisonRequest && comparison.isConnected) output.textContent = error.message;
      }
    };
    field.append(choice); comparison.append(field, output); area.append(comparison);
  }
}
async function showProfile(name) {
  const request = ++profileRequest;
  profileChoice = name; profilePreview = null;
  $("profile-apply").disabled = true;
  $("profile-content").replaceChildren();
  $("profile-status").textContent = "Loading " + name + "…";
  for (const card of $("profile-list").querySelectorAll(".profile-card"))
    card.setAttribute("aria-pressed", String(card.dataset.profile === name));
  try {
    const {team} = await api("export", {name});
    const candidate = (await api("preview", {
      id:draft?.id || "profile", title:draft?.title.trim() || "Profile preview", criteria:"", team
    })).team;
    if (request !== profileRequest) return;
    if (!draft) {
      for (const node of candidate.nodes) if (node.name_mode === "generated") node.display_name = node.id;
    }
    renderProfile(name, candidate);
    $("profile-view").scrollTop = 0;
    $("profile-status").textContent = "";
    profilePreview = candidate;
    $("profile-apply").disabled = false;
  } catch (err) {
    if (request === profileRequest) $("profile-status").textContent = err.message;
  }
}
const profileDialog = $("profile-dialog");
let applyingProfile = false;
$("apply-profile").onclick = async () => {
  if (!catalog) return;
  const request = ++profileRequest;
  const list = $("profile-list");
  list.replaceChildren();
  $("profile-content").replaceChildren();
  $("profile-status").textContent = "Loading profiles…";
  $("profile-apply").disabled = true;
  $("profile-apply").textContent = draft ? "Replace team in draft" : "Start assignment";
  $("profile-impact").textContent = draft ?
    "Replaces team members, scope, context, runtimes and tools in this draft. Your brief stays." :
    "Start a new assignment with this team.";
  $("configuration-library").open = false;
  profileDialog.showModal();
  try {
    const profiles = await api("profile-library");
    if (request !== profileRequest || !profileDialog.open) return;
    catalog.profiles = profiles.map(profile => profile.name);
    let group;
    for (const {name, built_in, seats, slots, cast} of [...profiles].sort((a,b) => Number(a.built_in)-Number(b.built_in))) {
      if (group !== built_in) { group = built_in; list.append(element("h3", built_in ? "Built-in" : "User-defined", "journey-section-label")); }
      const card = button("", () => showProfile(name));
      card.className = "profile-card";
      card.dataset.profile = name;
      card.setAttribute("aria-controls", "profile-content");
      const marks = element("span", undefined, "profile-marks");
      if (cast.length) marks.append(...cast.map(identity));
      else {
        const mark = element("span", "✓", "check-mark");
        mark.setAttribute("aria-hidden", "true");
        marks.append(mark);
      }
      card.append(marks, element("small", built_in ? "Built-in" : "Saved"),
        element("strong", name), element("small", counted(seats, "seat") + " · " + counted(slots, "slot")));
      if (built_in) card.append(element("small", presets[name], "profile-purpose"));
      list.append(card);
    }
    if (!profiles.some(profile => profile.name === profileChoice)) profileChoice = profiles[0].name;
    if (document.activeElement === $("profile-close"))
      Array.from(list.children).find(card => card.dataset.profile === profileChoice)?.focus();
    showProfile(profileChoice);
  } catch (err) {
    if (request === profileRequest) $("profile-status").textContent = err.message;
  }
};
$("profile-close").onclick = () => { if (!versionBusy) profileDialog.close(); };
profileDialog.oncancel = event => { if (applyingProfile || versionBusy) event.preventDefault(); };
profileDialog.onclose = () => {
  // A close can be dispatched after another dialog has already opened.
  if (!profileDialog.open) ++profileRequest;
};
$("profile-apply").onclick = async () => {
  if (!profilePreview || applyingProfile || versionBusy) return;
  if (!draft) {
    profileDialog.close();
    newTicket(profileChoice);
    return;
  }
  applyingProfile = true;
  $("profile-apply").disabled = $("profile-close").disabled = true;
  $("profile-list").inert = true;
  try {
    const result = await api("preview", {...draft, team:profilePreview});
    draft.team = result.team;
    selected = null;
    changed(); render();
    say(profileChoice + " is in the draft. Save the draft to keep these changes.");
    profileDialog.close();
    $("save").focus();
  } catch (err) {
    $("profile-status").textContent = err.message;
  } finally {
    $("profile-list").inert = false;
    applyingProfile = false;
    $("profile-apply").disabled = $("profile-close").disabled = false;
  }
};
function reachableSeats(id, linked) {
  const found = new Set([id]);
  const pending = [id];
  while (pending.length) {
    const from = pending.pop();
    for (const node of nodes()) {
      if (!found.has(node.id) && linked(node, from)) {
        found.add(node.id);
        pending.push(node.id);
      }
    }
  }
  return found;
}
function parentChoices(id) {
  const exclude = reachableSeats(id, (node, parent) => node.parent === parent);
  const choices = nodes().filter(n => (typedGraph() || manager(n)) && !exclude.has(n.id)).map(n => [n.id, display(n)]);
  return typedGraph() ? [["", "No reporting parent"], ...choices] : choices;
}
function add(role, parent) {
  const maxSeats = catalog.planning_limits.seats;
  if (nodes().length >= maxSeats) { say("This team already has " + maxSeats + " seats."); return; }
  const id = ApolloGraph.appendSeat(draft.team,role,parent);
  $("add-seat").open = false;
  selected = id; selectionTrigger = null; changed(); render(); focusSeat();
}
function addAtSelection(role) {
  const current = seat(selected);
  const parent = manager(current) ? current.id : current && current.parent;
  add(role, typedGraph() || role === "coordinator" ? null : parent || coordinator().id);
}
function reparent(id, parent, fromInspector = false) {
  const node = seat(id);
  if (!node || (!typedGraph() && node.role === "coordinator") || !parentChoices(id).some(([key]) => key === parent)) {
    say("Choose a manager outside this seat's own branch."); return;
  }
  parent = parent || null;
  if (node.parent === parent && selected === id) return;
  if (selected !== id) selectionTrigger = null;
  node.parent = parent; selected = id; changed(); tree(); inspect();
  if (fromInspector) $("reports-to").focus(); else focusSeat();
}
function removeRole(role, initial) {
  const candidates = nodes().filter(n => n.role === role);
  if (!candidates.length) return;
  let choose, replacement, info;
  modal("Remove a " + labels[role].toLowerCase(), "Remove member", area => {
    choose = field(area, "Member to remove", select(candidates.map(n => [n.id,display(n)]), initial || candidates[0].id));
    replacement = field(area, "Move direct reports to", select([], ""));
    info = element("p", "", "hint"); area.append(info);
    function sync() {
      const node = seat(choose.value);
      const children = nodes().filter(n => n.parent === node.id);
      replacement.replaceChildren(...parentChoices(node.id).map(([k,v]) => new Option(v,k)));
      replacement.value = node.parent || ""; replacement.disabled = !children.length;
      const dependents = nodes().filter(n => n.needs.includes(node.id));
      info.textContent = "Direct reports: " + (children.map(display).join(", ") || "none") +
        ". Dependency removed from: " + (dependents.map(display).join(", ") || "none") + ".";
    }
    choose.onchange = sync; sync();
  }, () => {
    const removed = seat(choose.value);
    if (ApolloGraph.references(draft.team, removed.id)) throw Error("Remove the seat’s explicit group, channel and observer references in Architecture first.");
    for (const n of nodes()) {
      if (n.parent === removed.id) n.parent = replacement.value || null;
      n.needs = n.needs.filter(id => id !== removed.id);
    }
    draft.team.nodes = nodes().filter(n => n.id !== removed.id);
    if (selected === removed.id) selected = removed.parent;
    changed(); render();
  });
}
function drag(el, type, key) {
  el.draggable = true;
  el.ondragstart = e => { e.dataTransfer.setData("text/plain", type + "/" + key); e.dataTransfer.effectAllowed = "move"; };
}
function fullPortrait(node) {
  const cached = portraitArt.get(node);
  if (cached) return cached;
  const art = element("span", undefined, "identity full-portrait");
  art.dataset.cast = ApolloCast.styleFor(node);
  art.setAttribute("aria-hidden", "true");
  const canvas = element("canvas");
  canvas.width = 240;
  canvas.height = 224;
  const ctx = canvas.getContext("2d");
  if (ctx) {
    ApolloCast.draw(ctx, node, 120, 205, 2.02, 0, true);
    art.append(canvas);
    portraitArt.set(node, art);
  } else {
    art.textContent = Array.from(display(node)).slice(0, 2).join("").toUpperCase();
  }
  return art;
}
function selectSeat(id, focusInspector, trigger = null) {
  selected = id;
  selectionTrigger = trigger;
  journeyState();
  tree();
  inspect();
  if (focusInspector) $("seat-heading").focus();
  else focusSeat(id, {preventScroll:true});
}
function seatCard(node) {
  const portrait = boardView === "crew";
  const card = button("", event => selectSeat(node.id, !event.detail || matchMedia("(max-width: 999px)").matches));
  card.className = "seat"; card.dataset.id = node.id; card.dataset.role = node.role;
  card.setAttribute("aria-pressed", String(selected === node.id));
  card.setAttribute("aria-controls", "seat-inspector");
  const content = element("span", undefined, "seat-content");
  content.append(element("strong", display(node)), element("small", roleLabel(node), "seat-role"));
  if (!portrait) {
    if (node.parent) content.append(element("small", "Reports to " + display(seat(node.parent)), "deep-parent"));
    if (node.scope) content.append(element("small", node.scope, "seat-scope"));
    if (node.needs.length) {
      const dependencies = "Needs " + node.needs.map(id => display(seat(id))).join(", ");
      content.append(element("small", dependencies, "seat-deps"));
    }
    const {harness} = runtimeFor(draft.team, node);
    if (harness) content.append(element("small", harness, "seat-harness"));
  }
  card.append(portrait ? fullPortrait(node) : identity(node), content);
  if (!typedGraph() && node.role !== "coordinator") drag(card, "seat", node.id);
  if (!typedGraph() && manager(node)) {
    card.ondragover = e => { e.preventDefault(); card.classList.add("over"); };
    card.ondragleave = () => card.classList.remove("over");
    card.ondrop = e => {
      e.preventDefault(); card.classList.remove("over");
      const [kind, key] = e.dataTransfer.getData("text/plain").split("/");
      if (kind === "seat") reparent(key, node.id);
      if (kind === "role" && roles.slice(1).includes(key)) add(key, node.id);
    };
  }
  return card;
}
function branch(node) {
  const holder = element("div", undefined, "branch");
  holder.append(seatCard(node));
  const children = nodes().filter(n => n.parent === node.id);
  if (children.length) {
    const row = element("div", undefined, "children");
    row.append(...children.map(branch)); holder.append(row);
  }
  return holder;
}
function crewPortrait() {
  const area = element("div", undefined, "crew");
  const compact = nodes().length <= 4;
  area.classList.toggle("ensemble", compact);
  area.dataset.size = nodes().length;
  const cast = roles.flatMap(role => nodes().filter(n => n.role === role));
  const seats = element("ul", undefined, "crew-seats");
  const items = new Map();
  for (const node of cast) {
    const item = element("li");
    const card = seatCard(node);
    item.append(card);
    items.set(node.id, card);
    seats.append(item);
  }
  area.append(seats);
  const parent = seat(selected)?.parent;
  if (compact && parent) {
    const line = element("canvas", undefined, "report-line");
    line.setAttribute("aria-hidden", "true");
    area.prepend(line);
    const redraw = () => drawReportingLine(line, area, items.get(selected), items.get(parent));
    reportObserver = new ResizeObserver(redraw);
    reportObserver.observe(area);
  }
  return area;
}
function drawReportingLine(canvas, area, source, target) {
  const frame = area.getBoundingClientRect();
  if (!frame.width || !frame.height || !source || !target) return;
  const scale = window.devicePixelRatio || 1;
  canvas.width = Math.round(frame.width * scale);
  canvas.height = Math.round(frame.height * scale);
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  const point = card => {
    const bounds = card.getBoundingClientRect();
    return [bounds.left + bounds.width / 2 - frame.left, bounds.bottom + 3 - frame.top];
  };
  const [x1, y1] = point(source), [x2, y2] = point(target);
  const valley = Math.min(frame.height - 3, Math.max(y1, y2) + 38);
  ctx.scale(scale, scale);
  ctx.strokeStyle = "#a56850";
  ctx.fillStyle = "#8a432f";
  ctx.lineWidth = 2;
  ctx.lineCap = "round";
  ctx.setLineDash([1, 5]);
  ctx.beginPath();
  ctx.moveTo(x1, y1);
  if (Math.abs(x1 - x2) < 16) {
    const side = x1 > frame.width / 2 ? x1 + 80 : x1 - 80;
    ctx.bezierCurveTo(side, y1, side, y2, x2, y2);
  } else {
    ctx.bezierCurveTo(x1, valley, x2, valley, x2, y2);
  }
  ctx.stroke();
  for (const [x, y] of [[x1, y1], [x2, y2]]) {
    ctx.beginPath();
    ctx.arc(x, y, 2.7, 0, Math.PI * 2);
    ctx.fill();
  }
}
function showHandoffs() {
  const area = $("handoffs");
  area.replaceChildren();
  if (!nodes().length) return;
  const list = element("ul", undefined, "handoff-list");
  for (const dependent of nodes().filter(n => n.needs.length)) {
    const row = element("li");
    const sources = dependent.needs.map(seat);
    row.append(element("span", sources.map(display).join(" + "), "handoff-source"));
    const arrow = element("span", "→", "handoff-arrow");
    arrow.setAttribute("aria-hidden", "true");
    row.append(arrow, element("span", display(dependent), "handoff-target"));
    row.setAttribute("aria-label", display(dependent) + " depends on " + sources.map(display).join(", "));
    list.append(row);
  }
  area.append(element("h3", "Task handoffs"), list.childElementCount ? list :
    element("p", "No task dependencies yet. Select a team member to add one."));
}
function tree() {
  reportObserver?.disconnect();
  reportObserver = null;
  const root = coordinator();
  const hierarchy = boardView === "hierarchy";
  const architecture = boardView === "architecture";
  const occupied = nodes().length > 0;
  const area = $("tree");
  const current = seat(selected);
  if (current) $("seat-picker").value = current.id;
  $("canvas").dataset.view = boardView;
  $("board-title").textContent = architecture ? "Custom architecture" : hierarchy ? "Reporting hierarchy" : "The cast";
  $("stage-instruction").textContent = architecture ? "Edit directed connections, roles, groups and observer subscriptions." : hierarchy ? (typedGraph() ? "Select a seat and use its inspector to change reporting." : "Select a team member to edit it. Drag it to a manager to change who it reports to.") :
    "Select a team member to edit its assignment.";
  $("stage-instruction").hidden = !occupied && !architecture || Boolean(current) && !hierarchy && !architecture;
  $("reviewer-count").textContent = counted(nodes().filter(node => node.role === "reviewer").length, "reviewer");
  $("reviewer-count").hidden = !occupied || hierarchy || architecture;
  $("reporting").hidden = hierarchy || architecture || !occupied;
  $("reporting-caption").textContent = current?.parent ?
    display(current) + " reports to " + display(seat(current.parent)) :
    current ? display(current) + (typedGraph() ? " has no reporting parent." : " coordinates the team.") : "";
  $("reporting-caption").classList.toggle("has-line", Boolean(current?.parent) && nodes().length <= 4);
  const full = nodes().length >= catalog.planning_limits.seats;
  $("quick-reviewer").disabled = full;
  $("quick-reviewer").title = full ? "Remove a member before adding a reviewer." : "Add an independent reviewer to the draft";
  if (full) $("reviewer-count").textContent += " · Team full";
  $("crew-view").setAttribute("aria-pressed", String(boardView === "crew"));
  $("work-view").setAttribute("aria-pressed", String(boardView === "work"));
  $("canvas").hidden = boardView === "work";
  $("work-dependencies").hidden = boardView !== "work";
  $("hierarchy-view").setAttribute("aria-pressed", String(hierarchy));
  $("architecture-view").setAttribute("aria-pressed", String(architecture));
  if (architecture) {
    graphHistory.sync(draft.id + ":" + draft.revision, draft.team);
    const editor = element("div", undefined, "graph-editor");
    area.replaceChildren(editor);
    const previewTeam = async team => {
      const result = await api("preview", {...draft, team});
      draft.team = result.team;
      if (!seat(selected)) selected = null;
      return draft.team;
    };
    const apply = team => work(async () => {
      const before = draft.team;
      graphHistory.record(before, await previewTeam(team));
      changed(); render(); say("Architecture validated. Save the assignment to retain it.");
    });
    const move = direction => work(async () => {
      if (await graphHistory.move(direction, draft.team, previewTeam)) { changed(); render(); }
    });
    ApolloGraph.render(editor, draft.team, {state:graphState, roles, labels, name:display, selected, choose:id=>selectSeat(id,true),
      apply, report:say, undo:()=>move("undo"), redo:()=>move("redo"), canUndo:graphHistory.canUndo(), canRedo:graphHistory.canRedo()});
  } else if (typedGraph() && hierarchy && occupied) {
    area.replaceChildren(...nodes().filter(n => n.parent === null).map(branch));
  } else area.replaceChildren(occupied ? (hierarchy ? branch(root) : crewPortrait()) :
    element("p", "Checks only · no agent seats", "crew-empty"));
  showHandoffs();
  $("handoffs").hidden = boardView === "work";
  renderWorkDependencies();
}
function renderSeatPicker() {
  const picker = $("seat-picker");
  const preferred = selected || picker.value;
  const groups = roles.map(role => {
    const group = element("optgroup"); group.label = labels[role];
    for (const node of nodes().filter(n => n.role === role)) {
      group.append(new Option(display(node) === node.id ? node.id : display(node) + " (" + node.id + ")", node.id));
    }
    return group;
  }).filter(group => group.childElementCount);
  picker.replaceChildren(...groups);
  if (seat(preferred)) picker.value = preferred;
  $("find-seat").hidden = !groups.length;
}
function focusSeat(id = selected, options) {
  const card = Array.from($("tree").querySelectorAll(".seat")).find(el => el.dataset.id === id);
  if (card) card.focus(options);
}
function showBoard(view) {
  boardView = view;
  journeyState();
  tree();
  $("canvas").scrollTo(0, 0);
}
$("crew-view").onclick = () => showBoard("crew");
$("hierarchy-view").onclick = () => showBoard("hierarchy");
$("architecture-view").onclick = () => showBoard("architecture");
$("work-view").onclick = async () => { showBoard("work"); if (!dirty && !planning.snapshot().loaded) await planning.openForWork(); };
$("quick-reviewer").onclick = () => addAtSelection("reviewer");
$("edit-picked-seat").onclick = () => {
  const id = $("seat-picker").value;
  const menu = $("find-seat");
  menu.open = false;
  if (seat(id)) selectSeat(id, true, menu.querySelector("summary"));
};
$("find-seat").ontoggle = () => {
  if ($("find-seat").open) {
    $("add-seat").open = false;
    renderSeatPicker();
  }
};
$("add-seat").ontoggle = () => { if ($("add-seat").open) $("find-seat").open = false; };
for (const id of ["add-seat", "find-seat"]) {
  const menu = $(id);
  menu.addEventListener("keydown", event => {
    if (event.key !== "Escape" || !menu.open) return;
    event.preventDefault();
    menu.open = false;
    menu.querySelector("summary").focus();
  });
  document.addEventListener("click", event => {
    if (!menu.contains(event.target)) menu.open = false;
  });
}
$("close-seat").onclick = () => {
  const previous = selected;
  selected = null; tree(); inspect();
  if (selectionTrigger?.isConnected) selectionTrigger.focus();
  else focusSeat(previous);
  selectionTrigger = null;
};
function renderCounts() {
  const area = $("counts"); area.replaceChildren();
  for (const [role, label] of [["reviewer","Reviewers"], ["sub-orchestrator","Sub-orchestrators"]]) {
    const n = nodes().filter(s => s.role === role).length;
    const step = element("div", undefined, "step");
    const minus = button("−", () => removeRole(role)), plus = button("+", () => addAtSelection(role));
    minus.setAttribute("aria-label", "Fewer " + label.toLowerCase());
    plus.setAttribute("aria-label", "More " + label.toLowerCase());
    minus.disabled = !n; plus.disabled = (!typedGraph() && !nodes().length) || nodes().length >= catalog.planning_limits.seats;
    if (minus.disabled) minus.title = "None to remove";
    if (plus.disabled) plus.title = !nodes().length ? "Add a coordinator first." : "Team full. Remove a member first.";
    step.append(element("span", label), minus, element("strong", n), plus); area.append(step);
  }
  const maxSlots = catalog.planning_limits.slots;
  const label = element("label", "Parallel slots per run ", "step"), slots = element("input");
  slots.type = "number"; slots.min = 1; slots.max = maxSlots; slots.value = draft.team.slots;
  slots.onchange = () => {
    if (!slots.checkValidity() || !Number.isInteger(slots.valueAsNumber)) {
      say("Choose between 1 and " + maxSlots + " parallel slots.");
      slots.value = draft.team.slots;
      return;
    }
    draft.team.slots = slots.valueAsNumber; changed();
  };
  label.append(slots); area.append(label);
}
let runtimeListId = 0;
function updateIntegrationHints(data) {
  if (!catalog) return;
  catalog.integrations = data;
  for (const area of document.querySelectorAll("[data-runtime-fields]")) area.refreshRuntimeHints?.();
}
function runtimeFields(area, settings, inherited, onChange = () => {}) {
  const lists = {};
  area.dataset.runtimeFields = "true";
  const guidance = element("p", undefined, "runtime-hint");
  guidance.id = "runtime-guidance-" + (++runtimeListId);
  const choices = () => [...(catalog.integrations?.harnesses || []), ...(catalog.integrations?.direct_routes || [])];
  function optionsFor(key, entries) {
    if (!lists[key]) return;
    lists[key].replaceChildren(...entries.map(([value, label]) => new Option(label, value)));
  }
  const job = select([["harness", "Report"], ["edit", "Scoped edit"]], "harness");
  const checkResult = element("p", "", "runtime-hint");
  checkResult.setAttribute("role", "status");
  checkResult.dataset.runtimeCheckResult = "true";
  let checkGeneration = 0;
  const declarations = element("p", "", "runtime-hint");
  job.onchange = () => refreshHints();
  const checkButton = button("Check request", async () => {
    const generation = ++checkGeneration;
    const effective = {...inherited, ...settings};
    const request = Object.fromEntries(runtime.filter(key => effective[key]).map(key => [key, effective[key]]));
    checkButton.disabled = true;
    checkResult.textContent = "Checking route metadata…";
    try {
      const result = await api("runs-integration-runtime", {settings:request, job_kind:job.value, include_declarations:true});
      if (generation !== checkGeneration || !area.isConnected) return;
      const reason = [result.settings_reason, result.route_reason].filter(Boolean).join(" ");
      const row = choices().find(item => item.harness === result.harness);
      const mismatch = row?.version_compatibility === "mismatch" && row.version_stamp === result.executable_revision &&
        row.expected_version === result.expected_version && row.protocol === result.protocol;
      checkResult.textContent = (result.status === "blocked" ? "Blocked: " + reason : mismatch ?
        "Blocked by the last observed version mismatch. Recheck in Integrations." : "Request compatible; local checks and approval still required.") +
        " " + result.note;
      const models = result.model_declarations?.models || [];
      optionsFor("model", models.map(item => [item.model, "Declared · " + item.sources.map(source => source.id).join(", ") + " · unverified"]));
      declarations.textContent = models.length ? "Model suggestions from previously inspected sources only; not available-model or provider entitlement evidence." +
        (result.model_declarations.truncated ? " Showing the first 32." : "") : result.model_declarations?.state === "unavailable" ? "Retained model declarations unavailable. Refresh Integrations." : "No current compatible model declarations inspected. Enter a known native model ID or use the route default.";
    } catch (error) {
      if (generation === checkGeneration && area.isConnected) checkResult.textContent = "Could not check the requested runtime. Refresh Integrations and try again.";
    } finally {
      if (generation === checkGeneration && area.isConnected) checkButton.disabled = false;
    }
  });
  checkButton.dataset.runtimeCheck = "true";
  function refreshHints() {
    const harness = settings.harness || inherited.harness;
    const row = choices().find(item => item.harness === harness);
    optionsFor("harness", choices().map(item => [item.harness, item.label + " · " +
      (item.version_compatibility === "mismatch" ? "version incompatible" :
       item.state === "check-required" ? "checks required" : item.state === "host-blocked" ? "host blocked" :
        item.state === "discovery-only" ? "execution pending" : item.state === "missing" ? "not detected" : "check setup")]));
    // These suggestions come from the same route validator as dispatch, not a
    // native model/effort catalog. Preserve overrides even when unsupported.
    const contract = row?.runtime_contract;
    optionsFor("provider", (contract?.providers || []).map(value => [value, value]));
    optionsFor("reasoning", (contract?.reasoning || []).map(value => [value, value]));
    guidance.textContent = !harness ? "Choose a harness or inherit a team setting. No provider or model will be selected for you." :
      (row ? row.reason : "This runtime has not been recognized by local discovery.") +
      (row?.version_compatibility === "mismatch" ? " The observed version is incompatible with the current route pin." : "") +
      (contract ? " Provider: " + contract.providers.join(", ") + (contract.provider_required ? " (explicit selection required)." : " (route default if omitted).") +
        " Model format: " + contract.model_format + "." +
        (contract.reasoning.length ? " Reasoning values are request options, not verified capabilities." : " Explicit reasoning is unsupported.") : "") +
      " Native model lists are not queried; requested settings still require job readiness checks.";
    checkGeneration++;
    checkResult.textContent = "";
    declarations.textContent = "";
    optionsFor("model", []);
    checkButton.disabled = false;
  }
  for (const key of runtime) {
    const el = input(area, key[0].toUpperCase() + key.slice(1), settings[key], val => {
      if (val.trim()) settings[key] = val; else delete settings[key];
      changed();
      if (boardView === "hierarchy") tree();
      refreshHints();
      onChange();
    });
    el.maxLength = 160; el.placeholder = inherited[key] || "Use runtime default";
    el.dataset.setting = key;
    el.setAttribute("aria-describedby", guidance.id);
    {
      const list = element("datalist");
      list.id = guidance.id + "-" + key;
      el.setAttribute("list", list.id);
      lists[key] = list;
      area.append(list);
    }
  }
  area.append(guidance);
  field(area, "Check job type", job);
  const integrations = button("Manage integrations", () => $("integrations-setup").click());
  integrations.dataset.manageIntegrations = "";
  area.append(checkButton, checkResult, declarations, integrations);
  // Effective inheritance may change while the inspector stays open.
  area.refreshRuntimeHints = values => { if (values !== undefined) inherited = values; refreshHints(); };
  refreshHints();
}
function showRuntime(node) {
  const list = $("seat-runtime");
  if (!list) return;
  const teamSettings = draft.team.defaults;
  const roleSettings = draft.team.role_defaults[node.role] || {};
  const effective = runtimeFor(draft.team, node);
  list.closest(".seat-overrides")?.refreshRuntimeHints?.({...teamSettings, ...roleSettings});
  list.replaceChildren();
  for (const key of runtime) {
    const source = node.settings[key] ? "Seat override" : roleSettings[key] ? labels[node.role] + " default" :
      teamSettings[key] ? "Team default" : "Runtime default";
    const item = element("div");
    const value = element("dd");
    value.append(element("strong", effective[key] || "Automatic"), element("small", source));
    item.append(element("dt", key[0].toUpperCase() + key.slice(1)), value);
    list.append(item);
    $("inspector").querySelector(`[data-setting="${key}"]`).placeholder =
      roleSettings[key] || teamSettings[key] || "Use runtime default";
  }
}
function guidanceLabel(ref) {
  const item = (catalog?.shared_guidance || []).find(resource => resource.ref === ref);
  return item ? `${item.name} · ${item.kind} · ${item.origin} (${item.state})` : `${ref} · unresolved local reference`;
}
function guidanceDependencies(info) {
  const count = (value, noun) => value + " " + noun + (value === 1 ? "" : "s");
  return `Simple Markdown links · ${count(info.selected.length, "selected file")} · ${count(info.unselected_links, "link")} outside the selection · ${count(info.unsupported_links, "unsupported link")}. Other dependencies remain unverified.`;
}
function guidanceChoices(parent, title, selected, update) {
  const box = element("fieldset", undefined, "execution-choices");
  box.append(element("legend", title));
  const resources = catalog?.shared_guidance || [];
  const keys = [...new Set([...resources.map(item => item.ref), ...selected])];
  if (!keys.length) box.append(element("p", "Register resources in Integrations → Shared setup.", "hint"));
  let values = [...selected];
  for (const ref of keys) {
    const label = element("label"), check = element("input");
    check.type = "checkbox"; check.checked = values.includes(ref);
    check.onchange = () => {
      const next = check.checked ? [...values, ref] : values.filter(value => value !== ref);
      if (next.length > 8) { check.checked = false; return; }
      values = next; update(values);
    };
    label.append(check, document.createTextNode(guidanceLabel(ref))); box.append(label);
  }
  box.append(element("p", "Selections are text-only guidance, not native skill activation or permission. Review & start freezes exact content and source revisions.", "hint"));
  parent.append(box);
}
function renderDefaults() {
  const area = $("defaults"); area.replaceChildren();
  guidanceChoices(area, "Team-wide shared guidance", draft.team.guidance || [], values => {
    if (values.length) draft.team.guidance = values; else delete draft.team.guidance;
    changed();
  });
  const choose = field(area, "Apply defaults to", select([["all","All roles"], ...roles.map(r=>[r,labels[r]])], "all"));
  const settings = element("div"); area.append(settings);
  function show() {
    settings.replaceChildren();
    const r = choose.value;
    if (r !== "all" && !draft.team.role_defaults[r]) draft.team.role_defaults[r] = {};
    runtimeFields(settings, r === "all" ? draft.team.defaults : draft.team.role_defaults[r],
                  r === "all" ? {} : draft.team.defaults, () => { if (seat(selected)) showRuntime(seat(selected)); });
  }
  choose.onchange = show; show();
}
async function previewNames() {
  const key = () => JSON.stringify([draft.id, ...nodes().map(n => [n.id, n.name_mode, n.name])]);
  const version = key();
  try {
    const result = await api("preview", draft);
    if (key() !== version) return;
    for (const n of result.team.nodes) {
      seat(n.id).display_name = n.display_name;
      if (n.name_mode === "generated") seat(n.id).name = n.name;
    }
    const hadFocus = $("tree").contains(document.activeElement);
    tree(); if (hadFocus) focusSeat();
    if (seat(selected)) updateInspectorIdentity(seat(selected));
  } catch (err) { if (key() === version) say(err.message); }
}
function updateInspectorIdentity(node) {
  $("seat-portrait").replaceChildren(identity(node));
  const name = display(node);
  $("seat-heading").textContent = name;
  const role = $("seat-label");
  role.textContent = roleLabel(node);
  if (name !== node.id) role.append(" · ", element("code", node.id));
}
const contextDialog = $("seat-context-dialog");
const contextMode = $("seat-context-mode");
const contextCustomization = $("context-customization");
const instructionsCustomization = $("instructions-customization");
const instructionText = $("seat-instructions");
const contextChoices = $("context-choices");
const effectiveContext = $("context-effective");
let contextSeat, contextInputs, draggedContext;

function clearContextDrag() {
  draggedContext = null;
  for (const target of [contextChoices, effectiveContext.parentElement]) target.classList.remove("context-drop-target");
}
function allowContextDrag(item, key) {
  item.draggable = true;
  item.ondragstart = event => {
    event.dataTransfer.setData("text/plain", ApolloReadiness.contextLabels[key]);
    event.dataTransfer.effectAllowed = "move";
    draggedContext = key;
  };
  item.ondragend = clearContextDrag;
}
function updateContextInput(key, include) {
  if (include) contextInputs.add(key);
  else contextInputs.delete(key);
}
for (const [target, include] of [[contextChoices, false], [effectiveContext.parentElement, true]]) {
  target.ondragover = event => {
    if (!draggedContext || contextInputs.has(draggedContext) === include) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = "move";
    target.classList.add("context-drop-target");
  };
  target.ondragleave = event => {
    if (!target.contains(event.relatedTarget)) target.classList.remove("context-drop-target");
  };
  target.ondrop = event => {
    if (!draggedContext) return;
    event.preventDefault();
    updateContextInput(draggedContext, include);
    clearContextDrag();
    renderContextChoices();
  };
}

function contextOverride() {
  const mode = contextCustomization.value;
  const inherited = contextDefault(contextSeat);
  const inputs = optionalGroups().filter(key => contextInputs.has(key) && (mode !== "add" || !inherited.includes(key)));
  return mode === "replace" || (mode === "add" && inputs.length) ? {mode, inputs} : null;
}
function instructionsOverride() {
  const mode = instructionsCustomization.value;
  const text = instructionText.value.trim();
  return mode && text ? {mode, text} : null;
}
function renderEffectiveContext() {
  const override = contextOverride();
  const inputs = contextFor(contextSeat, override);
  const items = inputs.map(key => {
    const item = element("li", ApolloReadiness.contextLabels[key]);
    item.dataset.context = key;
    if (override?.inputs.includes(key)) allowContextDrag(item, key);
    return item;
  });
  effectiveContext.replaceChildren(...items);
  if (!inputs.length) effectiveContext.append(element("li", "Required job context only"));
  $("context-default-source").hidden = override?.mode === "replace";
  $("context-default-source").textContent = defaultSourceLabel(contextSeat, "context");
}
function renderContextChoices() {
  const mode = contextCustomization.value;
  $("context-reset").hidden = !mode;
  $("context-options").hidden = !mode;
  contextChoices.replaceChildren();
  if (mode) {
    const inherited = contextDefault(contextSeat);
    const available = optionalGroups().filter(key => mode !== "add" || !inherited.includes(key));
    $("context-options-title").textContent = mode === "add" ? "Additional groups" : "Replacement groups";
    for (const key of available) {
      const label = element("label", undefined, "check");
      const checkbox = element("input");
      checkbox.type = "checkbox";
      checkbox.value = key;
      checkbox.checked = contextInputs.has(key);
      checkbox.setAttribute("aria-label", ApolloReadiness.contextLabels[key]);
      checkbox.onchange = () => {
        updateContextInput(key, checkbox.checked);
        renderEffectiveContext();
      };
      const detail = element("span", ApolloReadiness.contextLabels[key]);
      const description = element("small", contextDescriptions[key]);
      description.id = "context-description-" + key;
      checkbox.setAttribute("aria-describedby", description.id);
      detail.append(description);
      label.append(checkbox, detail);
      label.dataset.context = key;
      allowContextDrag(label, key);
      contextChoices.append(label);
    }
    if (available.length)
      contextChoices.prepend(element("p", "Select groups or drag them to and from the preview.", "hint"));
    else
      contextChoices.append(element("p", "The default already includes every optional group.", "hint"));
  }
  renderEffectiveContext();
}
function renderInstructions() {
  const custom = Boolean(instructionsCustomization.value);
  $("instructions-reset").hidden = !custom;
  $("seat-instructions-field").hidden = !custom;
  const override = instructionsOverride();
  const effective = instructionsFor(contextSeat, override);
  $("instructions-effective").textContent = effective;
  $("instructions-default-source").hidden = override?.mode === "replace";
  $("instructions-default-source").textContent = defaultSourceLabel(contextSeat, "instructions");
  const {override_limit, instructions_limit} = catalog.seat_defaults;
  const customLength = override ? Array.from(override.text).length : 0;
  const limitMessage = (field, limit) => "Keep the " + field + " to " + limit.toLocaleString() + " characters.";
  const error = customLength > override_limit ? limitMessage("custom instructions", override_limit) :
    Array.from(effective).length > instructions_limit ? limitMessage("combined instructions", instructions_limit) : "";
  instructionText.setCustomValidity(error);
}
function renderContextRoute() {
  const restricted = contextMode.value === sourceBlind;
  $("seat-context-baseline-title").textContent = restricted ? "Approved acceptance context" : "Required job context";
  $("seat-context-baseline").textContent = restricted ?
    "Assignment intent, job instruction, and approved numeric or boolean check observations at a human review checkpoint." :
    "Assignment intent, job instruction, seat identity, and the plan’s commit.";
  $("seat-context-edits").hidden = restricted;
  $("seat-customizations").hidden = restricted;
  $("seat-context-protected").hidden = !restricted;
  if (restricted) {
    contextChoices.replaceChildren();
    effectiveContext.replaceChildren();
    $("instructions-effective").textContent = "";
    $("acceptance-instructions-effective").textContent = catalog.seat_defaults.acceptance_instructions;
  } else {
    renderContextChoices();
    renderInstructions();
  }
}
let contextGuidance = [];
function openContext(node) {
  contextSeat = node;
  contextMode.value = contextRoute(node);
  contextCustomization.value = node.context_override?.mode || "";
  contextInputs = new Set(node.context_override?.inputs || []);
  instructionsCustomization.value = node.instructions_override?.mode || "";
  const shared = $("seat-shared-guidance"); shared.replaceChildren();
  if (draft.team.guidance?.length) shared.append(element("p", "Team-wide: " + draft.team.guidance.map(guidanceLabel).join("; "), "hint"));
  contextGuidance = [...(node.guidance || [])];
  const composition = element("div");
  guidanceChoices(shared, "Additional seat guidance", contextGuidance, values => {
    contextGuidance = values; composition.replaceChildren();
  });
  const selection = () => ({team:[...(draft.team.guidance || [])], seat:[...contextGuidance], task:[], approved:true});
  const inspect = button("Inspect guidance composition", async () => {
    const request = selection();
    inspect.disabled = true;
    composition.textContent = "Checking selected revisions…";
    try {
      const result = await api("runs-shared-guidance-compose", request);
      if (!composition.isConnected || contextSeat !== node || JSON.stringify(selection()) !== JSON.stringify(request)) return;
      composition.replaceChildren(element("p", result.guidance ? "Text composition only; native activation and dependency coverage unverified." : "No selected shared guidance."));
      for (const layer of result.layers) composition.append(element("p", `${layer.layer} · ${guidanceLabel(layer.ref)} · ${layer.disposition} · ${layer.revision.slice(0,12)}`));
      for (const info of result.dependencies || []) composition.append(element("p", guidanceLabel(info.ref) + " · " + guidanceDependencies(info), "hint"));
      if (result.digest) composition.append(element("p", "Composition digest: " + result.digest, "readiness-paths"));
    } catch (error) {
      if (composition.isConnected && contextSeat === node && JSON.stringify(selection()) === JSON.stringify(request)) composition.textContent = error.message;
    } finally { inspect.disabled = false; }
  });
  shared.append(inspect, composition);
  instructionText.value = node.instructions_override?.text || "";
  instructionText.maxLength = 2 * catalog.seat_defaults.override_limit;
  $("seat-context-mode-field").hidden = node.role !== "reviewer";
  $("seat-context-name").textContent = display(node) + " · " + labels[node.role];
  renderContextRoute();
  contextDialog.showModal();
  contextDialog.querySelector(".seat-context-body").scrollTop = 0;
}
function updateSeatOverride(key, value) {
  if (JSON.stringify(contextSeat[key] ?? null) === JSON.stringify(value)) return false;
  if (value === null) delete contextSeat[key];
  else contextSeat[key] = value;
  return true;
}
function contextSummary(node) {
  if (contextRoute(node) === sourceBlind) return "Source-blind acceptance only";
  if (!node.context_override && !node.instructions_override && !node.guidance?.length) return "Using team defaults";
  const state = {add:"Added", replace:"Replaced"};
  return "Context · " + (state[node.context_override?.mode] || "Default") +
    " / Instructions · " + (state[node.instructions_override?.mode] || "Default") +
    (node.guidance?.length ? " / " + node.guidance.length + " shared" : "");
}
function applyContext() {
  const setting = contextMode.value;
  const restricted = setting === sourceBlind;
  if (!restricted && !instructionText.reportValidity()) return;
  const modified = [updateSeatOverride("context_mode", setting === baseRoute(contextSeat) ? null : setting)];
  if (!restricted) {
    modified.push(updateSeatOverride("context_override", contextOverride()));
    modified.push(updateSeatOverride("instructions_override", instructionsOverride()));
    modified.push(updateSeatOverride("guidance", contextGuidance.length ? contextGuidance : null));
  }
  if (restricted) modified.push(updateSeatOverride("guidance", null));
  if (modified.some(Boolean)) {
    changed();
    $("seat-context-summary").textContent = contextSummary(contextSeat);
  }
  contextDialog.close();
}
contextMode.onchange = renderContextRoute;
contextDialog.onclose = clearContextDrag;
contextCustomization.onchange = renderContextChoices;
instructionsCustomization.onchange = instructionText.oninput = renderInstructions;
$("seat-context-close").onclick = () => contextDialog.close();
$("seat-context-apply").onclick = applyContext;
$("context-reset").onclick = () => {
  contextCustomization.value = "";
  contextInputs.clear();
  renderContextChoices();
  contextCustomization.focus();
};
$("instructions-reset").onclick = () => {
  instructionsCustomization.value = instructionText.value = "";
  renderInstructions();
  instructionsCustomization.focus();
};
function inspect() {
  const area = $("inspector"); area.replaceChildren();
  const node = seat(selected);
  $("seat-inspector").hidden = !node;
  $("editor").classList.toggle("has-seat", !!node);
  if (!node) return;
  updateInspectorIdentity(node);
  const assigned = element("section", undefined, "journey-card"); assigned.id = "selected-work"; area.append(assigned); renderTaskLinks();
  const context = element("div", undefined, "seat-context-control");
  const editContext = button("Context & instructions", () => openContext(node));
  editContext.setAttribute("aria-haspopup", "dialog");
  editContext.setAttribute("aria-controls", contextDialog.id);
  editContext.setAttribute("aria-describedby", "seat-context-summary");
  const summary = element("small", contextSummary(node));
  summary.id = "seat-context-summary";
  context.append(editContext, summary);
  area.append(context);
  input(area, "Assignment scope", node.scope, v => {
    node.scope = v; changed();
    if (boardView === "hierarchy") tree();
  }, true).maxLength = 4000;
  if (typedGraph() || node.role !== "coordinator") {
    const parent = field(area, "Reports to", select(parentChoices(node.id), node.parent || ""));
    parent.id = "reports-to";
    parent.onchange = () => reparent(node.id, parent.value, true);
  }
  const deps = element("fieldset", undefined, "seat-inputs");
  const inputs = element("div", undefined, "dependency-options");
  const excluded = reachableSeats(node.id, (other, input) => other.needs.includes(input));
  const availableInputs = nodes().filter(other => other.id !== node.id &&
    (!excluded.has(other.id) || node.needs.includes(other.id)));
  deps.append(element("legend", "Seat-wide prerequisites"), element("p",
    availableInputs.length ? "All tasks here wait for these members to finish." : "No other team members can supply an input.", "hint"), inputs);
  for (const other of availableInputs) {
    const label = element("label", undefined, "check"), check = element("input");
    check.type = "checkbox"; check.checked = node.needs.includes(other.id);
    check.onchange = () => {
      node.needs = node.needs.filter(id => id !== other.id);
      if (check.checked) node.needs.push(other.id);
      changed();
      if (boardView === "hierarchy") tree(); else showHandoffs();
    };
    label.append(check, document.createTextNode(display(other))); inputs.append(label);
  }
  if (availableInputs.length) area.append(deps);
  const settings = element("details", undefined, "seat-overrides");
  settings.append(element("summary", "Runtime overrides"), element("h3", "Effective runtime", "runtime-title"));
  const effective = element("dl", undefined, "seat-runtime"); effective.id = "seat-runtime";
  settings.append(effective);
  runtimeFields(settings, node.settings, {...draft.team.defaults, ...draft.team.role_defaults[node.role]}, () => showRuntime(node));
  area.append(settings);
  const options = element("details", undefined, "seat-options");
  options.append(element("summary", "Seat options"));
  const mode = field(options, "Naming", select([["id","Role ID"],["custom","Custom name"],["generated","Generated name"]], node.name_mode));
  mode.id = "name-mode";
  mode.onchange = () => {
    node.name_mode = mode.value;
    if (mode.value === "generated") node.name = "";
    if (mode.value === "custom" && !node.name) node.name = node.display_name || node.id;
    changed(); tree(); inspect();
    const naming = $("name-mode");
    naming.closest("details").open = true;
    naming.focus();
    if (mode.value === "generated") previewNames();
  };
  if (node.name_mode === "custom") {
    input(options, "Member name", node.name, v => {
      node.name = v; changed(); tree(); updateInspectorIdentity(node);
    }).maxLength = 80;
  }
  options.append(element("p", "Generated names stay with this assignment. Starting a new assignment from a profile runs the generator again.", "hint"));
  input(options, ApolloReadiness.contextLabels.assignment_note, node.note, v => {node.note = v; changed();}, true).maxLength = 4000;
  const pins = element("details");
  const pinSummary = element("summary");
  const updateTools = () => pinSummary.replaceChildren(document.createTextNode("Permitted tools"),
    element("small", node.tools.length ? node.tools.join(", ") : "None"));
  node.tools = node.tools || [];
  updateTools();
  pins.append(pinSummary);
  pins.append(element("p", "Prepare and approve reusable checks in Tool catalog, then pin the version here. A native tool call also needs an exact job grant.", "hint"));
  const available = new Map(catalog.tools.map(t => [t.ref, t]));
  for (const ref of new Set([...available.keys(), ...node.tools])) {
    const label = element("label", undefined, "check"), check = element("input");
    check.type = "checkbox"; check.checked = node.tools.includes(ref);
    check.onchange = () => {
      node.tools = node.tools.filter(p => p !== ref);
      if (check.checked) node.tools.push(ref);
      changed(); updateTools();
    };
    label.append(check, document.createTextNode(ref + (available.has(ref) ? "" : " (unavailable here)")));
    pins.append(label);
  }
  options.append(pins);
  area.append(options);
  showRuntime(node);
  if (node.role !== "coordinator") {
    const del = button("Remove member", () => removeRole(node.role, node.id)); del.className = "danger"; options.append(del);
  }
}
function renderBrief() {
  $("subtitle").textContent = draft.title || "Untitled assignment";
  $("hero-brief").hidden = !draft.criteria.trim();
  $("hero-brief").textContent = draft.criteria;
}
function render() {
  $("empty").hidden = !!draft;
  $("start").hidden = !!draft;
  $("editor").hidden = $("actions").hidden = !draft;
  if (!draft) restoreFirstTitle();
  document.querySelector(".assignment-bar").hidden = false;
  $("assignment-picker").hidden = $("new").hidden = !draft;
  issueIntake.sync(draft);
  taskPanel.sync();
  if (!draft) return;
  renderBrief();
  $("title").value = draft.title; $("criteria").value = draft.criteria;
  $("palette").replaceChildren();
  for (const role of typedGraph() ? roles : nodes().length ? roles.slice(1) : ["coordinator"]) {
    const addButton = button("+ " + labels[role], () => addAtSelection(role));
    addButton.setAttribute("aria-label", "Add " + labels[role]);
    if (role !== "coordinator") drag(addButton, "role", role);
    $("palette").append(addButton);
  }
  status(); tree(); renderCounts(); renderDefaults(); renderSeatPicker(); inspect(); journeyState();
}
// Guided interaction uses saved assignment and plan drafts, never a second approval path.
let editingGoal = false;
let guidedMode = false, guidedOpening = 0, guidedProfiles = [];
const goalPanel = $("guided-goal");
// Browser-local navigation only, scoped to the selected project. Storage can be
// disabled or full; the editor remains usable without persistence.
function rememberNavigation(key, value) {
  try { localStorage.setItem(ApolloProjects.key(key), value); } catch (_) { /* optional */ }
}
function rememberedNavigation(key) {
  try { return localStorage.getItem(ApolloProjects.key(key)); } catch (_) { return null; }
}
function hasGuidedMarker(id) {
  const key = "guided:" + id;
  return sessionStorage.getItem(ApolloProjects.key(key)) === "1" || rememberedNavigation(key) === "1";
}
function journeyState() {
  if (!catalog || !draft) return;
  const active = guidedMode && goalPanel.hidden;
  $("guided-resume").hidden = active || !hasGuidedMarker(draft.id);
  const page = $("team-page");
  $("execution-back").textContent = active ? "Edit team" : "Back to crew";
  $("execution-open").textContent = active ? "Return to plan" : "Plan tasks";
  if (!active) {
    delete page.dataset.journey;
    $("guided-edit-tasks").hidden = true;
    return;
  }
  const view = planning.snapshot();
  if (view.loaded && !view.dirty && !dirty && !view.busy && view.basedOn === draft.revision) {
    const marker = JSON.stringify({assignment:draft.revision, plan:view.revision, task:view.active, member:selected, board:boardView});
    const key = "guided-work:" + draft.id;
    if (rememberedNavigation(key) !== marker) rememberNavigation(key, marker);
  }
  const next = editingGoal ? 1 : view.preview && !dirty && !view.dirty ? 3 : 2;
  const canPreview = next === 2 && !$("execution-preview").disabled && !$("execution-editor").hidden;
  page.dataset.journey = String(next);
  $("guided-edit-tasks").hidden = next !== 3;
  $("execution-open").classList.toggle("primary", next === 2 && !$("execution-open").disabled && $("execution-editor").hidden && !dirty);
  $("guided-steps").hidden = false;
  const stepper = $("guided-steps");
  if (stepper.renderedStep === next && stepper.canPreview === canPreview && stepper.dataset.assignment === draft.id && stepper.querySelector("button")) return;
  stepper.canPreview = canPreview; stepper.renderedStep = next; stepper.dataset.assignment = draft.id;
  ApolloJourney.drawSteps(stepper, next, step => {
    if (busy || planning.isBusy()) return;
    if (step === 3) { planning.preview(); return; }
    editingGoal = step === 1;
    planning.leavePreview();
    journeyState();
    if (editingGoal) {
      $("brief").open = true;
      $("title").focus();
    } else if (!$("execution-editor").hidden) {
      $("execution-heading").focus();
    } else {
      $("team-heading").tabIndex = -1;
      $("team-heading").focus();
    }
  }, canPreview ? [1,2,3] : [1,2]);
}
$("guided-edit-tasks").onclick = () => {
  planning.leavePreview();
  journeyState();
  $("execution-heading").focus();
};
function renderGuidedChoices(reset = false) {
  const mode = $("guided-mode").value, outcome = $("guided-outcome").value;
  const previous = $("guided-profile").value;
  const available = ApolloJourney.choices(guidedProfiles, mode, outcome);
  $("guided-profile").replaceChildren(...available.map(item => new Option(item.name +
    (item.project_default ? "" : item.built_in ? " · Built-in" : " · Saved"), ApolloJourney.choiceKey(item))));
  const recommendation = ApolloJourney.recommend(mode, outcome, guidedProfiles);
  const suggested = available.find(p => ApolloJourney.choiceKey(p) === recommendation);
  $("guided-profile").value = !reset && available.some(p => ApolloJourney.choiceKey(p) === previous) ? previous : recommendation;
  $("guided-check").hidden = outcome !== "check";
  $("guided-check").open = outcome === "check" && !$("guided-path").value;
  describeCsv();
  for (const id of ["guided-path", "guided-column", "guided-expected"]) $(id).required = outcome === "check";
  $("guided-reason").textContent = !available.length ? "No compatible profile. Choose another configuration or create a profile in the library." :
    outcome === "check" ? "Apollo compares the expected IDs with the committed CSV and records missing, repeated and unexpected values." :
    mode === "recommended" && suggested ? `Starting suggestion: ${suggested.name}. You can choose another team.` :
    mode === "quick" ? "One agent (or a checks-only task). Patch delivery still requires independent checks and human review. Native access and exact plan approval still apply." : "Choose a starting team and change its supported settings in Team & work.";
  if (outcome === "patch" && available.length) $("guided-reason").textContent += " Choose exact read/write paths, add independent checks and configure review before delivery.";
  if (goalPanel.dataset.defaultUnavailable === "true")
    $("guided-reason").textContent += " The saved project default is unavailable. Choose another team.";
  else if (guidedProfiles.some(p => p.project_default) && !available.some(p => p.project_default))
    $("guided-reason").textContent += " The project default is incompatible with this task mode or outcome.";
  renderGuidedProfile();
}
function renderGuidedProfile() {
  const profile = guidedProfiles.find(p => ApolloJourney.choiceKey(p) === $("guided-profile").value);
  $("guided-create").disabled = !profile || busy;
  $("guided-create").title = !profile ? "Choose a compatible team first." : "Save the goal and prepare a draft for review.";
  const summary = $("guided-profile-summary");
  $("guided-team-label").textContent = profile
    ? (profile.seats ? profile.name + " · " + profile.seats + (profile.seats === 1 ? " member" : " members") : "Checks only") + " · Change team"
    : "Choose a compatible team";
  if (!profile) $("guided-team").open = true;
  summary.replaceChildren();
  if (!profile) return;
  if (!profile.seats) {
    summary.append(element("strong","Local check · No agents required"),
      element("p","Review the selected file and expected IDs before starting. The result is a receipt.", "hint"));
    return;
  }
  const origin = profile.project_default ? "Project default" : profile.built_in ? "Built-in" : "Saved";
  summary.append(element("strong", `${origin} · ${profile.seats} team members · ${profile.slots} planned slots`),
    element("p", "Starting configuration only. Tasks, effective runtime, inputs, tool grants and exact approval are reviewed in the next steps.", "hint"));
  if (profile.cast?.length) {
    const list = element("ul");
    for (const member of profile.cast) {
      const route = profile.runtime_summary?.find(row => row.id === member.id);
      const name = member.name_mode === "custom" && member.name ? member.name : member.id;
      const item = element("li",name + " · " + (labels[member.role] || member.role));
      if (route) item.append(element("p", [route.harness || "Runtime not selected", route.model || "Default model",
        route.tool_count + " permitted tools", route.guidance_count + " guidance references"].join(" · "), "hint"));
      list.append(item);
    }
    summary.append(list);
    if (profile.seats > profile.cast.length) summary.append(element("small", `And ${profile.seats - profile.cast.length} more team members.`));
  }
}
function describeCsv() {
  const path = $("guided-path").value.trim(), column = $("guided-column").value.trim();
  const ids = $("guided-expected").value.split(/\r?\n/).filter(value => value.trim());
  $("guided-check-label").textContent = path && column && ids.length
    ? path.split("/").pop() + " · " + counted(ids.length,"expected ID") + " · Edit"
    : "CSV inputs";
}
function restoreFirstTitle() {
  try {
    const saved = sessionStorage.getItem(ApolloProjects.key("goal-title"));
    const record = JSON.parse(sessionStorage.getItem(ApolloProjects.key("goal-draft")));
    $("first-title").value = saved ?? (typeof record?.title === "string" ? record.title : "");
  } catch { /* This form also works without storage. */ }
}
function rememberTitle() {
  try { sessionStorage.setItem(ApolloProjects.key("goal-title"), $("first-title").value); }
  catch { $("goal-status").textContent = "Keep this tab open to keep your draft."; }
}
function setupOptions(open) {
  $("setup-more").setAttribute("aria-expanded", String(open));
  $("setup-more").textContent = open ? "Close options" : "More options";
  document.querySelector("main").toggleAttribute("data-options",open);
}
$("setup-more").onclick = () => setupOptions($("setup-more").getAttribute("aria-expanded") !== "true");
function closeGuidedGoal() {
  ++guidedOpening;
  guidedMode = false; editingGoal = false; goalPanel.hidden = true; $("guided-steps").hidden = true;
  journeyState();
}
async function openGuidedGoal(sample = false) {
  if (!catalog || busy || planning.isBusy()) return;
  const token = ++guidedOpening;
  const entered = $("first-title").value.trim();
  $("first-title").setCustomValidity("");
  if (!sample && !entered) {
    $("first-title").setCustomValidity("Enter a goal or try the sample.");
    $("first-title").reportValidity();
    return;
  }
  setupOptions(false);
  guidedMode = true; editingGoal = false; delete $("team-page").dataset.journey;
  goalPanel.hidden = false; $("guided-steps").hidden = true;
  $("guided-team").open = false;
  $("guided-goal-title").focus();
  guidedProfiles = [];
  delete goalPanel.dataset.defaultUnavailable;
  $("guided-profile").replaceChildren();
  $("guided-title").value = entered;
  $("guided-criteria").value = "";
  $("guided-check").hidden = true;
  $("guided-form").classList.add("loading-goal");
  $("guided-draft").textContent = "";
  $("guided-create").disabled = true;
  $("guided-profile-summary").replaceChildren();
  $("guided-message").textContent = "Loading…";
  try {
    const [profiles, starting] = await Promise.all([api("profile-library"), api("profile-default", {summary:true})]);
    if (token !== guidedOpening || goalPanel.hidden) return;
    guidedProfiles = starting.profile ? [{...starting.profile, project_default:starting.default}, ...profiles] : profiles;
    if (starting.unavailable) goalPanel.dataset.defaultUnavailable = "true";
    $("guided-form").reset();
    $("guided-draft").textContent = "";
    restoreGoalDraft();
    if (sample || $("guided-title").value.trim() !== entered) {
      $("guided-form").reset();
      $("guided-draft").textContent = "";
      $("guided-title").value = entered;
      $("guided-outcome").value = sample ? "check" : "report";
      renderGuidedChoices(true);
      if (sample) fillGoalExample();
    }
    $("guided-message").textContent = "";
  } catch (error) {
    if (token === guidedOpening) $("guided-message").textContent = error.message;
  } finally {
    if (token === guidedOpening) {
      $("guided-form").classList.remove("loading-goal");
      if (guidedProfiles.length && !$("guided-draft").textContent) saveGoalDraft();
      $("guided-goal-title").focus();
    }
  }
}
$("first-title").oninput = () => { $("first-title").setCustomValidity(""); rememberTitle(); };
$("goal-start").onsubmit = event => { event.preventDefault(); openGuidedGoal(); };
$("goal-sample").onclick = () => {
  if ($("first-title").value.trim() && !confirm("Replace your goal with the local CSV example?")) return;
  openGuidedGoal(true);
};
$("guided-new").onclick = () => {
  if (busy || planning.isBusy()) return;
  setupOptions(false);
  $("empty").hidden = false;
  $("goal-return").hidden = !draft;
  restoreFirstTitle();
  $("first-title").focus();
};
$("goal-return").onclick = () => {
  $("empty").hidden = true;
  $("guided-new").focus();
};
$("guided-cancel").onclick = () => {
  if (guidedProfiles.length) $("first-title").value = $("guided-title").value;
  rememberTitle();
  closeGuidedGoal();
  $("first-title").focus();
};
// Keep the in-progress form inside this project and browser tab. Revalidate
// the profile instead of silently changing teams after a reload.
const goalFields = ["title","criteria","mode","outcome","profile","path","column","expected"];
function saveGoalDraft() {
  if (goalPanel.hidden || $("guided-form").inert || !guidedProfiles.length) return;
  $("first-title").value = $("guided-title").value;
  rememberTitle();
  describeCsv();
  const record = Object.fromEntries(goalFields.map(key => [key, $("guided-" + key).value]));
  try {
    sessionStorage.setItem(ApolloProjects.key("goal-draft"), JSON.stringify(record));
    $("guided-draft").textContent = "";
  } catch {
    $("guided-draft").textContent = "Draft unsaved. Keep this page open.";
  }
}
function restoreGoalDraft() {
  let record;
  try { record = JSON.parse(sessionStorage.getItem(ApolloProjects.key("goal-draft"))); } catch {}
  const valid = record && goalFields.every(key => typeof record[key] === "string") &&
    ["recommended","quick","custom"].includes(record.mode) && ["report","check","patch"].includes(record.outcome);
  if (valid) for (const key of goalFields) if (key !== "profile") $("guided-" + key).value = record[key];
  renderGuidedChoices(true);
  if (valid) {
    $("guided-profile").value = record.profile;
    renderGuidedProfile();
    $("guided-draft").textContent = $("guided-profile").value ? "Draft restored in this tab" : "Your team changed. Select a profile.";
  }
}
$("guided-form").addEventListener("input", saveGoalDraft);
$("guided-form").addEventListener("change", saveGoalDraft);
$("guided-mode").onchange = $("guided-outcome").onchange = () => renderGuidedChoices();
$("guided-profile").onchange = renderGuidedProfile;
$("guided-example").onclick = fillGoalExample;
function fillGoalExample() {
  $("guided-title").value = "Check the member export";
  $("guided-criteria").value = "The CSV contains m01, m02 and m03 exactly once each.";
  $("guided-path").value = "examples/check-only/members.csv";
  $("guided-column").value = "id"; $("guided-expected").value = "m01\nm02\nm03";
  $("guided-check").open = false;
  describeCsv();
  saveGoalDraft();
}
$("guided-form").onsubmit = async event => {
  event.preventDefault();
  if (busy || planning.isBusy() || goalPanel.hidden) return;
  const outcome = $("guided-outcome").value, mode = $("guided-mode").value;
  const title = $("guided-title").value.trim(), criteria = $("guided-criteria").value.trim();
  const profile = $("guided-profile").value;
  if (!title || !criteria || !ApolloJourney.choices(guidedProfiles, mode, outcome).some(p => ApolloJourney.choiceKey(p) === profile)) {
    $("guided-message").textContent = "Enter a goal, success criteria and compatible profile."; return;
  }
  if (!discard()) return;
  const values = {outcome, mode, path:$("guided-path").value, column:$("guided-column").value,
    expected:$("guided-expected").value.split(/\r?\n/).map(line => line.trim()).filter(Boolean)};
  if (outcome === "check" && (!values.path.trim() || !values.column.trim() || !values.expected.length)) {
    $("guided-check").open = true;
    $("guided-message").textContent = "Complete the check inputs."; return;
  }
  let created = false;
  $("guided-form").inert = true;
  $("guided-message").textContent = "Saving the goal and preparing tasks…";
  try {
    await work(async () => {
      const choice = guidedProfiles.find(item => ApolloJourney.choiceKey(item) === profile);
      const team = choice?.project_default ? {expected_default:choice.project_default} : {profile};
      const result = await api("create", {title, criteria, ...team});
      created = true;
      try {
        sessionStorage.removeItem(ApolloProjects.key("goal-draft"));
        sessionStorage.removeItem(ApolloProjects.key("goal-title"));
        sessionStorage.setItem(ApolloProjects.key("guided:" + result.id), "1");
      } catch {}
      $("guided-form").reset();
      $("first-title").value = "";
      $("guided-team").open = false;
      $("guided-draft").textContent = "";
      rememberNavigation("guided:" + result.id, "1");
      goalPanel.hidden = true;
      accept(result); guidedMode = true; journeyState(); await refreshCatalog();
      const loaded = await api("plan-draft", {assignment:result.id});
      try {
        const spec = ApolloJourney.starter({assignment:result, commit:loaded.commit, ...values});
        await api("plan-draft-save", {assignment:result.id, revision:result.revision, draft_revision:0, spec});
      } catch (error) {
        throw Error("Goal saved, but starting work could not be saved. Add or repair the work draft: " + error.message);
      }
      say("");
    });
    if (created) await planning.openForWork();
    else $("guided-message").textContent = $("notice").textContent;
  } finally {
    $("guided-form").inert = false;
    if (!goalPanel.hidden) renderGuidedChoices();
    journeyState();
  }
};
$("guided-resume").onclick = async () => {
  const ticket = draft.id;
  let saved;
  try { saved = JSON.parse(rememberedNavigation("guided-work:" + ticket)); } catch (_) { /* old marker */ }
  guidedMode = true; goalPanel.hidden = true;
  journeyState();
  await planning.openForWork();
  const view = planning.snapshot();
  if (draft?.id !== ticket || dirty || view.dirty || !view.loaded || !saved) return;
  if (saved.assignment !== draft.revision || saved.plan !== view.revision || view.basedOn !== draft.revision) {
    say("The saved work changed. Review the current team and tasks before continuing.");
    return;
  }
  if (saved.member && seat(saved.member)) { selected = saved.member; inspect(); }
  if (["crew","hierarchy","architecture","work"].includes(saved.board)) showBoard(saved.board);
  if (view.jobs.some(job => job.id === saved.task)) await planning.openForWork(saved.task);
  journeyState();
};

function renderTaskLinks() {
  const panel = $("selected-work");
  if (!panel || !draft || !selected) return;
  const view = planning.snapshot();
  const key = JSON.stringify([draft.id,selected,dirty,view.loaded,view.busy,view.jobs,nodes().map(node => [node.id,node.display_name,node.needs,node.effective_context,node.context])]);
  if (panel.renderedKey === key) return;
  panel.renderedKey = key;
  panel.replaceChildren();
  panel.classList.toggle("journey-card", view.loaded || dirty);
  if (view.loaded || dirty) panel.append(element("h3", "Assigned tasks"));
  if (dirty) { panel.append(element("p", "Save the team draft to load or edit its work.", "hint")); return; }
  if (!view.loaded) panel.append(button("View assigned tasks", () => planning.openForWork()));
  else {
    const tasks = ApolloJourney.taskConnections(view.jobs, nodes(), selected);
    if (!tasks.length) panel.append(element("p", "No tasks assigned in this draft.", "hint"));
    for (const task of tasks) {
      const card = element("article", undefined, "selected-task");
      card.append(button(task.job.id + " · " + (task.job.instruction || "Untitled task"), () => planning.openForWork(task.job.id)));
      for (const edge of task.edges) card.append(element("p", "Waits for " + edge.id + " · " + (edge.owner ? display(edge.owner) : edge.source?.seat || "unresolved") + " · " + edge.content + (edge.inherited ? " · team member prerequisite" : ""), "hint"));
      for (const target of task.recipients) card.append(element("p", "Needed by " + target.job.id + " · " + (target.owner ? display(target.owner) : target.job.seat) + " · " + target.content, "hint"));
      if (task.missingSeats.length) card.append(element("p", "Prerequisite team members without tasks: " + task.missingSeats.join(", "), "hint"));
      panel.append(card);
    }
    if (tasks.length) panel.append(element("p", "These are planned dependencies; the preview confirms effective inputs. Select a task to edit it.", "hint"));
    const add = button("Add task for this team member", () => planning.openForWork(null, true));
    add.disabled = view.busy; panel.append(add);
  }
}
function renderWorkDependencies() {
  const panel = $("work-dependencies");
  if (!draft || boardView !== "work") return;
  const view = planning.snapshot();
  const key = JSON.stringify([draft.id,dirty,view.loaded,view.jobs,nodes().map(node => [node.id,node.display_name,node.needs,node.effective_context,node.context])]);
  if (panel.renderedKey === key && panel.childElementCount) return;
  panel.renderedKey = key;
  panel.replaceChildren(element("h3", "Work dependencies"), element("p", "Separate from reporting lines. A prerequisite can order work without disclosing its content. Draft only; the frozen preview validates effective inputs.", "hint"));
  if (dirty) { panel.append(element("p", "Save the team draft before editing its work dependencies.", "hint")); return; }
  if (!view.loaded) { panel.append(button("Load saved work", () => planning.openForWork())); return; }
  const rows = ApolloJourney.dependencies(view.jobs, nodes());
  const list = element("div", undefined, "journey-dependencies");
  for (const row of rows) {
    const item = element("article");
    const heading = button(row.job.id + " · " + (row.owner ? display(row.owner) : row.job.seat), () => {
      if (row.owner) { selected = row.owner.id; inspect(); }
      planning.openForWork(row.job.id);
    });
    item.append(heading, element("p", row.job.instruction || "No task instruction yet"));
    if (row.edges.length) {
      const needs = element("ul");
      for (const edge of row.edges) needs.append(element("li", `${edge.id} (${edge.owner ? display(edge.owner) : edge.source?.seat || "unresolved"}) → ${row.job.id} · ${edge.content}${edge.inherited ? " · expanded seat-wide prerequisite" : ""}`));
      item.append(needs);
    } else item.append(element("small", "No task prerequisites."));
    if (row.missingSeats.length) item.append(element("p", "Seat-wide prerequisites without tasks: " + row.missingSeats.join(", ")));
    list.append(item);
  }
  if (!rows.length) list.append(element("p", "No tasks yet. Add work in the plan editor."));
  panel.append(list);
}
document.addEventListener("apollo-plan-change", () => { journeyState(); renderTaskLinks(); renderWorkDependencies(); });

let versionRows = [], versionAfter = null, versionDefault = null, versionBusy = false, versionEpoch = 0;
const configPanel = $("configuration-library");
function versionLabel(row) { return row.kind + " · " + row.id.slice(0,12) + (row.retired ? " · retired" : "") + (row.id === versionDefault ? " · project default" : ""); }
async function versionWork(fn) {
  if (versionBusy) return;
  versionBusy = true; const token = versionEpoch;
  const content = $("configuration-content"); content.inert = true;
  try { await fn(() => token === versionEpoch && profileDialog.open && configPanel.open); }
  catch (error) { if (token === versionEpoch) $("version-message").textContent = error.message; }
  finally { versionBusy = false; content.inert = false; }
}
async function fetchVersions(current, more = false, selected = "") {
  const result = await api("profile-versions", more ? {after:versionAfter} : {});
  if (!current()) return;
  versionRows = more ? [...new Map([...versionRows, ...result.versions].map(row => [row.id,row])).values()] : result.versions;
  versionAfter = result.next_after; versionDefault = result.default;
  renderVersions(selected);
}
function renderVersions(selected = "") {
  const area = $("configuration-content");
  area.replaceChildren(element("p", "Project-local immutable versions. Reusable instructions, runtime and team defaults are separate from project access and tool grants. Workflow defaults are not automatically applied to a run.", "hint"));
  const message = element("p"); message.id = "version-message"; message.setAttribute("role","status");
  const actions = element("div", undefined, "journey-actions");
  actions.append(button("Pin selected named profile", () => versionWork(async current => {
    if (!profilePreview) throw Error("Select a named profile and wait for its preview first.");
    const name = profileChoice;
    const result = await api("profile-pin", {name});
    if (current()) { await fetchVersions(current, false, result.id); $("version-message").textContent = "Pinned a grant-free configuration. Local guidance references are excluded."; }
  })), button("Refresh versions", () => versionWork(current => fetchVersions(current))));
  if (versionAfter) actions.append(button("Load more versions", () => versionWork(current => fetchVersions(current, true, picker.value))));
  area.append(actions);
  const picker = field(area,"Saved component",select([["","Choose a version"],...versionRows.map(row => [row.id,versionLabel(row)])],selected));
  const info = element("div"); area.append(info);
  const inspectVersion = () => versionWork(async current => {
    const key = picker.value; info.replaceChildren();
    if (!key) return;
    const row = versionRows.find(item => item.id === key);
    const doc = await api("profile-version", {version_id:key});
    if (!current() || picker.value !== key) return;
    info.append(element("h3",versionLabel(row)));
    const details = element("details"); details.append(element("summary","Exact immutable definition"),element("pre",JSON.stringify(doc,null,2))); info.append(details);
    const controls = element("div", undefined, "journey-actions");
    if (row.kind === "profile" && !row.retired) {
      const name = input(info,"Restore as new named profile","",()=>{}); name.maxLength = 80;
      controls.append(button("Restore a named copy", () => versionWork(async active => {
        if (!name.value.trim()) throw Error("Enter a new profile name.");
        const result = await api("profile-restore", {name:name.value.trim(),version_id:key});
        if (active()) { await refreshCatalog(); $("version-message").textContent = `Restored ${result.name}. Reopen the library to apply or edit the named copy. Workflow settings remain explicit.`; }
      })), button("Set as project default", () => versionWork(async active => {
        await api("profile-default", {version_id:key}); if (active()) await fetchVersions(active,false,key);
      })));
    }
    if (!row.retired) controls.append(button("Retire version", () => {
      if (!window.confirm("Retire this version for new selections? Historical approved plans retain it.")) return;
      versionWork(async active => { await api("profile-retire", {version_id:key}); if (active()) await fetchVersions(active,false,key); });
    }));
    info.append(controls);
  });
  picker.onchange = inspectVersion;
  area.insertBefore(button("Inspect selected version", inspectVersion), info);
  if (versionDefault) area.append(button("Clear project default", () => versionWork(async current => {
    await api("profile-default", {version_id:null}); if (current()) await fetchVersions(current);
  })));
  if (!versionRows.length) area.append(element("p","No immutable component versions yet. Pin a named profile or create a component."));
  const composition = element("details"); composition.append(element("summary","Compose independent populations"),
    element("p","Enter two to eight typed profile version IDs, one per line. Repeating a version makes independent seats and groups. Connections and permissions between populations are never inferred.","hint"));
  const member = field(composition,"Add saved population",select([["","Choose a profile"],
    ...versionRows.filter(row=>row.kind==="profile" && !row.retired).map(row=>[row.id,versionLabel(row)])],""));
  member.dataset.composeProfile="";
  const addMember = button("Add population",()=>{
    if (!member.value) { member.focus(); return; }
    members.value=[...versions(),member.value].join("\n");
    updateComposition();
    member.focus();
  });
  composition.append(addMember);
  const members = input(composition,"Profile version IDs (ordered)","",()=>{},true);
  members.dataset.composeIds="";
  const versions = () => members.value.trim().split(/\s+/).filter(Boolean);
  const slots = input(composition,"Parallel slots","1",()=>{});slots.type="number";slots.min="1";slots.max=String(catalog.planning_limits.slots);
  const includeWorkflows=element("input");includeWorkflows.type="checkbox";
  const includeLabel=element("label");includeLabel.append(includeWorkflows," Include explicit one-claim report workflows and their bounded review policies");composition.append(includeLabel);
  const output = element("div");
  const populationCount = element("p");
  populationCount.setAttribute("role","status");
  composition.append(populationCount);
  function updateComposition() {
    output.replaceChildren();
    const count = versions().length;
    populationCount.textContent=count+" of 8 populations selected";
    addMember.disabled=count>=8 || !member.value;
  }
  member.onchange=()=>{addMember.disabled=versions().length>=8 || !member.value;};
  for (const control of [members,slots,includeWorkflows]) control.addEventListener("input",updateComposition);
  updateComposition();
  composition.append(button("Preview population composition",()=>versionWork(async current=>{
    const args={versions:versions(),slots:Number(slots.value),...(includeWorkflows.checked?{include_workflows:true}:{})};
    const data=await api("profile-compose",args);if(!current())return;
    output.replaceChildren(element("p",`${data.team.nodes.length} seats · ${data.components.length} independent populations`),
      element("p",data.team.architecture.groups.length+" groups · "+data.team.architecture.edges.length+
        " directed channels · "+data.team.slots+" parallel slots"),
      element("pre",JSON.stringify(data.components,null,2)));
    if(data.workflow)output.append(element("h4","Remapped workflow (not an approved run)"),element("pre",JSON.stringify(data.workflow,null,2)));
    output.append(button("Pin exact composition",()=>versionWork(async active=>{
      if (JSON.stringify(versions())!==JSON.stringify(args.versions) || Number(slots.value)!==args.slots ||
          includeWorkflows.checked!==Boolean(args.include_workflows)) {
        output.replaceChildren();
        throw Error("Preview the changed populations again.");
      }
      const saved=await api("profile-compose",{...args,approval:data.id});
      if(active()){await fetchVersions(active,false,saved.profile);$("version-message").textContent="Pinned independent population composition. Restore and edit a named copy to add explicit connections.";}
    })));
  })),output);area.append(composition);
  const author = element("details"); author.append(element("summary","Create a reusable component"));
  const kind = field(author,"Component type",select([["role","Role instructions"],["agent","Agent runtime"],["team","Compose team"],["workflow","Workflow policy"],["profile","Compose team and workflow"]],"role"));
  const form = element("div"); author.append(form); area.append(author,message);
  const refs = (parent,label,type) => field(parent,label,select([["","Choose a version"],...versionRows.filter(row=>row.kind === type && !row.retired).map(row=>[row.id,versionLabel(row)])],""));
  function authorFields() {
    form.replaceChildren(); let build;
    if (kind.value === "role") {
      const role = field(form,"Compatibility base role",select(roles.map(role=>[role,labels[role]]),"worker"));
      const text = input(form,"Instructions","",()=>{},true);
      const label = input(form,"Custom role label (optional)","",()=>{}); label.maxLength=80;
      const capabilities = element("fieldset",undefined,"graph-checks");capabilities.append(element("legend","Custom role behaviors (no grants)"));
      const picks = ["report","edit","check","observe"].map(key=>{
        const row=element("label");const check=element("input");check.type="checkbox";check.value=key;check.checked=key==="report";
        row.append(check,key);capabilities.append(row);return check;
      });form.append(capabilities);
      const binding = field(form,"Job restriction",select([["","Use allowed behaviors"],
        ...["investigate","implement","verify","observe","consolidate","adjudicate","delegate","preserve-context","seek-information","answer-request"]
          .map(key => [key,key])],""));
      const rules = ApolloGraph.roleRules(form);
      build = () => {
        const limits = rules();
        if (!label.value.trim() && (binding.value || Object.keys(limits).length))
          throw Error("Enter a custom role label to save its restrictions.");
        const definition = {base_role:role.value, instructions:text.value};
        if (label.value.trim()) {
          definition.custom_role = {
            label:label.value, behaviors:picks.filter(p=>p.checked).map(p=>p.value), ...limits
          };
          if (binding.value) definition.custom_role.binding = binding.value;
        }
        return definition;
      };
    } else if (kind.value === "agent") {
      const role = refs(form,"Role version","role");
      const settings = {};
      for (const key of runtime) settings[key] = input(form,key[0].toUpperCase()+key.slice(1),"",()=>{});
      build = () => ({role:role.value,settings:Object.fromEntries(runtime.filter(key=>settings[key].value.trim()).map(key=>[key,settings[key].value.trim()]))});
    } else if (kind.value === "team") {
      form.append(element("p","Compose active agent versions. Legacy trees require one coordinator; typed architecture permits rootless/forest teams and custom roles. Add directed channels and groups in Architecture after restoring a named copy."));
      const topology=field(form,"Topology mode",select([["legacy","Legacy reporting tree"],["typed","Typed architecture"]],"legacy"));
      const slots = input(form,"Parallel slots","1",()=>{}); slots.type="number"; slots.min="1"; slots.max=String(catalog.planning_limits.slots);
      const roster = element("div"); form.append(roster);
      const members = [];
      const add = button("Add team member", () => {
        if (members.length >= catalog.planning_limits.seats) return;
        const item = element("section",undefined,"journey-card");
        const id = input(item,"Seat ID","",()=>{}), parent = input(item,"Reports to seat ID (empty for root)","",()=>{});
        const agent = refs(item,"Agent version","agent");
        const name = input(item,"Custom display name (optional)","",()=>{});
        const member = {id,parent,agent,name}; members.push(member);
        item.append(button("Remove member", () => { members.splice(members.indexOf(member),1); item.remove(); }));
        roster.append(item);
      });
      form.append(add);
      build = () => ({slots:Number(slots.value),nodes:members.map(member => ({id:member.id.value.trim(),parent:member.parent.value.trim() || null,
        agent:member.agent.value,name:member.name.value.trim(),name_mode:member.name.value.trim()?"custom":"id"})),
        ...(topology.value==="typed"?{architecture:ApolloGraph.initial()}: {})});
    } else if (kind.value === "workflow") {
      form.append(element("p","Pin a portable report-only execution specification with explicit participation, gates and retry policy. Empty specifications retain exact defaults. Local file/tool grants, external origins and native tools are not portable."));
      const participation=field(form,"Participation",select([["exact","Exact"],["minimum","Minimum"],["adaptive","Adaptive"]],"exact"));
      const attempts = field(form,"Maximum attempts per task",select([["1","1"],["2","2"],["3","3"]],"3"));
      const specification=input(form,"Portable job specification (JSON, optional)","",()=>{},true);
      build = () => ({participation:participation.value,max_attempts_per_job:Number(attempts.value),...(specification.value.trim()?{spec:JSON.parse(specification.value)}:{})});
    } else {
      const team = refs(form,"Team version (pin a named profile to create one)","team"), workflow = refs(form,"Workflow version","workflow");
      build = () => ({team:team.value,workflow:workflow.value});
    }
    form.append(button("Save immutable component", () => versionWork(async current => {
      const result = await api("profile-put", {definition:{kind:kind.value,definition:build()}});
      if (current()) { await fetchVersions(current,false,result.id); $("version-message").textContent = "Saved component " + result.id.slice(0,12) + "."; }
    })));
  }
  kind.onchange = authorFields; authorFields();
  // A saved selection may be on a different page; do not invent its record.
  if (picker.value) info.append(element("p", "Selected version. Choose Inspect selected version to view its definition."));
}
configPanel.querySelector("summary").addEventListener("click", event => { if (versionBusy) event.preventDefault(); });
configPanel.ontoggle = () => {
  ++versionEpoch;
  if (configPanel.open && profileDialog.open) {
    $("configuration-content").replaceChildren();
    const message = element("p","Loading project configuration versions…"); message.id="version-message";
    $("configuration-content").append(message);
    versionWork(current => fetchVersions(current));
  }
};

work(async () => {
  await ApolloProjects.init(() => {
    if (busy || planning.isBusy()) return "Wait for the current operation before switching projects.";
    if (dirty || planning.isDirty()) return "Save or reload the assignment and plan drafts before switching projects.";
  });
  await refreshCatalog();
  const last = ApolloJourney.resumeId(catalog.tickets, sessionStorage.getItem(ApolloProjects.key("builder-assignment")), rememberedNavigation("builder-assignment"));
  if (last) accept(await api("get", {id:last}));
  else render();
});
