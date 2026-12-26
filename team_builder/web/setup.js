"use strict";

(() => {
  const options = $("setup-options");
  const previewButton = $("setup-preview");
  const applyButton = $("setup-apply");
  const refreshButton = $("setup-refresh");
  const message = $("setup-message");
  const harnessNames = {codex:"Codex", claude:"Claude Code", copilot:"GitHub Copilot"};
  const scopeNames = {user:"User scope", project:"Project scope", local:"Local project scope"};
  let loaded = false;
  let checking = false;
  let preview;
  const pages = ["team", "integrations", "project", "inventory", "provider"];

  function collapseSetup(content, id, label) {
    const details = element("details", undefined, "integration-details");
    details.id = id;
    content.before(details);
    details.append(element("summary", label), content);
    return details;
  }

  const nativeResources = collapseSetup($("native-catalog-heading").closest("section"), "native-resource-details", "Project resources and connections");
  const sharedSetup = collapseSetup($("shared-guidance-heading").closest("section"), "shared-guidance-details", "Shared instructions and skills");
  const projectDiscovery = collapseSetup($("discovery-heading").closest("section"), "project-discovery-details", "Local discovery");
  const projectPlan = $("setup-plan-heading").closest("section");
  projectPlan.append($("setup-open-integrations"));
  projectDiscovery.before(projectPlan);
  nativeResources.append($("integration-openchamber"));
  collapseSetup($("inventory-harnesses-heading").closest("section"), "inventory-discovery-details", "Harness discovery");

  function selections() {
    return Array.from(options.querySelectorAll(":checked"), input => input.value);
  }

  function controls() {
    options.disabled = checking;
    refreshButton.disabled = checking;
    previewButton.disabled = checking || !selections().length;
    applyButton.disabled = checking || !preview?.digest || preview.changes.every(entry => entry.present);
    applyButton.hidden = !preview;
    const reason = $("setup-preview-reason");
    reason.textContent = "Select an entry to preview its files.";
    reason.hidden = checking || selections().length > 0;
  }

  function clearPreview() {
    preview = null;
    $("setup-result").hidden = true;
    $("setup-files").replaceChildren();
  }

  function renderDiscovery(data) {
    $("setup-environment").replaceChildren(
      element("dt", "Git"), element("dd", data.git.discovered ? "Found on PATH" : "Missing from PATH"),
      element("dt", "Managed execution"), element("dd", data.process_containment.available ? "Local lifecycle available" : "Not yet qualified"));
    if (data.process_containment.reason) {
      $("setup-environment").append(element("dt", "Local lifecycle"), element("dd", data.process_containment.reason));
    }
    const harnesses = $("setup-harnesses");
    harnesses.replaceChildren();
    for (const [key, name] of Object.entries(harnessNames)) {
      const row = element("section", undefined, "harness-row");
      const dataRow = data.harnesses[key];
      const facts = element("ul");
      facts.append(element("li", dataRow.configured ? "Project marker present" : "Project marker missing"),
        element("li", dataRow.discovery === "launcher-only" ? "Launcher found; native execution unavailable" :
          dataRow.discovery === "invalid-override" ? "Check the explicit executable location" :
          dataRow.discovered ? "Installation found" : "Installation not found"));
      if (dataRow.route_reason) facts.append(element("li", dataRow.route_reason));
      row.append(element("h3", name), facts, element("span", "Unverified", "readiness-label"));
      harnesses.append(row);
    }
  }

  function renderFiles(result, applied = false) {
    $("setup-result-heading").textContent = applied ? "Prepared files" : "File preview";
    const entries = result.changes.map(entry => {
      const line = element("li");
      const change = entry.present ? "Present" : "Create";
      line.append(element("code", entry.path), element("span", change + " · " + entry.kind));
      return line;
    });
    $("setup-files").replaceChildren(...entries);
    $("setup-result").hidden = false;
  }

  async function perform(label, action, control, pending) {
    if (checking) return;
    checking = true;
    const original = control?.textContent;
    if (control) control.textContent = pending;
    controls();
    message.textContent = label;
    try { await action(); }
    catch (error) { message.textContent = error.message; }
    finally {
      if (control) control.textContent = original;
      checking = false;
      controls();
    }
  }

  function refresh() {
    return perform("Checking local discovery…", async () => {
      clearPreview();
      const [setup, {project}] = await Promise.all([api("runs-setup"), api("runs-projects", {limit:1})]);
      $("bound-project").textContent = project.path;
      renderDiscovery(setup);
      $("project-grid").hidden = false;
      loaded = true;
      message.textContent = "";
    });
  }

  function showSetup(page, harness) {
    if (page !== "provider") closeProviderApproval();
    for (const name of pages) {
      $(name + "-page").hidden = name !== page;
      $(name + "-setup").setAttribute("aria-pressed", String(name === page));
    }
    const heading = $(page + "-heading");
    if (page !== "team" && heading) {
      heading.tabIndex = -1;
      heading.focus();
    }
    if (page === "integrations") {
      refreshIntegrations();
      refreshNativeCatalog();
      refreshSharedGuidance();
    }
    if (page === "project" && !loaded) refresh();
    if (page === "inventory") refreshInventory(harness);
    if (page === "provider") refreshProviders();
  }

  for (const name of pages) $(name + "-setup").onclick = () => showSetup(name);
  refreshButton.onclick = refresh;
  options.onchange = () => { clearPreview(); message.textContent = ""; controls(); };
  previewButton.onclick = () => perform("Previewing selected project files…", async () => {
    clearPreview();
    const result = await api("runs-setup", {selections:selections()});
    preview = result;
    renderDiscovery(result);
    renderFiles(result);
    message.textContent = result.changes.every(entry => entry.present) ? "The selected entries are already present." :
      "Preview ready. Apply it to create the listed files and folders.";
  }, previewButton, "Previewing…");
  applyButton.onclick = () => perform("Applying the approved file preview…", async () => {
    const approved = preview;
    clearPreview();
    const result = await api("runs-setup-apply", {selections:approved.selections, digest:approved.digest});
    renderDiscovery(result);
    renderFiles(result, true);
    message.textContent = "Project entries prepared.";
  }, applyButton, "Applying…");

  // A single read-only view of the native resolver/route contract. Never mark
  // a CLI ready solely because its executable or version was observed.
  $("navigation-check").onclick = async () => {
    const output = $("navigation-status");
    $("navigation-check").disabled = true;
    output.textContent = "Checking project bindings…";
    try {
      const data = await api("runs-navigation");
      output.replaceChildren(element("h3",data.commit ? "Commit " + data.commit.slice(0,12) : "No committed revision"));
      for (const [key,label] of [["scip","SCIP index"],["intellij","IntelliJ MCP"]]) {
        const source = data[key];
        const row = element("p",label + " · " + (source.available ? "Bound" : "Unavailable"));
        output.append(row, element("p",source.reason,"hint"));
        if (source.available) output.append(element("p",source.operations.join(" · ") +
          " · Binding " + source.revision.slice(0,12),"hint"));
        if (source.launcher_on_path) output.append(element("p","IDE launcher found on PATH. Server compatibility is unverified.","hint"));
      }
    } catch (error) { output.textContent = error.message; }
    finally { $("navigation-check").disabled = false; }
  };

  const integrationsRefresh = $("integrations-refresh");
  const integrationsMessage = $("integrations-message");
  const integrationsContent = $("integrations-content");
  const integrationStates = {missing:"Not detected", "invalid-location":"Check installation path",
    "launcher-only":"Launcher only", "discovery-only":"Detected · execution pending",
    "host-blocked":"Detected · host blocked", "check-required":"Detected · checks required"};
  const jobLabels = {harness:"Report", edit:"Scoped edit"};
  let integrationSnapshot = null;
  let integrationBusy = false;

  function integrationFact(parent, title, value) {
    const line = element("div");
    line.append(element("dt", title), element("dd", value));
    parent.append(line);
  }
  const capabilityLabels = {report:"Report", scoped_edit:"Scoped edit", native_csv_grant:"Exact CSV grant",
    cold_session:"New session", cancel:"Cancel", resume:"Resume", fork:"Fork", compact:"Compact",
    steer:"Steer", external_mcp_grant:"External MCP grant", native_skill_grant:"Native skill grant",
    arbitrary_command:"Arbitrary command", native_child_control:"Native child control",
    plugins:"Plugins", skills:"Skills", connectors:"Connectors", models:"Models", instructions:"Instructions",
    native_tools:"Native tools", mcp_servers:"MCP servers", provider_connections:"Provider connections",
    session_metadata:"Session metadata", usage:"Usage", context:"Context", cache:"Cache", child_sessions:"Child sessions",
    load_session:"Load session", resume_session:"Resume session", close_session:"Close session",
    additional_directories:"Additional directories", system_prompt_append:"Append system guidance", system_prompt_override:"Override built-in guidance", mcp_http:"MCP HTTP", mcp_sse:"MCP SSE", auth_methods_advertised:"Auth methods",
    configured:"Configured", enabled:"Enabled", connected:"Connected", model_visible:"Model-visible",
    authorized:"Authorized", observed:"Observed"};
  const capabilityStates = {eligible:"Eligible route · checks required", blocked:"Blocked on current route",
    unsupported:"Not supported by Apollo route", unknown:"Unknown", uninspected:"Uninspected",
    "not-granted":"Not granted", yes:"Yes · source only", disabled:"Disabled in source",
    advertised:"Advertised", "not-advertised":"Not advertised"};
  function capabilityFacts(parent, values) {
    const facts = element("dl", undefined, "integration-facts");
    for (const [key, item] of Object.entries(values)) {
      integrationFact(facts, capabilityLabels[key] || key, capabilityStates[item.state] || "Unknown");
    }
    parent.append(facts);
  }
  function capabilityDetails(row) {
    const manifest = row.capability_manifest;
    const details = element("details", undefined, "integration-details capability-details");
    details.append(element("summary", "Capability inventory & effective availability"));
    details.append(element("p", "Route contracts describe Apollo controls, not the native application's full capabilities. No inventory grants authority."));
    details.append(element("h3", "Apollo route controls"));
    const effectiveControls = Object.fromEntries(Object.entries(manifest.controls).map(([key, item]) =>
      [key, row.version_compatibility === "mismatch" && item.state === "eligible" ? {...item, state:"blocked"} : item]));
    capabilityFacts(details, effectiveControls);
    details.append(element("h3", "Native resources and observations"));
    capabilityFacts(details, manifest.resources);
    details.append(element("h3", "Effective availability"));
    capabilityFacts(details, {...manifest.availability, enabled:row.version_compatibility === "mismatch" ?
      {state:"blocked"} : manifest.availability.enabled});
    details.append(element("p", "Provider connection is separate. Shared deployment, account, entitlement and actual billing are unknown."));
    if (manifest.provider.requested_billing_route) details.append(element("p", "Apollo route request: " + manifest.provider.requested_billing_route + ". Actual billing is not verified."));
    if (row.capability_check_available) {
      const check = button("Check ACP advertisement", () => checkIntegrationCapabilities(row));
      check.dataset.capabilityCheck = row.harness;
      details.append(check);
    }
    if (row.capability_observation) {
      const result = row.capability_observation;
      details.append(element("h3", "Disposable ACP startup · " + (result.state === "observed" ? "Observed" : "Unknown")),
        observation("Checked", result.checked_at), element("p", result.note));
      capabilityFacts(details, result.advertisements);
    }
    return details;
  }
  function nativeGuide(row) {
    const link = element("a", row.state === "missing" ? "Installation guide" : "Native setup guide", "integration-link");
    link.href = row.guide;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    return link;
  }
  function resourceLinks(row) {
    const section = element("details", undefined, "integration-details");
    section.dataset.resources = row.harness;
    section.append(element("summary", "Extensions & tools"));
    if (row.extension_inventory === "configured-sources") {
      section.append(button("MCP inventory", () => showSetup("inventory", row.harness)));
    }
    const source = button("", () => {
      const match = nativeCatalog?.sources.find(item => item.harness === row.harness && item.scope === "project");
      if (!match || catalogBusy) return;
      nativeResources.open = true;
      catalogSource.value = match.id;
      renderCatalogSource();
      catalogSource.focus();
    });
    source.dataset.catalogFor = row.harness;
    section.append(source);
    syncCatalogLink(source);
    const shared = button("Shared setup", () => {
      sharedSetup.open = true;
      for (const target of $("shared-guidance-list").querySelectorAll("[data-preview-harness]")) {
        if (target.value === row.harness) continue;
        target.value = row.harness;
        target.dispatchEvent(new Event("change"));
      }
      $("shared-guidance-heading").focus();
    });
    shared.dataset.sharedFor = row.harness;
    shared.disabled = sharedBusy;
    section.append(shared);
    return section;
  }

  function syncCatalogLink(link) {
    const available = nativeCatalog?.sources.some(item => item.harness === link.dataset.catalogFor && item.scope === "project");
    link.disabled = catalogBusy || !available;
    link.textContent = catalogBusy ? "Loading sources..." : available ? "Project resources" :
      nativeCatalog ? "No project catalog" : "Catalog unavailable";
  }

  function renderIntegrations(data) {
    $("integration-host-state").textContent = data.host.available ? "Available" : "Blocked";
    $("integration-host-state").dataset.state = data.host.available ? "available" : "blocked";
    $("integration-host-summary").textContent = data.host.reason || "";
    const cards = $("integration-cards");
    cards.replaceChildren();
    for (const row of data.harnesses) {
      const card = element("article", undefined, "integration-card");
      card.dataset.harness = row.harness;
      const header = element("header", undefined, "integration-card-header");
      const emblem = element("span", row.mark, "integration-mark");
      emblem.setAttribute("aria-hidden", "true");
      const heading = element("div");
      const name = element("h2", row.label);
      const mismatch = row.state === "check-required" && row.version_compatibility === "mismatch";
      const checkStatus = row.preflight?.state === "local-checks-passed" ? "Local checks passed" : row.preflight ? "Local check blocked" : null;
      const status = element("span", mismatch ? "Version incompatible" : checkStatus || integrationStates[row.state] || "Unknown", "integration-status");
      status.dataset.state = mismatch ? "blocked" : row.state;
      heading.append(name, status); header.append(emblem, heading);
      card.append(header);
      if (row.preflight?.state === "blocked" || ["invalid-location", "launcher-only", "host-blocked", "discovery-only"].includes(row.state))
        card.append(element("p", row.preflight?.note || row.reason, "integration-reason"));
      const facts = element("dl", undefined, "integration-facts");
      const versionNote = {"matches-pin":row.harness === "codex" ? "reviewed version" : "matches route pin",
        mismatch:row.harness === "codex" ? "no compatible operation established" : "incompatible with current route pin",
        unqualified:"no qualified version"}[row.version_compatibility];
      integrationFact(facts, "Version", row.version ? row.version + (versionNote ? " · " + versionNote : "") :
        (row.version_status === "unknown" ? "Could not verify" : "Not checked"));
      integrationFact(facts, "Account", row.preflight?.account === "local-sign-in" ? "Local sign-in detected" :
        row.preflight?.account === "native-unverified" ? "Managed by native CLI" : row.preflight ? "Unverified" : "Not checked");
      if (row.preflight) {
        integrationFact(facts, "Local checks", row.preflight.state === "blocked" ? "Blocked" : "Passed");
        integrationFact(facts, "Model access", "No inference attempted");
        const operationLabels = {report:"Reports", edit:"Scoped edits", acceptance:"Source-blind acceptance",
          mcp:"Scoped CSV MCP", "navigation-mcp":"Scoped navigation MCP"};
        const compatibilityLabels = {compatible:"Local compatibility checks passed", incompatible:"Incompatible",
          unqualified:"Version unqualified", unknown:"Could not verify", changed:"Installation changed", unavailable:"Unavailable"};
        for (const [id, operation] of Object.entries(row.preflight.operations || {})) {
          if (operationLabels[id]) integrationFact(facts, operationLabels[id], compatibilityLabels[operation.status] || "Unknown");
        }
      }
      integrationFact(facts, "Credentials", row.credential_observation ?
        ({present:"Metadata present", missing:"Metadata missing", unavailable:"Metadata unavailable"}[row.credential_observation.credential_state] || "Unknown") :
        "Not checked");
      integrationFact(facts, "Apollo route", row.job_types.length ? row.job_types.map(key => jobLabels[key] || key).join(" · ") + (row.protocol === "acp-v1" ? " (opt-in native ACP)" : " (restricted)") : "Discovery only");
      integrationFact(facts, "Extensions", row.extension_inventory === "configured-sources" ? "MCP sources available to inspect" : (row.extension_inventory === "guidance-only" ? "Instructions and skills available to inspect" : "Settings and skills available to inspect"));
      const checks = element("details", undefined, "integration-details");
      checks.dataset.integrationChecks = row.harness;
      checks.append(element("summary", "Runtime and account details"), facts);
      const actions = element("div", undefined, "integration-actions");
      const fallback = element("div", undefined, "integration-actions");
      (row.preflight_stamp ? fallback : actions).append(nativeGuide(row));
      if (row.inventory_stamp) {
        const list = element("div");
        list.setAttribute("role","status");
        const inspect = button("List installed plugins", async () => {
          if (!window.confirm("Read Claude’s installed plugin registry and provider declarations in " +
              row.inventory_source + "? No executable starts. Other project paths are omitted.\n\n" +
              row.installation.executable)) return;
          inspect.disabled = true;
          list.replaceChildren(element("p","Reading installed plugins…"));
          try {
            const data = await api("runs-integration-inventory",{stamp:row.inventory_stamp,approved:true});
            if (data.stamp !== row.inventory_stamp) throw Error();
            list.replaceChildren(element("p", "Claude registry v" + data.schema + " · " + data.registry +
              " · Partial inventory. Access and activation are unverified."));
            for (const plugin of data.plugins) list.append(element("p",plugin.name + " " + plugin.version +
              " · " + plugin.scope + " · Activation unknown"));
            if (!data.plugins.length) list.append(element("p","No installed plugins reported."));
            list.append(element("p","Provider and model declarations · " + data.source + " · " + data.settings));
            for (const item of data.providers) list.append(element("p",item.name +
              (item.enabled === false ? " · Disabled" : " · Declared")));
            if (!data.providers.length) list.append(element("p","No provider or model identified."));
          } catch {
            list.replaceChildren(element("p","Inventory unavailable. Refresh or inspect selected project resources."));
          } finally { inspect.disabled = false; }
        });
        fallback.append(inspect,list);
      }
      if (row.preflight_stamp) {
        const check = button(row.preflight ? "Recheck runtime" : "Check runtime", () => checkIntegrationVersion(row,true,check));
        check.dataset.runtimeCheck = row.harness;
        actions.append(check);
      }
      if (row.version_check_available) {
        const check = button(row.version_status === "not-checked" ? "Check version" : "Recheck version", () => checkIntegrationVersion(row));
        check.dataset.versionCheck = row.harness;
        fallback.append(check);
      }
      if (row.harness === "claude") {
        const check = button("Check credential metadata", () => checkIntegrationCredential(row));
        check.dataset.credentialCheck = row.harness;
        fallback.append(check);
      }
      checks.append(fallback);
      card.append(actions);
      const details = element("details", undefined, "integration-details");
      details.dataset.integrationInstallation = row.harness;
      details.append(element("summary", "Installation and route"), element("p", row.setup));
      const paths = element("dl", undefined, "integration-facts");
      integrationFact(paths, "Executable", row.installation.executable || row.installation.launcher || "Not detected");
      if (row.executable_override) integrationFact(paths, "Manual location",
        "Set " + row.executable_override + " to the full path of a trusted executable, then restart Apollo. Invalid paths block discovery.");
      if (row.configuration_scope) {
        const scope = row.configuration_scope;
        integrationFact(paths, "Configuration paths", scope.path_overrides.join(", ") || "Native defaults");
        integrationFact(paths, "Routing options", scope.routing_overrides.join(", ") || "Native defaults");
        integrationFact(paths, "Approval scope", "Changing these settings requires a new preview. Account access and file contents remain unverified.");
      }
      integrationFact(paths, "Active protocol", row.protocol || "None");
      integrationFact(paths, "Current version pin", row.expected_version || "Not qualified");
      if (row.activation) integrationFact(paths, "Experimental opt-in", row.activation + " = exact reviewed CLI version in Apollo's launching environment; restart and re-preview. Native qualification required.");
      integrationFact(paths, "Candidate protocols", row.candidate_protocols.join(" · ") || "None");
      integrationFact(paths, "Inference", "Not verified");
      details.append(paths);
      const technical = element("details", undefined, "integration-details integration-technical");
      technical.append(element("summary", "Technical details"), checks, details, capabilityDetails(row));
      card.append(resourceLinks(row), technical);
      cards.append(card);
    }
    $("integration-openchamber").textContent = "OpenChamber · " + data.openchamber.reason;
    integrationsContent.hidden = false;
  }
  function focusIntegrationAction(attribute, harness) {
    if ($("integrations-page").hidden) return;
    const action = integrationsContent.hidden ? null : integrationsContent.querySelector(`[data-${attribute}="${harness}"]`);
    for (let ancestor = action?.parentElement; ancestor && ancestor !== integrationsContent; ancestor = ancestor.parentElement)
      if (ancestor.tagName === "DETAILS") ancestor.open = true;
    (action || integrationsRefresh).focus();
  }
  async function refreshIntegrations() {
    if (integrationBusy) return;
    integrationBusy = true;
    integrationsRefresh.disabled = true;
    integrationsContent.inert = true;
    $("navigation-status").replaceChildren();
    integrationsMessage.textContent = "Finding local AI agents…";
    try {
      const data = await api("runs-integrations");
      // Retain observations only while the exact executable revision remains.
      for (const row of data.harnesses) {
        const prior = integrationSnapshot?.harnesses.find(item => item.harness === row.harness);
        if (prior && row.version_stamp && prior.version_stamp === row.version_stamp &&
            prior.expected_version === row.expected_version && prior.protocol === row.protocol &&
            prior.configuration_scope?.sha256 === row.configuration_scope?.sha256 &&
            integrationSnapshot.host.backend === data.host.backend) {
          row.version = prior.version;
          row.version_status = prior.version_status;
          row.version_compatibility = prior.version_compatibility;
          row.capability_manifest.identity.observed_version = prior.version;
          row.capability_observation = prior.capability_observation;
        }
      }
      integrationSnapshot = data;
      updateIntegrationHints(data);
      renderIntegrations(data);
      const found = data.harnesses.filter(row => row.installation.detected).length;
      integrationsMessage.textContent = `Found ${found} of ${data.harnesses.length} supported CLIs or launchers.`;
    } catch {
      integrationSnapshot = null;
      updateIntegrationHints(null);
      integrationsContent.hidden = true;
      integrationsMessage.textContent = "Could not load local discovery. Refresh to try again.";
    } finally {
      integrationBusy = false;
      integrationsRefresh.disabled = false;
      integrationsContent.inert = false;
    }
  }
  async function checkIntegrationCredential(row) {
    if (integrationBusy || !integrationSnapshot || row.harness !== "claude") return;
    if (!window.confirm("Check whether the selected project has saved credential metadata or a runtime environment variable for this restricted API route? No secret value, native account or model request will be read or sent.")) return;
    integrationBusy = true;
    integrationsRefresh.disabled = true;
    integrationsContent.inert = true;
    integrationsMessage.textContent = "Checking credential metadata…";
    try {
      const observed = await api("runs-integration-credential", {harness:row.harness, approved:true});
      if (observed.harness !== row.harness) throw Error("Observation changed");
      row.preflight = null;
      row.credential_observation = observed;
      renderIntegrations(integrationSnapshot);
      integrationsMessage.textContent = observed.note;
    } catch {
      delete row.credential_observation;
      renderIntegrations(integrationSnapshot);
      integrationsMessage.textContent = "Could not check credential metadata. Use Provider access or refresh.";
    } finally {
      integrationBusy = false;
      integrationsRefresh.disabled = false;
      integrationsContent.inert = false;
      focusIntegrationAction("credential-check", row.harness);
    }
  }
  async function checkIntegrationVersion(row, runtime=false, control) {
    if (integrationBusy || !integrationSnapshot || !row.version_stamp) return;
    const check = runtime ? (row.harness === "codex" ? "restricted-operation compatibility, instruction locations and local sign-in status" :
      row.harness === "claude" ? "version, policy and credential metadata" : "version and native configuration scope") :
      "version with a temporary configuration";
    if (!window.confirm("Check "+row.label+" "+check+"? Continue only if you trust this executable. No model prompt will be sent.\n\n"+row.installation.executable)) return;
    if (control) control.textContent = "Checking…";
    integrationBusy = true;
    integrationsRefresh.disabled = true;
    integrationsContent.inert = true;
    integrationsMessage.textContent = "Checking " + row.label + (runtime ? " runtime…" : " version…");
    try {
      const observed = await api(runtime ? "runs-integration-preflight" : "runs-integration-version",
        {harness:row.harness, stamp:runtime ? row.preflight_stamp : row.version_stamp, approved:true});
      if (runtime && observed.preflight_stamp !== row.preflight_stamp) throw Error("Route changed");
      row.preflight = runtime ? observed : null;
      if (runtime && row.harness === "claude") row.credential_observation = {credential_state:observed.credential};
      if (observed.version_stamp !== row.version_stamp || observed.harness !== row.harness ||
          observed.expected_version !== row.expected_version || observed.protocol !== row.protocol) throw Error("Observation changed");
      row.version = observed.version;
      row.version_status = observed.version_status;
      row.version_compatibility = observed.version_compatibility;
      row.capability_manifest.identity.observed_version = observed.version;
      updateIntegrationHints(integrationSnapshot);
      renderIntegrations(integrationSnapshot);
      integrationsMessage.textContent = observed.note;
    } catch {
      integrationSnapshot = null;
      updateIntegrationHints(null);
      integrationsContent.hidden = true;
      integrationsMessage.textContent = "Local check failed or the installation changed. Refresh before trying again.";
    } finally {
      integrationBusy = false;
      integrationsRefresh.disabled = false;
      integrationsContent.inert = false;
      focusIntegrationAction(runtime ? "runtime-check" : "version-check", row.harness);
    }
  }
  async function checkIntegrationCapabilities(row) {
    if (integrationBusy || !integrationSnapshot || !row.version_stamp || !row.capability_check_available) return;
    if (!window.confirm("Start the trusted " + row.label + " CLI for an ACP initialize-only diagnostic? It uses a disposable home and no model prompt, session creation or login. This is not a network or filesystem sandbox; native startup may have side effects.\n\n" + row.installation.executable)) return;
    integrationBusy = true;
    integrationsRefresh.disabled = true;
    integrationsContent.inert = true;
    integrationsMessage.textContent = "Checking ACP startup advertisement…";
    try {
      const observed = await api("runs-integration-capabilities", {harness:row.harness, stamp:row.version_stamp, approved:true});
      if (observed.version_stamp !== row.version_stamp || observed.harness !== row.harness) throw Error("Observation changed");
      row.capability_observation = observed;
      renderIntegrations(integrationSnapshot);
      integrationsMessage.textContent = observed.note;
    } catch {
      integrationSnapshot = null;
      updateIntegrationHints(null);
      integrationsContent.hidden = true;
      integrationsMessage.textContent = "ACP startup check failed or the installation changed. Refresh before trying again.";
    } finally {
      integrationBusy = false;
      integrationsRefresh.disabled = false;
      integrationsContent.inert = false;
      focusIntegrationAction("capability-check", row.harness);
    }
  }
  integrationsRefresh.onclick = refreshIntegrations;
  $("setup-open-integrations").onclick = () => showSetup("integrations");
  $("integrations-mcp").onclick = () => showSetup("inventory");
  $("integrations-provider").onclick = () => showSetup("provider");

  // Catalog observations are project-bound, read-only native metadata. They
  // are not admission inputs and are not folded into runtime route controls.
  const catalogContent = $("native-catalog-content");
  const catalogSource = $("native-catalog-source");
  const catalogMessage = $("native-catalog-message");
  const catalogLabels = {...harnessNames, opencode:"OpenCode", cline:"Cline"};
  let nativeCatalog, catalogBusy = false;

  function catalogDescription(item) {
    return `${catalogLabels[item.harness] || item.harness} · ${scopeNames[item.scope] || item.scope} · ${item.label || item.source}`;
  }
  function catalogRecordState(item) {
    if (item.availability.configured.state !== "yes") return "Historical · current state unknown";
    if (item.availability.enabled.state === "disabled") return "Disabled in source";
    if (item.availability.enabled.state === "yes") return "Enabled in source";
    return "Declared or present · loading unknown";
  }
  function renderCatalogSource() {
    const row = nativeCatalog?.sources.find(item => item.id === catalogSource.value);
    const content = $("native-catalog-records");
    content.replaceChildren();
    $("native-catalog-inspect").disabled = !row;
    const peers = nativeCatalog.sources.filter(item => item.id !== row?.id && item.freshness === "current");
    $("native-comparison").hidden = row?.freshness !== "current" || !peers.length;
    $("native-comparison-source").replaceChildren(...peers.map(item => new Option(catalogDescription(item), item.id)));
    $("native-comparison-result").replaceChildren();
    if (!row) return;
    const saved = row.observation;
    if (!saved) {
      content.append(element("p", "Uninspected. No source contents have been read."));
      return;
    }
    content.append(element("p", `${saved.state} · ${row.freshness} · ${saved.inspected_at}`));
    if (row.records.length) {
      const list = element("ul");
      for (const item of row.records) {
        const value = item.value && row.freshness === "current" ? ` · ${item.value}` : "";
        const conflict = item.possible_conflicts?.length ? ` · Possible overlap: ${item.possible_conflicts.join(", ")}` : "";
        const competing = item.competing_declarations?.length ? ` · Competing declarations: ${item.competing_declarations.map(peer => `${peer.source}: ${peer.name}${peer.value ? " = " + peer.value : ""}`).join(", ")}` : "";
        const blocked = item.disabled_in_sources?.length ? ` · Parent connector disabled in ${item.disabled_in_sources.join(", ")}` : "";
        list.append(element("li", `${item.kind}: ${item.name}${value} · ${catalogRecordState(item)}${blocked}${conflict}${competing}`));
      }
      content.append(list, element("p", row.records[0].precedence_note));
    } else content.append(element("p", "No retained declarations from this source. This is not proof that native resources are absent."));
    content.append(element("p", "Connected, model-visible, observed and authorized are not established; no execution grant."));
    content.append(button("Forget this observation", () => catalogRequest("native-catalog-forget", {source:row.id, revision:saved.revision})));
  }
  function renderNativeCatalog(data) {
    const previous = catalogSource.value;
    nativeCatalog = data;
    catalogSource.replaceChildren(...data.sources.map(item => {
      const option = element("option", `${catalogDescription(item)} · ${item.observation ? item.freshness : "Uninspected"}`);
      option.value = item.id;
      return option;
    }));
    if (data.sources.some(item => item.id === previous)) catalogSource.value = previous;
    renderCatalogSource();
    const groups = $("native-catalog-groups"), connections = $("native-catalog-connections");
    groups.replaceChildren(); connections.replaceChildren();
    const grouped = new Set();
    for (const group of data.groups) {
      const entry = element("div", undefined, "integration-details");
      entry.append(element("h4", group.state === "confirmed" ? "Confirmed shared gateway" : "Historical confirmation · reinspection required"));
      const list = element("ul");
      for (const item of group.members) {
        list.append(element("li", `${catalogDescription(item)} · ${item.name}`));
        if (group.state === "confirmed") grouped.add(item.id);
      }
      entry.append(list, element("p", "Separate connections. Account, model entitlement, rate limits and billing unknown."),
        button("Remove confirmation", () => catalogRequest("native-catalog-ungroup", {group:group.id})));
      groups.append(entry);
    }
    for (const item of data.connections.filter(item => !grouped.has(item.id))) {
      const label = element("label");
      const input = element("input"); input.type = "checkbox"; input.value = item.id;
      input.dataset.harness = item.harness;
      input.onchange = updateCatalogGroup;
      label.append(input, document.createTextNode(` ${catalogDescription(item)} · ${item.name} · Relationship unknown`));
      connections.append(label, element("div"));
    }
    if (!connections.children.length && !groups.children.length) connections.append(element("p", "No current provider declarations inspected."));
    catalogContent.hidden = false;
    updateCatalogGroup();
  }
  function selectedConnections() {
    return Array.from($("native-catalog-connections").querySelectorAll("input:checked"));
  }
  function updateCatalogGroup() {
    const selected = selectedConnections();
    $("native-catalog-group").disabled = catalogBusy || selected.length < 2 || selected.length > 8 ||
      new Set(selected.map(item => item.dataset.harness)).size !== selected.length;
  }
  function renderComparison(result) {
    const output = $("native-comparison-result");
    const count = result.differences.length;
    output.replaceChildren(element("p", count + (count === 1 ? " difference" : " differences") +
      " across the inspected declarations. Effective settings and access remain unknown."));
    const text = values => values ? values.map(item => {
      const state = item.enabled === true ? " (enabled)" : item.enabled === false ? " (disabled)" : "";
      return item.name + (item.value ? " = " + item.value : "") + state;
    }).join(", ") : "No declaration seen";
    const sources = [result.left, result.right].map(side => nativeCatalog.sources.find(source => source.id === side.source));
    const names = sources.map(source => sources[0].label === sources[1].label ?
      catalogDescription(source) : source.label);
    const list = element("ul");
    for (const entry of result.differences) {
      const item = element("li");
      const label = entry.kind.replaceAll("-", " ");
      item.append(element("strong", label.charAt(0).toUpperCase() + label.slice(1)));
      const values = element("dl", undefined, "integration-facts");
      integrationFact(values, names[0], text(entry.left));
      integrationFact(values, names[1], text(entry.right));
      item.append(values);
      list.append(item);
    }
    output.append(list);
  }
  $("native-comparison-source").onchange = () => $("native-comparison-result").replaceChildren();
  $("native-compare").onclick = () => {
    const selection = id => ({source:id, revision:nativeCatalog.sources.find(row => row.id === id).observation.revision});
    catalogRequest("native-catalog-compare", {left:selection(catalogSource.value), right:selection($("native-comparison-source").value)});
  };
  async function catalogRequest(action, values = {}) {
    if (catalogBusy) return;
    catalogBusy = true;
    document.querySelectorAll("[data-catalog-for]").forEach(syncCatalogLink);
    catalogContent.inert = true;
    $("native-catalog-refresh").disabled = true;
    catalogMessage.textContent = "Checking selected native metadata…";
    try {
      const result = await api("runs-" + action, values);
      if (action === "native-catalog-compare") renderComparison(result);
      else renderNativeCatalog(result);
      catalogMessage.textContent = "Local metadata only. No external connection or model request.";
    } catch (error) {
      nativeCatalog = null;
      catalogContent.hidden = true;
      catalogMessage.textContent = error.message + " Refresh the catalog before continuing.";
    } finally {
      catalogBusy = false;
      document.querySelectorAll("[data-catalog-for]").forEach(syncCatalogLink);
      catalogContent.inert = false;
      $("native-catalog-refresh").disabled = false;
      updateCatalogGroup();
    }
  }
  function refreshNativeCatalog() { return catalogRequest("native-catalog"); }
  catalogSource.onchange = renderCatalogSource;
  $("native-catalog-refresh").onclick = refreshNativeCatalog;
  $("native-catalog-inspect").onclick = () => {
    const row = nativeCatalog?.sources.find(item => item.id === catalogSource.value);
    if (row && window.confirm(`Inspect only ${catalogDescription(row)}? Retain selected identifiers, flags and file metadata in Apollo's local inventory. No instructions, credentials, helper commands or network access.`)) {
      catalogRequest("native-catalog-inspect", {source:row.id, approved:true});
    }
  };
  $("native-catalog-group").onclick = () => {
    if (window.confirm("Confirm these distinct native provider declarations refer to the same gateway? This is your assertion only. It does not merge settings, credentials, account identity, entitlements or authority.")) {
      catalogRequest("native-catalog-group", {connections:selectedConnections().map(item => item.value), approved:true});
    }
  };

  // Shared local references; no directory scans or native installs.
  const sharedMessage = $("shared-guidance-message");
  let sharedBusy = false, authorRevision = null;
  function referenceValues() {
    return {kind:$("shared-reference-kind").value, name:$("shared-reference-name").value.trim(),
      root:$("shared-reference-root").value.trim(), files:$("shared-reference-files").value.split(/\r?\n/).map(s => s.trim()).filter(Boolean), approved:true};
  }
  function authorFile(path = "", text = "") {
    const row = element("div", undefined, "execution-pair");
    const name = element("input"), body = element("textarea");
    name.value = path; name.placeholder = "Relative file path"; name.setAttribute("aria-label", "Relative file path");
    body.value = text; body.rows = 4; body.setAttribute("aria-label", "File text");
    row.append(name, body, button("Remove file", () => row.remove()));
    $("shared-author-files").append(row);
  }
  function authorReset() {
    authorRevision = null;
    $("shared-author-name").value = "";
    $("shared-author-kind").value = "instruction";
    $("shared-author-files").replaceChildren(); authorFile("instructions.md");
    $("shared-author-mode").textContent = "New local resource";
  }
  authorReset();
  $("shared-author-reset").onclick = authorReset;
  $("shared-author-add").onclick = () => { if ($("shared-author-files").children.length < 12) authorFile(); };
  $("shared-author-kind").onchange = () => {
    if (!authorRevision && $("shared-author-files").children.length === 1) {
      const path = $("shared-author-files").querySelector("input");
      if (["instructions.md", "SKILL.md"].includes(path.value)) path.value = $("shared-author-kind").value === "skill" ? "SKILL.md" : "instructions.md";
    }
  };
  async function sharedWork(work) {
    if (sharedBusy) return;
    sharedBusy = true;
    document.querySelectorAll("[data-shared-for]").forEach(link => { link.disabled = true; });
    sharedMessage.textContent = "Checking selected local resources…";
    try {
      const message = await work();
      sharedMessage.textContent = typeof message === "string" ? message : "Local resources checked. No native session started.";
    }
    catch (error) { sharedMessage.textContent = error.message; }
    finally {
      sharedBusy = false;
      document.querySelectorAll("[data-shared-for]").forEach(link => { link.disabled = false; });
    }
  }
  async function sharedList() {
    const result = await api("runs-shared-guidance");
    if (catalog) catalog.shared_guidance = result.resources.map(({source_root, ...item}) => item);
    if (draft) renderDefaults();
    $("shared-author-form").hidden = !result.author_supported;
    const list = $("shared-guidance-list"); list.replaceChildren();
    if (!result.resources.length) list.append(element("p", "No selected shared resources yet.", "hint"));
    for (const item of result.resources) {
      const card = element("section", undefined, "inventory-server");
      card.append(element("h3", `${item.name} · ${item.kind}`), element("p", `${item.origin} · ${item.state} · ${item.files.length} selected files`),
        element("p", item.files.map(file => file.path).join(", "), "hint"));
      if (item.imported_from) {
        const original = result.resources.find(resource => resource.ref === item.imported_from.ref);
        const status = original?.revision === item.imported_from.revision && original.state === "registered"
          ? "original registration current" : "original changed or unavailable";
        card.append(element("p", `Imported from revision ${item.imported_from.revision.slice(0, 12)} · ${status}. This copy is independent.`, "hint"));
      }
      const target = element("div"), scope = element("select"), harness = element("select");
      for (const name of ["codex", "claude", "copilot", "opencode", "cline"]) harness.add(new Option(name, name));
      for (const name of ["user", "project"]) scope.add(new Option(name, name));
      harness.dataset.previewHarness = "";
      harness.setAttribute("aria-label", "Native harness"); scope.setAttribute("aria-label", "Native scope");
      const route = {ref:item.ref, revision:item.revision};
      let previewGeneration = 0;
      for (const select of [harness, scope]) select.addEventListener("change", () => {
        previewGeneration++; target.replaceChildren();
      });
      card.append(harness, scope, button("Preview native setup", () => sharedWork(async () => {
        const generation = ++previewGeneration;
        const preview = await api("runs-shared-guidance-setup", {...route, harness:harness.value, scope:scope.value, approved:true});
        if (!target.isConnected || generation !== previewGeneration) return;
        target.replaceChildren(element("p", "Candidate path: " + (preview.target || "Unsupported") + " · " + preview.state),
          element("p", "Selected source root: " + preview.source_root), element("p", preview.precedence),
          element("p", preview.authentication), element("p", preview.reload),
          element("p", preview.dependency_coverage + " · " + preview.link_scope),
          element("p", guidanceDependencies(preview.dependencies)),
          element("p", "Native activation: " + preview.native_activation), element("p", preview.action));
        for (const alternative of preview.alternatives) {
          target.append(element("p", `Other project instructions · ${alternative.target} · ${alternative.state}`));
        }
        if (preview.undo_digest) {
          target.append(button("Remove managed CLAUDE.md link", () => sharedWork(async () => {
            if (!target.isConnected || generation !== previewGeneration) return;
            if (!window.confirm("Remove only the Apollo link at CLAUDE.md? The instruction file stays in place.")) return "Link kept.";
            await api("runs-shared-guidance-unlink", {...route, digest:preview.undo_digest, approved:true});
            await sharedList();
            return "Removed the project link. Reload existing sessions separately.";
          })));
        }
        if (preview.apply_supported) {
          const link = preview.link;
          const review = button("Review project link", () => sharedWork(async () => {
            const view = await api("runs-shared-guidance-view", {...route, approved:true});
            if (!target.isConnected || generation !== previewGeneration || view.resource.revision !== link.revision) return;
            review.replaceWith(element("p", link.project + "/" + link.target + " → " + link.source),
              element("pre", view.files[0].text),
              button("Create CLAUDE.md link", () => sharedWork(async () => {
                if (!target.isConnected || generation !== previewGeneration) return;
                if (!window.confirm("Link this instruction in " + link.project + "? Apollo checks the file only when creating this link. Future Claude Code sessions may load later edits.")) {
                  return "No link created.";
                }
                await api("runs-shared-guidance-link", {...route, digest:preview.link_digest, approved:true});
                await sharedList();
                return "Created a project link to " + link.source + ". Native loading is unverified. To undo, inspect this project link again before revising or forgetting the instruction.";
              })));
          }));
          target.append(review);
        }
      })), target);
      if (result.author_supported && item.origin === "reference" && item.state === "registered") {
        card.append(button("Import as owned copy", () => sharedWork(async () => {
          if (!window.confirm(`Copy these registered text files into a new private revision of ${item.name}?\n\n${item.files.map(file => file.path).join("\n")}\n\nFuture changes to the original will not update this copy.`)) return "Import cancelled.";
          await api("runs-shared-guidance-import", {...route, approved:true});
          await sharedList();
          return "Imported the selected files. Select the owned copy in the team or agent settings to use it.";
        })));
      }
      if (result.author_supported && item.origin === "owned" && item.state === "registered") card.append(button("Revise owned text", () => sharedWork(async () => {
        const view = await api("runs-shared-guidance-view", {...route, approved:true});
        authorRevision = route; $("shared-author-form").open = true;
        $("shared-author-kind").value = item.kind; $("shared-author-name").value = item.name;
        $("shared-author-files").replaceChildren(); for (const file of view.files) authorFile(file.path, file.text);
        $("shared-author-mode").textContent = "New revision of " + item.name;
      })));
      if (item.origin === "reference") card.append(button("Reinspect selected source", () => {
        $("shared-reference-form").open = true; $("shared-reference-kind").value = item.kind;
        $("shared-reference-name").value = item.name; $("shared-reference-root").value = item.source_root;
        $("shared-reference-files").value = item.files.map(file => file.path).join("\n");
        $("shared-reference-preview").replaceChildren(); $("shared-reference-inspect").focus();
      }));
      card.append(button("Forget registration", () => { if (window.confirm("Forget this local reference? Original and authored files are retained. Profiles referencing it need review.")) sharedWork(async () => {
        await api("runs-shared-guidance-forget", route); await sharedList();
      }); }));
      list.append(card);
    }
  }
  function refreshSharedGuidance() { return sharedWork(sharedList); }
  $("shared-guidance-refresh").onclick = refreshSharedGuidance;
  $("shared-reference-form").addEventListener("input", () => $("shared-reference-preview").replaceChildren());
  $("shared-reference-inspect").onclick = () => {
    const values = referenceValues();
    if (!window.confirm("Read only the selected local text files? Review them for private information before sending any approved plan to a native account.")) return;
    sharedWork(async () => {
      const result = await api("runs-shared-guidance-inspect", values);
      if (JSON.stringify(referenceValues()) !== JSON.stringify(values)) return "Selection changed. Inspect the current files again.";
      const preview = $("shared-reference-preview");
      preview.replaceChildren(element("p", result.resource.files.map(file => file.path + " · " + file.bytes + " bytes").join("; ")),
        button("Register this inspected revision", () => sharedWork(async () => {
          if (JSON.stringify(referenceValues()) !== JSON.stringify(values)) return "Selection changed. Inspect the current files again.";
          await api("runs-shared-guidance-register", {...values, digest:result.digest}); preview.replaceChildren(); await sharedList();
        })));
    });
  };
  $("shared-author-save").onclick = () => {
    const files = Object.create(null);
    for (const row of $("shared-author-files").children) {
      const path = row.querySelector("input").value.trim();
      if (Object.hasOwn(files, path)) { sharedMessage.textContent = "Duplicate path"; return; }
      files[path] = row.querySelector("textarea").value;
    }
    if (!window.confirm("Save these exact text files as a private Apollo-owned revision? Existing sources are not overwritten.")) return;
    sharedWork(async () => {
      await api("runs-shared-guidance-author", {kind:$("shared-author-kind").value, name:$("shared-author-name").value.trim(),
        files, ref:authorRevision?.ref || null, revision:authorRevision?.revision || null, approved:true});
      authorReset(); await sharedList();
    });
  };

  const inventoryContent = $("inventory-content");
  const inventorySources = $("inventory-sources");
  const inventorySource = $("inventory-source");
  const inventoryMessage = $("inventory-message");
  const inventoryRefresh = $("inventory-refresh");
  const approval = $("inventory-approval");
  const endpointField = $("inventory-endpoint-field");
  const endpoint = $("inventory-endpoint");
  let inventory, selectedSource, inventoryBusy = false, requestedHarness, approvedRequest;

  const inspectionLabels = {inspected:"Inspected", missing:"File missing", unavailable:"Could not inspect"};
  const checkLabels = {reachable:"Reachable", unreachable:"Unreachable", unknown:"Unknown"};
  const transportLabels = {http:"Streamable HTTP", stdio:"Standard I/O", sse:"SSE", unknown:"Unknown transport"};

  function sourceDetails({harness, scope, format}) {
    return [harnessNames[harness], scopeNames[scope] ?? scope, format?.toUpperCase()].filter(Boolean).join(" · ");
  }

  function badge(text, state = "neutral") {
    const label = element("span", text, "inventory-badge");
    label.dataset.state = state;
    return label;
  }

  function observation(label, value, tag = "p") {
    const line = element(tag, label + " ", "inventory-meta");
    const date = new Date(value);
    if (!value || !Number.isFinite(date.valueOf())) {
      line.append("Time unknown");
    } else {
      const time = element("time", date.toLocaleString(undefined, {
        year:"numeric", month:"short", day:"numeric", hour:"numeric", minute:"2-digit", timeZoneName:"short",
      }));
      time.dateTime = date.toISOString();
      line.append(time);
    }
    return line;
  }

  function toolList(names, wildcard = false) {
    const list = element("ul", undefined, "inventory-tools");
    for (const name of names) {
      const item = element("li");
      if (wildcard && name === "*") item.append("All tools (", element("code", name), ")");
      else item.append(element("code", name));
      list.append(item);
    }
    return list;
  }

  function toolNames(title, names, empty, note) {
    const section = element("div", undefined, "inventory-tool-group");
    section.append(element("h4", title), Array.isArray(names) && names.length ? toolList(names) : element("p", empty));
    if (note) section.append(element("p", note));
    return section;
  }

  function configuredTools({tool_filters:filters, declared_tools:declared}) {
    const title = "Declared tool filters";
    if (!filters) return toolNames(title, declared, declared === null ? "Unknown" : "No tool names declared in this file.");
    const section = element("div", undefined, "inventory-tool-group");
    const list = element("dl", undefined, "inventory-filters");
    for (const [label, names] of [["Allow", filters.allow], ["Deny", filters.deny]]) {
      const value = element("dd");
      if (names?.length) value.append(toolList(names, true));
      else value.append(names ? "Empty list" : "Not declared");
      list.append(element("dt", label), value);
    }
    section.append(element("h4", title), list);
    return section;
  }

  function serverCard(source, server) {
    const {check, checkable, enabled, name, transport} = server;
    const current = source.freshness === "current";
    const canCheck = current && transport === "http" && enabled !== false && checkable !== false;
    const card = element("article", undefined, "inventory-server");
    const header = element("header", undefined, "inventory-server-head");
    header.append(element("h3", name), badge(transportLabels[transport] ?? transportLabels.unknown, "neutral"),
      badge(!current ? "Historical enabled state" : enabled === true ? "Enabled in this file" : enabled === false ? "Disabled in this file" : "Enabled state unknown",
        current && enabled === true ? "positive" : "neutral"));
    card.append(header);
    const configuration = element("details", undefined, "integration-details inventory-server-config");
    configuration.append(element("summary", "Configuration details"));
    const manifest = inventory.capability_manifest.registrations.find(record => record.identity.source === source.id && record.identity.name === name);
    if (manifest) {
      const details = element("details", undefined, "integration-details mcp-effective");
      details.append(element("summary", "Effective availability & provenance"),
        element("p", "Configured and enabled describe this source only. Endpoint checks do not verify native connectivity, model visibility or managed calls."));
      capabilityFacts(details, manifest.availability);
      if (manifest.possible_conflicts.length) details.append(element("p", "Possible name conflict with " + manifest.possible_conflicts.join(", ") + ". Native precedence is unknown; registrations remain separate."));
      if (manifest.historical_overlaps?.length) details.append(element("p", "Historical name overlap with " + manifest.historical_overlaps.join(", ") + ". Not a current conflict."));
      configuration.append(details);
    }
    if (!current) card.append(element("p", "Historical observation only. Inspect again before relying on these details or checking the endpoint.", "inventory-meta"));
    if (current) {
      const options = inventory.sources.filter(item => item.id !== source.id);
      if (options.length) {
        const setup = element("details", undefined, "integration-details");
        const target = element("select");
        target.setAttribute("aria-label", "Native MCP configuration target");
        for (const item of options) target.add(new Option(item.label + " · " + item.harness, item.id));
        const result = element("div");
        let generation = 0;
        target.addEventListener("change", () => { generation++; result.replaceChildren(); });
        setup.append(element("summary", "Preview setup elsewhere"), target,
          button("Preview selected target", async () => {
            const request = ++generation;
            try {
              const data = await api("runs-mcp-setup-preview", {source:source.id, server:name, revision:source.inspection.revision, target:target.value, approved:true});
              if (!result.isConnected || request !== generation) return;
              result.replaceChildren(element("p", data.target.label + " · " + data.state),
                element("p", "Target observation: " + data.target_observation.freshness),
                element("p", data.precedence), element("p", data.authentication), element("p", data.action));
            } catch (error) { if (result.isConnected && request === generation) result.textContent = error.message; }
          }), result);
        configuration.append(setup);
      }
    }

    const columns = element("div", undefined, "inventory-server-body");
    const observedTools = element("section", undefined, "inventory-observation");
    const status = element("div", undefined, "inventory-observation-head");
    status.append(element("h4", "Last endpoint check"),
      badge(!current ? "Historical / unknown" : check ? checkLabels[check.status] ?? "Unknown" : "Unknown", current ? check?.status : "neutral"));
    observedTools.append(status);
    if (check) {
      const details = element("details", undefined, "integration-details");
      details.append(element("summary", "Recorded endpoint details"), observation("Checked", check.checked_at));
      details.append(toolNames("Advertised tool names", check.tools,
        Array.isArray(check.tools) && check.complete ? "The server advertised no tools." : "Unknown",
        Array.isArray(check.tools) && !check.complete ? "The tool list is incomplete." : ""));
      if (check.note) details.append(element("p", check.note, "inventory-meta"));
      observedTools.append(details);
    } else if (!current) {
      observedTools.append(element("p", "Inspect the source again to establish its current revision."));
    } else if (canCheck) {
      observedTools.append(element("p", "This endpoint has no saved check."));
    } else if (enabled === false) {
      observedTools.append(element("p", "This server is disabled in the file."));
    } else if (checkable === false) {
      observedTools.append(element("p", "This configuration leaves the server’s reachability from this host unknown."));
    } else {
      observedTools.append(element("p", "Endpoint checks support Streamable HTTP. Reachability for this transport is unknown."));
    }
    if (canCheck) {
      const checkButton = button("Check endpoint", () => openCheck(source, server));
      checkButton.setAttribute("aria-label", "Check endpoint for " + name);
      observedTools.append(checkButton);
    }
    const tools = element("details", undefined, "integration-details");
    tools.append(element("summary", "Tool declarations"), configuredTools(server));
    configuration.append(tools);
    columns.append(observedTools);
    card.append(columns, configuration);
    return card;
  }

  function renderSource(source) {
    inventorySource.replaceChildren();
    if (!source) {
      inventorySource.append(element("p", "No configuration sources are available."));
      return;
    }
    const {id, label, inspection} = source;
    const header = element("header", undefined, "inventory-source-head");
    const title = element("div");
    title.append(element("h2", label), element("p", sourceDetails(source), "inventory-meta"));
    const actions = element("div", undefined, "inventory-actions");
    actions.append(button(inspection ? "Inspect again…" : "Inspect source…", () => openInspection(source)));
    if (inspection) {
      actions.append(button("Forget observation", () => {
        updateInventory("forget", {source:id, revision:inspection.revision}, "Removing the saved observation…", "Saved observation removed.");
      }));
    }
    header.append(title, actions);
    inventorySource.append(header);
    if (!inspection) {
      inventorySource.append(element("p", "Approval is required to read this file. Its configuration and server reachability are unknown."));
      return;
    }

    const summary = element("div", undefined, "inventory-source-summary");
    summary.append(badge(inspectionLabels[inspection.state] ?? "Unknown", source.freshness === "current" ? inspection.state : "neutral"),
      observation("Inspected", inspection.inspected_at));
    inventorySource.append(summary);
    if (inspection.note) inventorySource.append(element("p", inspection.note));
    if (source.freshness !== "current") inventorySource.append(element("p", "Source revision is stale or unknown. Saved details are historical; inspect again to refresh.", "inventory-meta"));
    if (inspection.servers.length) {
      const list = element("div", undefined, "inventory-servers");
      list.append(...inspection.servers.map(server => serverCard(source, server)));
      inventorySource.append(list);
    } else if (inspection.state === "inspected") {
      inventorySource.append(element("p", "This file declared no MCP servers when inspected."));
    }
  }

  function overviewServer(source, {name, check}) {
    const item = element("li");
    const openSource = button("", () => {
      selectedSource = source.id;
      renderInventory();
      inventorySource.focus();
    });
    openSource.dataset.source = source.id;
    const title = element("span", undefined, "inventory-overview-server");
    title.append(element("strong", name), badge(source.freshness !== "current" ? "Historical" : check ? checkLabels[check.status] ?? "Unknown" : "Unchecked", source.freshness === "current" ? check?.status : "neutral"));
    openSource.append(title, element("small", [scopeNames[source.scope] ?? source.scope, source.label].join(" · ")));
    if (check) openSource.append(observation("Checked", check.checked_at, "span"));
    const count = Array.isArray(check?.tools) ? counted(check.tools.length, "advertised tool") +
      (check.complete ? "" : " · Partial listing") : "Tool count unknown";
    openSource.append(element("small", count));
    item.append(openSource);
    return item;
  }

  function renderOverview() {
    const counts = $("inventory-overview-counts");
    const groups = $("inventory-overview-groups");
    const totals = [];
    groups.replaceChildren();
    for (const harness of inventory.harnesses) {
      const group = element("section");
      const list = element("ul");
      for (const source of inventory.sources.filter(source => source.harness === harness.id)) {
        for (const server of source.inspection?.servers ?? []) list.append(overviewServer(source, server));
      }
      totals.push(harness.label + " " + list.children.length);
      group.append(element("h3", harness.label));
      group.append(list.children.length ? list : element("p", "No servers in saved inspections."));
      groups.append(group);
    }
    counts.textContent = totals.join(" · ");
  }

  function renderInventory() {
    const current = inventory.sources.find(source => source.id === selectedSource) ?? inventory.sources[0];
    selectedSource = current?.id;
    const restoreSourceFocus = inventorySources.contains(document.activeElement);
    inventorySources.replaceChildren();
    for (const source of inventory.sources) {
      const row = element("li");
      const selectSource = button("", () => { selectedSource = source.id; renderInventory(); });
      const chosen = source.id === selectedSource;
      selectSource.dataset.source = source.id;
      selectSource.setAttribute("aria-pressed", String(chosen));
      selectSource.append(element("strong", source.label),
        element("small", sourceDetails(source)),
        badge(source.freshness === "stale" ? "Stale · inspect again" : source.inspection ? inspectionLabels[source.inspection.state] ?? "Unknown" : "Uninspected",
          source.freshness === "current" ? source.inspection?.state : "neutral"));
      row.append(selectSource);
      inventorySources.append(row);
      if (restoreSourceFocus && chosen) selectSource.focus();
    }
    renderSource(current);
    renderOverview();

    $("inventory-harnesses").replaceChildren(...inventory.harnesses.flatMap(harness => [
      element("dt", harness.label), element("dd", harness.detected ? "Detected" : "Not detected"),
    ]));
    inventoryContent.hidden = false;
  }

  async function updateInventory(action, args, pendingLabel, successLabel) {
    if (inventoryBusy) return;
    inventoryBusy = true;
    inventoryRefresh.disabled = true;
    inventoryContent.inert = true;
    inventoryMessage.textContent = pendingLabel;
    try {
      inventory = await api("runs-mcp-" + action, args);
      // Every response contains the full inventory. Apply the most recent
      // navigation even if another agent opened the request.
      if (requestedHarness) {
        const source = inventory.sources.find(item => item.harness === requestedHarness);
        if (!source) throw new Error("No MCP source for this agent.");
        selectedSource = source.id;
      }
      renderInventory();
      inventoryMessage.textContent = successLabel;
    } catch (error) {
      inventoryMessage.textContent = args.endpoint ? error.message.replaceAll(args.endpoint, "the entered endpoint") : error.message;
    } finally {
      requestedHarness = null;
      inventoryBusy = false;
      inventoryRefresh.disabled = false;
      inventoryContent.inert = false;
      if (!$("inventory-page").hidden && document.activeElement === document.body) {
        (inventorySources.querySelector('[aria-pressed="true"]') ?? inventoryRefresh).focus();
      }
    }
  }

  function refreshInventory(harness) {
    requestedHarness = harness;
    inventoryContent.hidden = true;
    return updateInventory("inventory", {}, "Loading saved inventory...", "");
  }

  function showApproval(source, {title, description, submit, check = false}, request) {
    approvedRequest = request;
    $("inventory-approval-heading").textContent = title;
    $("inventory-approval-scope").textContent = source.label + " · " + sourceDetails(source);
    $("inventory-approval-description").textContent = description;
    $("inventory-approval-submit").textContent = submit;
    endpoint.value = "";
    endpoint.setCustomValidity("");
    endpoint.required = check;
    endpoint.disabled = !check;
    endpointField.hidden = !check;
    approval.showModal();
    (check ? endpoint : $("inventory-approval-cancel")).focus();
  }

  function openInspection(source) {
    showApproval(source, {
      title:"Allow one source inspection?",
      description:"Apollo Cast will read this configuration file and save its server metadata. " +
        "Refreshing may check its file identity (not its contents). Inspecting it again replaces that source’s earlier endpoint observations.",
      submit:"Approve and inspect",
    }, () => updateInventory("inspect", {source:source.id, approved:true}, "Inspecting selected source…", "Source inspection recorded."));
  }

  function openCheck(source, server) {
    showApproval(source, {
      title:"Check " + server.name,
      description:"Apollo Cast will reread this file to match the exact address to the configured server, then perform an unauthenticated MCP handshake and list advertised tools.",
      submit:"Approve and check",
      check:true,
    }, address => updateInventory("check", {source:source.id, server:server.name, endpoint:address, revision:source.inspection.revision, approved:true},
      "Checking endpoint and listing tools…", "Endpoint check recorded."));
  }

  inventoryRefresh.onclick = () => refreshInventory();
  $("inventory-open-providers").onclick = () => {
    showSetup("provider");
    $("provider-heading").focus();
  };
  $("inventory-approval-cancel").onclick = () => approval.close();
  approval.onclose = () => {
    if (!approval.open) { endpoint.value = ""; approvedRequest = null; }
  };
  endpoint.oninput = () => endpoint.setCustomValidity("");
  $("inventory-approval-form").onsubmit = event => {
    event.preventDefault();
    const request = approvedRequest;
    const address = endpoint.value;
    if (!endpoint.disabled) {
      const url = new URL(address);
      if (url.username || url.password || address.includes("?") || address.includes("#")) {
        endpoint.setCustomValidity("Enter the endpoint without credentials, a query, or a fragment.");
        endpoint.reportValidity();
        return;
      }
      if (url.protocol !== "https:" && url.protocol !== "http:") {
        endpoint.setCustomValidity("Enter an HTTP or HTTPS address.");
        endpoint.reportValidity();
        return;
      }
    }
    endpoint.value = "";
    approval.close();
    request?.(address);
  };

  const providerContent = $("provider-content");
  const providerRefresh = $("provider-refresh");
  const providerMessage = $("provider-message");
  const providerDialog = $("provider-approval");
  const providerKey = $("provider-key");
  const providerKeyError = $("provider-key-error");
  const providerError = "Enter an API key with 1 to 4096 printable characters and no spaces.";
  let providerBusy = false, providerRequest;

  function providerFacts(facts) {
    const list = element("dl", undefined, "provider-facts");
    for (const [label, value] of facts) {
      const fact = element("div");
      fact.append(element("dt", label), element("dd", value));
      list.append(fact);
    }
    return list;
  }

  function providerCard(provider, project) {
    const card = element("article", undefined, "provider-card");
    const header = element("header");
    const title = element("div");
    const heading = element("h2", provider.name);
    heading.id = "provider-card-" + provider.id;
    title.append(heading, element("p", provider.route));
    header.append(title);
    card.setAttribute("aria-labelledby", heading.id);
    card.append(header);

    if (provider.id !== "anthropic") {
      header.append(badge(provider.credential === "managed by harness" ? "Managed by harness" : "Discovery only"));
      card.append(element("p", provider.help, "provider-help"));
      return card;
    }

    card.classList.add("provider-card-featured");
    const details = element("details", undefined, "integration-details");
    details.append(element("summary", "Credential and endpoint details"), providerFacts([
      ["Project key", provider.stored ? "Encrypted record saved" : "Missing"],
      ["Runtime key", provider.environment_present ? "Environment variable detected" : "Environment variable missing"],
      ["API endpoint", provider.endpoint || "Unverified"],
      ["Credential for new plans", provider.selection || "Unverified"],
      ["Provider acceptance", "Unverified"],
    ]));
    card.append(element("p", provider.selection || "Credential route unverified"));
    const policy = provider.manageable ?
      "A plan binds the selected credential route. Preview and approve again after rotating or removing the saved key." :
      "Saving a project key requires Windows. A qualified runtime can use ANTHROPIC_API_KEY.";
    card.append(element("p", policy, "provider-help"));
    if (provider.manageable) {
      const actions = element("div", undefined, "provider-actions");
      const manageKey = button(provider.stored ? "Replace key…" : "Add key…",
        () => openProviderApproval(provider, project, false));
      manageKey.classList.add("primary");
      manageKey.dataset.providerAction = "save";
      manageKey.setAttribute("aria-haspopup", "dialog");
      actions.append(manageKey);
      if (provider.stored) {
        const removeKey = button("Remove key…", () => openProviderApproval(provider, project, true));
        removeKey.setAttribute("aria-haspopup", "dialog");
        actions.append(removeKey);
      }
      card.append(actions);
    }
    card.append(details);
    return card;
  }

  function renderProviders({providers, project}) {
    const featured = providers.filter(provider => provider.id === "anthropic");
    const other = providers.filter(provider => provider.id !== "anthropic");
    providerContent.replaceChildren(...featured.map(provider => providerCard(provider, project)));
    if (other.length) {
      const details = element("details", undefined, "integration-details");
      details.append(element("summary", "Other providers and native sign-in"), ...other.map(provider => providerCard(provider, project)));
      providerContent.append(details);
    }
    providerContent.hidden = false;
  }

  async function updateProviders(action, args, pending, success = "") {
    if (providerBusy) return;
    providerBusy = true;
    providerRefresh.disabled = true;
    providerContent.inert = true;
    providerMessage.textContent = pending;
    try {
      renderProviders(await api("providers-" + action, args));
      providerMessage.textContent = success;
    } catch {
      delete args.key;
      providerContent.hidden = true;
      providerMessage.textContent = action === "status" ? "Could not load provider status. Refresh status to try again." :
        "Could not update the project key. Review its current status before trying again.";
      if (action !== "status") {
        try { renderProviders(await api("providers-status", {})); }
        catch { providerMessage.textContent = "Could not load the current project key status. Refresh status to try again."; }
      }
    } finally {
      delete args.key;
      providerBusy = false;
      providerRefresh.disabled = false;
      providerContent.inert = false;
      if (!$("provider-page").hidden && document.activeElement === document.body) {
        const manageKey = !providerContent.hidden && providerContent.querySelector('[data-provider-action="save"]');
        (action !== "status" && manageKey ? manageKey : providerRefresh).focus();
      }
    }
  }

  function refreshProviders() {
    return updateProviders("status", {}, "Loading provider status…");
  }

  function clearProviderKey() {
    providerKey.value = "";
    providerKey.removeAttribute("aria-invalid");
    providerKeyError.textContent = "";
  }

  function closeProviderApproval() {
    clearProviderKey();
    providerRequest = null;
    if (providerDialog.open) providerDialog.close();
  }

  function openProviderApproval(provider, project, remove) {
    if (providerBusy) return;
    clearProviderKey();
    const verb = remove ? "Remove" : provider.stored ? "Replace" : "Save";
    $("provider-approval-heading").textContent = remove ? "Remove Anthropic API key?" :
      provider.stored ? "Replace Anthropic API key?" : "Add an Anthropic API key";
    $("provider-approval-project").textContent = "Project · " + project;
    $("provider-approval-description").textContent = remove ?
      "Remove this project’s encrypted key. Preview and approve again to select a runtime environment credential." :
      "Save this key encrypted for this project and Windows account. Preview and approve again to select this revision. Provider acceptance remains unverified.";
    $("provider-approval-submit").textContent = verb + " project key";
    $("provider-key-field").hidden = providerKey.disabled = remove;
    providerRequest = {provider:provider.id, approved:true, expected_revision:provider.revision};
    providerDialog.showModal();
    (remove ? $("provider-approval-cancel") : providerKey).focus();
  }

  function invalidProviderKey() {
    clearProviderKey();
    providerKey.setAttribute("aria-invalid", "true");
    providerKeyError.textContent = providerError;
    providerKey.focus();
  }

  providerRefresh.onclick = refreshProviders;
  $("provider-approval-cancel").onclick = closeProviderApproval;
  providerDialog.addEventListener("cancel", event => { event.preventDefault(); closeProviderApproval(); });
  providerDialog.addEventListener("close", () => { if (!providerDialog.open) closeProviderApproval(); });
  window.addEventListener("pagehide", closeProviderApproval);
  providerKey.oninput = () => {
    providerKey.removeAttribute("aria-invalid");
    providerKeyError.textContent = "";
  };
  providerKey.onpaste = event => {
    // Password inputs discard pasted line breaks before validation can see them.
    if (/[^\x21-\x7e]/.test(event.clipboardData?.getData("text") ?? "")) {
      event.preventDefault();
      invalidProviderKey();
    }
  };
  providerKey.onbeforeinput = event => {
    if (event.cancelable && /[^\x21-\x7e]/.test(event.data ?? "")) {
      event.preventDefault();
      invalidProviderKey();
    }
  };
  $("provider-approval-form").onsubmit = event => {
    event.preventDefault();
    if (!providerRequest || providerBusy) return;
    const args = providerRequest;
    const remove = providerKey.disabled;
    const hadKey = args.expected_revision !== null;
    if (!remove) {
      if (!/^[\x21-\x7e]{1,4096}$/.test(providerKey.value)) { invalidProviderKey(); return; }
      args.key = providerKey.value;
    }
    closeProviderApproval();
    if (remove) updateProviders("forget", args, "Removing the project key…", "Project key removed.");
    else updateProviders("save", args, "Saving the project key…", hadKey ? "Project key replaced." : "Project key saved.");
  };
})();
