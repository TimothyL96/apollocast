"use strict";

const ApolloIssueWorkflow = (() => {
  const maxDocument = 512 * 1024;
  const providerNames = { github: "GitHub", jira: "Jira", linear: "Linear" };

  function element(tag, text, className) {
    const node = document.createElement(tag);
    node.textContent = text ?? "";
    if (className) node.className = className;
    return node;
  }

  function details(items) {
    const list = element("dl", null, "issue-facts");
    for (const [label, value, monospace] of items) {
      const field = element("div");
      const definition = element("dd");
      definition.append(element(monospace ? "code" : "bdi", value));
      field.append(element("dt", label), definition);
      list.append(field);
    }
    return list;
  }

  function snapshot(result) {
    const {source, assignment, previous_source: previous, preview_digest: preview} = result;
    const content = document.createDocumentFragment();
    content.append(element("p", source.title, "issue-title"), details([
      ["Provider / site", providerNames[source.provider] + " · " + source.authority],
      ["Issue key / ID", source.key + " · " + source.id, true],
      ["Status", source.state || "Unspecified"],
      ["Updated (UTC)", source.updated_at, true],
      ["Obtained from", result.obtained_via === "export-file" ? "Local JSON export" : "Public GitHub API"],
      ["Source URL", source.url, true],
    ]), element("h4", "Issue description"));
    if (source.description_truncated) {
      content.append(element("p", "Showing the first 16,000 characters. The digest covers the full description.", "hint"));
    }
    const description = element("div", source.description || "No description supplied.", "issue-description");
    description.dir = "auto";
    if (source.description) {
      description.tabIndex = 0;
      description.setAttribute("role", "region");
      description.setAttribute("aria-label", "Issue description");
    }
    content.append(description, element("h4", assignment.id ? "Local assignment" : "Proposed assignment"),
      details([
        ["Title", assignment.title],
        ...(assignment.id ? [["ID / revision", assignment.id + " · " + assignment.revision, true]] :
          [["Team", "Delivery"]]),
        ["Acceptance criteria", assignment.has_acceptance_criteria ? "Already set" : "Empty"],
      ]));

    if (previous && result.action === "refresh-source") {
      content.append(element("h4", "Previous saved source"), details([
        ["Previous title", previous.title], ["Previous update (UTC)", previous.updated_at, true],
        ["Previous source", previous.obtained_via === "export-file" ? "Local JSON export" : "Public GitHub API"],
        ["Previous snapshot SHA-256", previous.sha256, true],
      ]));
    }
    content.append(details([
      ["Description SHA-256", source.description_sha256, true],
      [preview ? "Preview SHA-256" : "Saved source SHA-256", preview || result.source_sha256, true],
    ]));
    return content;
  }

  function bindIntake(api, {project, assignment, refreshAssignments, selectAssignment}) {
    const node = id => document.getElementById("issue-" + id);
    const dialog = node("dialog"), form = node("form"), result = node("result");
    const close = node("close"), previewButton = node("preview"), apply = node("apply"), edit = node("edit");
    const status = node("status"), heading = node("result-heading");
    const origin = node("origin"), provider = node("provider"), input = node("document");
    const file = node("file"), repository = node("repository"), number = node("number");
    const openAssignment = node("open-assignment"), applyHint = node("apply-hint");
    const controls = form.querySelectorAll("input, select, textarea, button");
    let request = 0, frozen = null, trigger = null;

    function showOrigin() {
      const publicIssue = origin.value === "public";
      node("local").hidden = publicIssue;
      node("public").hidden = !publicIssue;
      previewButton.textContent = publicIssue ? "Read GitHub and preview" : "Preview issue";
    }

    function open(saved = false) {
      ++request;
      frozen = null;
      trigger = node(saved ? "source" : "import");
      form.reset();
      input.readOnly = false;
      form.hidden = saved;
      controls.forEach(control => { control.disabled = false; });
      close.disabled = false;
      apply.hidden = edit.hidden = openAssignment.hidden = applyHint.hidden = result.hidden = true;
      node("snapshot").replaceChildren();
      status.textContent = "";
      node("heading").textContent = saved ? "Saved issue" : "Import issue";
      node("project").textContent = "Project · " + project();
      showOrigin();
      dialog.showModal();
      (saved ? node("heading") : origin).focus();
    }

    close.onclick = () => dialog.close();
    dialog.oncancel = event => { if (close.disabled) event.preventDefault(); };
    dialog.addEventListener("close", () => {
      if (dialog.open) return;
      ++request;
      frozen = null;
      form.reset();
      node("snapshot").replaceChildren();
      trigger?.focus({preventScroll: true});
    });
    node("import").onclick = () => open();
    node("source").onclick = async () => {
      const id = assignment();
      if (!id) return;
      open(true);
      const query = ++request;
      status.textContent = "Loading the saved issue…";
      try {
        const linked = await api("issue-saved", {assignment: id});
        if (query !== request || !dialog.open) return;
        node("snapshot").replaceChildren(snapshot(linked));
        heading.textContent = "Saved source snapshot";
        result.hidden = false;
        status.textContent = "";
      } catch (error) {
        if (query === request && dialog.open) status.textContent = error.message;
      }
    };
    origin.onchange = () => {
      status.textContent = "";
      showOrigin();
    };
    file.onchange = async () => {
      const [selected] = file.files;
      file.value = "";
      if (!selected) return;
      const query = ++request;
      input.value = "";
      input.readOnly = true;
      previewButton.disabled = true;
      status.textContent = "Reading the local export…";
      try {
        if (selected.size > maxDocument) throw Error("Issue JSON exceeds 512 KiB");
        const raw = new TextDecoder("utf-8", {fatal: true, ignoreBOM: true}).decode(await selected.arrayBuffer());
        if (query !== request || !dialog.open) return;
        input.value = raw;
        if (origin.value === "local") status.textContent = "Loaded " + selected.name + ". Preview it before applying.";
      } catch (error) {
        if (query === request && dialog.open && origin.value === "local") {
          status.textContent = error instanceof TypeError ? "Choose a UTF-8 issue JSON export." : error.message;
        }
      } finally {
        if (query === request && dialog.open) input.readOnly = previewButton.disabled = false;
      }
    };

    // The preview uses a copy of the controls and applies only that copy, including after a file is removed.
    form.onsubmit = async event => {
      event.preventDefault();
      if (previewButton.disabled) return;
      const publicIssue = origin.value === "public";
      const payload = publicIssue ? {repository: repository.value.trim(), issue: number.value.trim()} :
        {provider: provider.value, document: input.value};
      if (!publicIssue && new TextEncoder().encode(payload.document).byteLength > maxDocument) {
        status.textContent = "Issue JSON exceeds 512 KiB";
        return;
      }
      const query = ++request;
      controls.forEach(control => { control.disabled = true; });
      status.textContent = publicIssue ? "Reading the public GitHub issue…" : "Checking the issue export…";
      try {
        const proposal = await api("issue-preview", payload);
        if (query !== request || !dialog.open) return;
        frozen = {payload, digest: proposal.preview_digest};
        node("snapshot").replaceChildren(snapshot(proposal));
        heading.textContent = {
          create: "Create a local assignment",
          "refresh-source": "Refresh the linked issue",
          unchanged: "This issue is already up to date",
        }[proposal.action];
        apply.textContent = proposal.action === "create" ? "Create assignment" : "Apply source refresh";
        apply.hidden = proposal.action === "unchanged";
        applyHint.hidden = apply.hidden || !publicIssue;
        openAssignment.hidden = proposal.action !== "unchanged";
        openAssignment.dataset.assignment = proposal.assignment.id || "";
        edit.hidden = result.hidden = false;
        form.hidden = true;
        status.textContent = "";
        heading.focus();
      } catch (error) {
        if (query === request && dialog.open) status.textContent = error.message;
      } finally {
        if (query === request && dialog.open) controls.forEach(control => { control.disabled = false; });
      }
    };

    function openInputs() {
      frozen = null;
      result.hidden = true;
      form.hidden = false;
      (origin.value === "public" ? repository : input).focus();
    }

    edit.onclick = () => { status.textContent = ""; openInputs(); };
    apply.onclick = async () => {
      if (!frozen || apply.disabled) return;
      const {payload, digest} = frozen;
      apply.disabled = edit.disabled = close.disabled = openAssignment.disabled = true;
      status.textContent = payload.repository ? "Rechecking the public issue before applying…" : "Applying this preview…";
      try {
        const saved = await api("issue-apply", {...payload, digest});
        frozen = null;
        apply.hidden = edit.hidden = applyHint.hidden = true;
        openAssignment.hidden = false;
        openAssignment.dataset.assignment = saved.assignment.id;
        node("snapshot").replaceChildren(snapshot(saved));
        heading.textContent = {
          create: "Assignment created",
          "refresh-source": "Saved source refreshed",
          unchanged: "Assignment already up to date",
        }[saved.action];
        status.textContent = saved.action === "create" ?
          "Open the assignment to set acceptance criteria and plan work." : "The local assignment draft is unchanged.";
        heading.focus();
        await refreshAssignments();
      } catch (error) {
        status.textContent = error.message;
        openInputs();
      } finally {
        apply.disabled = edit.disabled = close.disabled = openAssignment.disabled = false;
      }
    };

    openAssignment.onclick = () => selectAssignment(openAssignment.dataset.assignment, () => {
      trigger = null;
      dialog.close();
    });
    return { sync: current => { node("source").hidden = !current; } };
  }

  function approvedExports(api, report, id) {
    if (report.verdict?.verdict !== "approved" || report.superseded_by || report.handoff.issues.length) return null;
    const {handoff_id: digest, handoff} = report;
    const section = element("section", null, "candidate-item issue-exports");
    section.append(element("h3", "Approved exports"),
      element("p", "The shareable Markdown summary records the approval and verified evidence."));
    const actions = element("div", null, "job-actions");
    const status = element("p");
    status.setAttribute("role", "status");
    let pending = false;
    if (handoff.delivery) {
      section.append(element("p", "The combined patch contains the approved file changes."),
        element("h4", "Approved changed paths"));
      const paths = element("ul", null, "issue-paths");
      for (const path of handoff.delivery.paths) {
        const item = element("li");
        item.append(element("code", path));
        paths.append(item);
      }
      section.append(paths);
    }
    function download(label, action, field, filename, type) {
      const button = element("button", label);
      button.type = "button";
      button.onclick = async () => {
        if (pending) return;
        pending = true;
        for (const control of actions.children) control.setAttribute("aria-disabled", "true");
        status.textContent = "Verifying the current approval…";
        try {
          const artifact = await api(action, {id, handoff: digest});
          if (!button.closest("dialog")?.open) return;
          const url = URL.createObjectURL(new Blob([artifact[field]], {type}));
          const download = element("a");
          download.href = url;
          download.download = filename;
          download.click();
          setTimeout(() => URL.revokeObjectURL(url), 1000);
          status.textContent = "Download requested.";
        } catch (error) {
          status.textContent = error.message;
        } finally {
          pending = false;
          for (const control of actions.children) control.removeAttribute("aria-disabled");
        }
      };
      actions.append(button);
    }
    download("Download handoff summary", "export-handoff", "summary", "apollo-handoff-" + digest.slice(0, 12) + ".md",
      "text/markdown;charset=utf-8");
    if (handoff.delivery) {
      download("Download approved patch", "export-patch", "patch", "apollo-" + handoff.delivery.id.slice(0, 12) + ".patch",
        "text/x-diff;charset=utf-8");
    }
    section.append(actions, status);
    return section;
  }

  return {bindIntake, approvedExports};
})();
