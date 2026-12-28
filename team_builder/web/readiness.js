(() => {
  function element(tag, content, className) {
    const node = document.createElement(tag);
    if (content) node.textContent = content;
    if (className) node.className = className;
    return node;
  }

  function facts(rows) {
    const list = element("dl", null, "readiness-facts");
    for (const [label, value, className] of rows) {
      if (value) list.append(element("dt", label), element("dd", value, className));
    }
    return list;
  }

  function button(label, action, className) {
    const node = element("button", label, className);
    node.type = "button";
    node.addEventListener("click", action);
    return node;
  }

  function settings(values) {
    return Object.entries(values || {}).map(([name, value]) => `${name}: ${value || "unknown"}`).join(" · ");
  }

  function pathLines(paths) {
    return paths?.map(path => {
      const encoded = JSON.stringify(path).replace(/[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]/gu,
        character => `\\u{${character.codePointAt(0).toString(16)}}`);
      return path.trim() === path ? encoded.slice(1, -1) : encoded;
    }).join("\n");
  }

  function acceptanceFields(evidence) {
    return Object.entries(evidence || {}).map(([job, fields]) => `${job} · ${fields.join(", ")}`).join("\n");
  }

  const contextLabels = {
    assignment_intent: "Assignment intent", job_instruction: "Task instruction",
    seat_identity: "Seat identity", commit: "Plan commit", acceptance_observations: "Approved check observations",
    edit_contract: "Edit protocol and approved destinations", observer_metadata: "Selected lifecycle metadata",
    role_instructions: "Reusable role instructions", shared_guidance: "Selected shared guidance text", assignment_note: "Assignment notes",
    written_scope: "Written assignment scope", source: "Committed job files",
    dependency_outputs: "Dependency receipts and outputs", native_tool: "Approved native tool call",
    navigation: "Scoped code intelligence", native_skill: "Selected native report skill",
  };

  function contextFacts(context) {
    if (!context) return [];
    const names = keys => keys.map(key => contextLabels[key] || key).join(", ");
    return [
      ["Seat context mode", context.mode === "source-blind-acceptance" ? "Source-blind acceptance" : "Standard jobs"],
      ["Selected optional groups", names(context.selected) || "None"],
      ["Effective task inputs", names(context.effective)],
      ["Order-only dependencies", context.order_only_dependencies.join(", ")],
    ];
  }

  function seatInstructions(job, owner) {
    if (job.acceptance || job.kind === "tool") return null;
    return job.seat_instructions ??
      ((!job.context || job.context.effective.includes("role_instructions")) ? owner?.instructions : null);
  }

  function scopes(scope = {}) {
    const check = scope.check;
    const limits = check?.limits;
    return [
      ...contextFacts(scope.context),
      ["Permissions", scope.permissions?.join("\n")], ["Committed files", pathLines(scope.files), "readiness-paths"],
      ["Approved replacements", pathLines(scope.write_paths), "readiness-paths"],
      ["Approved new files", pathLines(scope.new_paths), "readiness-paths"],
      ["Native MCP input file", pathLines(scope.mcp?.files), "readiness-paths"],
      ["Allowed change paths", pathLines(scope.allowed_paths), "readiness-paths"],
      ["Base commit", scope.base], ["Head commit", scope.head],
      ["Check script", pathLines(check && [check.script.path]), "readiness-paths"],
      ["Reviewed script commit", check?.commit], ["Script blob", check?.script.blob],
      ["Candidate paths", pathLines(check?.paths), "readiness-paths"],
      ["Approved acceptance fields", acceptanceFields(scope.acceptance), "readiness-paths"],
      ["Acceptance proof", scope.acceptance_protocol],
      ["Check runtime", check?.runtime], ["Time limit", limits && `${limits.timeout_seconds} seconds`],
      ["Output limit", limits && `${limits.output_bytes.toLocaleString()} bytes`],
      ["Working directory limits", limits && `${limits.work_bytes.toLocaleString()} bytes · ${limits.work_entries} entries`],
    ];
  }

  const grants = {
    missing: "Missing grant", "saved-seat": "Saved seat grant", "prepared-job": "Prepared job grant",
    unverified: "Grant unverified", "native route unavailable": "Native tool route unavailable",
    "exact attempt input": "Exact input for this attempt",
  };

  const credentials = {
    "saved-project": "Saved for this project · acceptance unverified",
    "runtime-environment": "Present in runtime environment · acceptance unverified",
    present: "Present · acceptance unverified",
    missing: "Anthropic API key missing",
    unavailable: "Saved key status unavailable",
    unverified: "Presence unchecked",
  };

  const needsChecks = report => report.status === "checks-required" && !report.approval_blocked;

  function describePin(pin) {
    return [pin.ref, pin.status === "verified" ? "Registered pin" : "Pin unverified", grants[pin.grant],
      pin.sha256 && `Tool digest ${pin.sha256}`, pin.input_sha256 && `Input digest ${pin.input_sha256}`]
      .filter(Boolean).join("\n");
  }

  function renderJob(job, owner, reports, prepare, changed) {
    const report = reports[job.id];
    const article = element("article", null, "readiness-job");
    article.dataset.job = job.id;
    const route = report.route || {};
    const heading = element("h4", `${job.id} · ${owner?.name || job.seat}`);
    const badge = element("span", null, "readiness-state");
    const reason = element("p", null, "readiness-reason");
    const pinDetails = element("div");
    const dependencyDetails = element("div", null, "readiness-dependencies");
    const preview = element("div", null, "readiness-preview");
    const notice = element("p", null, "readiness-notice");
    notice.setAttribute("role", "status");
    let action;

    function updateSummary() {
      badge.textContent = report.ready ? "Ready at preview" : needsChecks(report) ? "Checks pending" : "Held";
      badge.dataset.ready = String(Boolean(report.ready));
      reason.textContent = [report.reason, report.remediation].filter(Boolean).join(" ");
      const effective = report.effective_capabilities;
      const toolStates = effective?.tools.map(tool => [tool.identity.ref, tool.implementation,
        ...Object.entries(tool.availability).map(([key, item]) => `${key}: ${item.state}`)].join(" · ")).join("\n");
      const directTools = effective?.controls.scoped_local_tools;
      const toolSummary = directTools && {
        "pending-plan-approval": directTools.names?.join(", "),
        "not-granted": "None",
        changed: "Tool contract changed. Preview the plan again.",
        unverified: "Tool contract could not be verified.",
      }[directTools.state];
      const controls = effective && Object.entries(effective.controls).filter(([key]) => key !== "scoped_local_tools")
        .map(([key, item]) => `${key}: ${item.state}`).join(" · ");
      pinDetails.replaceChildren(facts([["Tool pins", report.tools?.map(describePin).join("\n\n")],
        ["Effective availability", toolStates], ["Direct local tools", toolSummary], ["Additional Apollo authority", controls],
        ["Ambient native capabilities", effective?.ambient_native],
        ["Omitted seat tools", effective?.omitted_seat_tools?.join(", ")],
        ["Guidance delivery", effective && `${effective.guidance.delivery || "None"} · ${effective.guidance.native_activation} native activation`],
        ["Authority boundary", effective?.plan_authority]]));
      if (action) action.textContent = report.can_prepare ? "Preview scoped grant" : "Recheck grant";
    }

    function updateReadiness(result) {
      Object.assign(report, {can_prepare: false, approval_blocked: false, remediation: null}, result.readiness);
      updateSummary();
      changed();
    }

    function updateDependencies() {
      const lines = report.dependencies?.map(item => {
        const prerequisite = Object.hasOwn(reports, item.job) ? reports[item.job] : null;
        const state = !prerequisite ? "unresolved" : prerequisite.ready ? "awaiting receipt" :
          needsChecks(prerequisite) ? "checks pending" : "blocked";
        return `${item.job} · ${state}`;
      });
      dependencyDetails.replaceChildren(facts([["Prerequisite jobs", lines?.join("\n")]]));
    }

    function renderGrant(item, digest) {
      const grant = item.grant;
      preview.append(element("h5", "Grant preview"), facts([
        ["Change", "Record one local catalog grant"], ["Selection", item.selection],
        ["Owner and job", `${grant.seat} · ${grant.job}`], ["Tool and version", grant.tool],
        ["Tool digest", grant.tool_sha256], ["Input digest", grant.input_sha256],
        ["Assignment", `${grant.assignment} · revision ${grant.assignment_revision}`],
        ["Commit", grant.commit], ["Plan digest", grant.plan], ["Preview digest", digest],
        ...scopes(grant.scope),
      ]));
      const apply = button("Approve and apply grant", async () => {
        apply.disabled = true;
        action.disabled = true;
        notice.textContent = "Applying the approved grant…";
        try {
          const result = await prepare({job: job.id, digest, selection: item.selection});
          if (!article.isConnected) return;
          updateReadiness(result);
          notice.textContent = result.applied.length ? "Grant applied. Recheck the grant to verify there are no pending changes." :
            "No changes needed. The exact grant is already prepared.";
        } catch (error) {
          notice.textContent = error.message;
        } finally {
          preview.replaceChildren();
          action.disabled = false;
          if (article.isConnected) action.focus();
        }
      }, "primary");
      preview.append(apply);
    }

    if (prepare && (report.can_prepare || report.tools?.some(pin => pin.grant === "prepared-job"))) {
      action = button("Preview scoped grant", async () => {
        action.disabled = true;
        notice.textContent = "Checking the local grant…";
        preview.replaceChildren();
        try {
          const result = await prepare({job: job.id});
          if (!article.isConnected) return;
          updateReadiness(result);
          if (result.changes.length) {
            renderGrant(result.changes[0], result.digest);
            notice.textContent = "Review the exact scope before applying this grant.";
          } else {
            notice.textContent = result.ready ? "No changes needed. The exact grant is already prepared." : result.reason;
          }
        } catch (error) {
          notice.textContent = error.message;
        } finally {
          action.disabled = false;
        }
      });
    }
    updateSummary();
    updateDependencies();
    const credential = credentials[route.credential_source] || credentials[route.credential_status];
    const info = facts([
      ["Route", [route.name, route.version, needsChecks(report) ? null : route.status].filter(Boolean).join(" · ")],
      ["API endpoint", route.endpoint], ["Pinned account revision", route.account_revision, "readiness-paths"],
      ["CLI version check", route.cli_status],
      ["Sign-in route", [route.sign_in, route.sign_in_status].filter(Boolean).join(" · ")],
      ["Billing", route.billing && `${route.billing} · usage may incur charges`],
      ["API credential", [route.credential_reference, credential].filter(Boolean).join(" · ")],
      ["Requested settings", settings(report.requested)], ["Confirmed settings", settings(report.confirmed)],
      ["Permission profile", route.profile], ["Process lifecycle", report.containment],
      ["Live inference", route.live_inference], ["Native configuration", report.note], ...scopes(report.scope),
      ["Catalog dependencies", report.requirements?.map(item => `${item.name} · ${item.status}`).join("\n")],
    ]);
    article.append(heading, badge, reason, info, dependencyDetails, pinDetails);
    if (action) article.append(action, preview, notice);
    return {article, updateDependencies};
  }

  function render(container, result, {prepare, refresh, changed} = {}) {
    const heading = element("h3", "Task readiness");
    const section = element("section", null, "plan-readiness");
    const cards = [];
    function updatePlan() {
      for (const card of cards) card.updateDependencies();
      changed?.();
    }
    section.append(heading);
    for (const job of result.plan.jobs) {
      if (Object.hasOwn(result.readiness, job.id)) {
        const owner = result.plan.assignment?.seats?.find(seat => seat.id === job.seat);
        const card = renderJob(job, owner, result.readiness, prepare, updatePlan);
        cards.push(card);
        section.append(card.article);
      }
    }
    if (refresh) section.append(button("Recheck readiness", refresh));
    container.hidden = false;
    container.replaceChildren(section);
  }

  function navigation(nav) {
    const section = element("section",null,"navigation-review");
    const {binding,result} = nav, q = binding.request;
    section.append(element("h4","Code intelligence · " + (binding.backend === "scip" ? "SCIP" : "IntelliJ MCP")),
      element("p", (nav.delivery === "mcp" ? "One frozen MCP read" : "Managed report context") +
        " · " + q.operation + " · " + result.coverage + " · up to " + binding.limit + " locations"),
      facts([["Anchor",pathLines([q.path]) + " · " + q.line + ":" + q.column],
        ["Requested symbol",q.symbol],["Inspection scope",binding.inspection_scope],["Source revision",binding.revision],
        ["Server version",binding.backend === "intellij" ? result.provenance?.server_version || "Unknown" : null],
        ["Tool schema",result.provenance?.schema_sha256],["Index SHA-256",binding.identity?.artifact],
        ["Evidence SHA-256",nav.sha256],["Missing documents",String(result.missing_documents ?? "Unknown")],
        ["Locations", result.hits.map(hit => pathLines([hit.path]) + (hit.line ? ":" + hit.line : " (file only)")).join("\n") || "None reported","readiness-paths"]]));
    if (binding.backend === "intellij") section.append(element("p","IDE snapshot asserted by the operator. Name matches do not prove resolution.","hint"));
    return section;
  }

  function nativeSkill(skill) {
    const section = element("section");
    section.append(element("h4","Native skill · " + skill.source),
      element("p","Claude " + skill.version + " · /" + skill.name + " receives this report prompt only. No tools or hooks."),
      element("p","Revision " + skill.revision + " · SHA-256 " + skill.sha256,"readiness-paths"),
      element("pre",skill.content || "Open full preview to inspect the skill.","readiness-paths"));
    return section;
  }

  function inputFiles(job) {
    const files = [...(job.files || []), job.input_file, job.observed_file, job.mcp?.observed_file, job.check?.script];
    return [...new Set(files.filter(Boolean).map(file => file.path))];
  }

  function accessFacts(job) {
    const limits = job.direct?.limits;
    return [
      ["Native MCP tool", job.mcp?.tool],
      ["Native MCP input digest", job.mcp?.input_sha256],
      ["Targeted lexical query", job.retrieval_query, "readiness-paths"],
      ["Direct call limit", limits && `${limits.max_calls} calls per attempt`],
      ["Direct request limit", limits && `${limits.max_input_bytes.toLocaleString()} bytes per request`],
      ["Direct response limit", limits && `${limits.max_output_tokens.toLocaleString()} output tokens per call`],
      ["Project check script", pathLines(job.check && [job.check.script.path]), "readiness-paths"],
      ["Script commit", job.check?.commit],
      ["Candidate paths", pathLines(job.check?.paths), "readiness-paths"],
    ];
  }

  const count = (n, noun) => n + " " + noun + (n === 1 ? "" : "s");

  function accessSummary(plan) {
    const jobs = plan.jobs;
    const native = jobs.filter(j => j.kind !== "tool" && !j.merge);
    const writes = new Set(jobs.flatMap(j => [...(j.write_paths || []), ...(j.new_paths || [])]));
    const files = new Set(jobs.flatMap(inputFiles));
    const scopes = new Set(jobs.flatMap(job => job.check?.paths || []));
    const section = element("div",null,"plan-access");
    const counts = [];
    if (native.length) counts.push(count(native.length, "agent task"));
    if (files.size) counts.push(count(files.size, "listed input file"));
    counts.push(writes.size ? count(writes.size, "proposed file change") : "No file changes");
    const shared = jobs.filter(j => j.guidance || j.native_skill).length;
    if (shared) counts.push(count(shared,"task") + " with shared resources");
    if (scopes.size) counts.push(count(scopes.size, "candidate path"));
    for (const label of counts) section.append(element("span",label));
    return section;
  }

  function planAdvice(node, result, editJob) {
    const plan = result.plan;
    if (result.advice && (result.advice.helpers.length || result.advice.warnings.length || result.advice.windows.length || result.advice.observations?.length || result.plan.jobs.some(job => job.kind !== "tool"))) {
      const a = result.advice;
      const box = element("details",null,"preview-details");
      box.append(element("summary",a.mode.replaceAll("-"," ") + " · " + count(a.helpers.length,"helper job") + " · " +
        count(a.checks.length,"check")),element("p",a.reason),facts([
        ["Owner",a.owner],["Dependency depth",a.dependency_depth],["Potential concurrent seats",a.parallel_opportunity],
        ["Files read by multiple jobs",a.shared_read_paths],["Planned source bytes",a.source_bytes],
        ["Direct calls at most",a.first_attempt_direct_call_cap],["Installed launches",a.first_attempt_native_launches],
        ["Provider cost",a.first_attempt_direct_call_cap + a.first_attempt_native_launches ? "Unknown" : "No model calls"],
        ["Reserved for checks",a.protected?.protected_verification]
      ].map(([label,value])=>[label,String(value ?? "Unknown")])),element("p",a.basis));
      for (const helper of a.helpers) box.append(element("p",helper.seat + " · " + helper.job + " · " + helper.route +
        " · " + count(helper.read_files,"scoped file") + " · up to " + count(helper.starts,"start")));
      for (const history of a.observations || []) {
        const info = element("details");
        info.append(element("summary",history.jobs.join(", ") + " · " + count(history.calls,"comparable call")),
          element("p","Recent calls for this project, role, model, route, work type, source size class and limit policy. Direct ranges cover initial calls only. At least " + history.minimum + " complete reports required."));
        for (const [field, data] of Object.entries(history.fields)) {
          const span = data.span ? data.span.join("–") + " · median " + data.median :
            data.drift ? "recent usage shifted" : "insufficient coverage";
          info.append(element("p",field.replaceAll("_"," ") + " · " + span + " · " + data.missing + " unknown"));
        }
        box.append(info);
      }
      for (const cap of a.windows) box.append(element("p",cap.name + " · " + cap.available +
        " starts left locally · " + cap.ordinary + " before protected checks · resets " + new Date(cap.resets_at*1000).toLocaleString()));
      if (editJob && a.helpers.length) {
        for (const helper of a.helpers) box.append(button("Edit " + helper.job + " scope",() => editJob(helper.job)));
      }
      for (const warning of a.warnings) box.append(element("p",warning));
      node.append(box);
    }
    if (plan.task_context || plan.task_inputs || plan.task_decisions?.length) {
      const detail = element("details", null, "preview-details");
      const messages = plan.task_inputs?.messages || [], notes = plan.selected_notes || [];
      const destinations = plan.task_recipients || [];
      const decisions = plan.task_decisions || [];
      detail.append(element("summary",messages.length + " messages · " + notes.length + " notes · " + decisions.length + " decisions"),
        element("p", destinations.length ? "Owner jobs receiving this context · " + destinations.join(", ") :
          "No eligible owner job. These messages will remain pending."));
      for (const message of messages) detail.append(element("p","Message " + message.sequence + " · " + message.text));
      for (const note of notes) detail.append(element("p","Note v" + note.version + " · " + note.body));
      for (const decision of decisions) detail.append(element("p",decision.summary + " · " + decision.rationale));
      node.append(detail);
    }
    memoryPreview(node, plan);
  }

  function memoryPreview(node, plan) {
    const memory = plan.task_memory, memories = plan.memory_notes || [];
    if (memory && (memories.length || memory.omitted)) {
      const detail = element("details",null,"preview-details");
      detail.id = "preview-memory";
      const scopes = {session:"This chat", project:"This project", folder:"Folder", general:"All projects"};
      const seat = plan.assignment?.seats?.find(item => item.id === memory.owner);
      detail.append(element("summary", "Memory · " + memories.length + " selected"),
        element("p", "Recipient · " + (seat?.display_name || seat?.name || memory.owner)));
      if (memory.omitted) detail.append(element("p", memory.omitted + " eligible " +
        (memory.omitted === 1 ? "memory exceeds" : "memories exceed") + " the input budget."));
      for (const note of memories) {
        const entry = element("details");
        entry.append(element("summary", scopes[note.scope] +
          (note.scope === "folder" ? " · " + note.folder : "") + " · Version " + note.version),
          element("p", "Jobs · " + note.jobs.join(", ")),
          element("p", note.body, "preview-memory-body"));
        detail.append(entry);
      }
      node.append(detail);
    }
  }

  window.ApolloReadiness = {planAdvice, memoryPreview, navigation, nativeSkill, inputFiles, accessFacts, accessSummary, render, pathLines, acceptanceFields, contextFacts, contextLabels, seatInstructions, needsChecks};
})();
