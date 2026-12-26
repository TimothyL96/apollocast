"use strict";

const TaskContinuity = (() => {
  const panel = () => document.getElementById("task-continuity");
  let active, epoch = 0;
  const node = (tag, text) => {
    const item = document.createElement(tag);
    if (text != null) item.textContent = text;
    return item;
  };
  const button = (text, action) => {
    const item = node("button", text);
    item.type = "button";
    item.onclick = action;
    return item;
  };
  function field(label, type, value) {
    const wrap = node("label", label), input = node("input");
    wrap.className = "field";
    input.type = type;
    input.value = value;
    wrap.append(input);
    return {wrap, input};
  }
  async function request(name, id, params = {}) {
    const {ok, data} = await ApolloProjects.request("tasks-" + name, {id, ...params},
      {signal:AbortSignal.timeout(15000)});
    if (!ok) throw Error(data.error || "The task request could not complete.");
    return data;
  }
  function noteExchange(task, work) {
    const panel = node("details"), content = node("div");
    panel.id = "note-exchange";
    panel.append(node("summary", "Project note exchange"), content);
    function body(text) {
      const literal = node("pre", text);
      literal.style.whiteSpace = "pre-wrap";
      literal.style.overflowWrap = "anywhere";
      return literal;
    }
    async function load() {
      const status = await request("note-exchange", task);
      if (!content.isConnected) return;
      const selection = node("fieldset"), choices = [];
      selection.append(node("legend", "Select up to eight notes to export"));
      for (const note of status.notes) {
        const label = node("label"), check = node("input");
        check.type = "checkbox";
        label.append(check, " ", note.summary, " · version " + note.version);
        choices.push({check, id:note.id, version:note.version});
        const line = node("p");
        line.append(label);
        selection.append(line);
      }
      if (!choices.length) selection.append(node("p", "No notes are available to this owner."));
      const exported = node("textarea");
      exported.readOnly = true;
      exported.hidden = true;
      exported.rows = 8;
      exported.id = "note-exported";
      exported.setAttribute("aria-label", "Exported project note Markdown");
      const exportButton = button("Export selected notes", () => work(async () => {
        const selected = choices.filter(choice => choice.check.checked)
          .map(({id, version}) => ({id, version}));
        const result = await request("note-export", task, {revision:status.revision, selected});
        if (!content.isConnected) return;
        exported.value = result.markdown;
        exported.hidden = false;
        exported.focus();
        exported.select();
      }));
      exportButton.id = "note-export";
      exportButton.disabled = true;
      selection.onchange = () => {
        const count = choices.filter(choice => choice.check.checked).length;
        exportButton.disabled = count < 1 || count > 8;
        exported.value = "";
        exported.hidden = true;
      };
      const input = node("textarea"), label = node("label", "Paste a project note Markdown bundle");
      input.rows = 6;
      input.id = "note-import-markdown";
      label.className = "field";
      label.append(input);
      const preview = node("div");
      preview.id = "note-import-preview";
      input.oninput = () => preview.replaceChildren();
      const review = button("Preview note import", () => work(async () => {
        const markdown = input.value;
        const params = {revision:status.revision, markdown};
        const result = await request("note-import", task, params);
        if (!content.isConnected || input.value !== markdown) return;
        const notes = result.proposal.notes.map((note, index) => {
          const detail = node("details");
          detail.append(node("summary", "Note " + (index + 1) + " · version " + note.version),
            body(note.body));
          return detail;
        });
        preview.replaceChildren(node("p", "Source task " + result.proposal.source_task + " · unverified reference"),
          ...notes, button("Save import proposal", () => work(async () => {
            await request("note-import", task, {...params, approval:result.id});
            if (!content.isConnected) return;
            await load();
            return "Note import proposal saved for this owner.";
          })));
      }));
      review.id = "note-import";
      const proposals = node("section");
      if (status.proposals.length) proposals.append(node("h4", "Recent import proposals"));
      for (const proposal of status.proposals) {
        const detail = node("details");
        detail.append(node("summary", proposal.notes.length + " notes · " + proposal.id.slice(0, 12)),
          node("p", "Source task " + proposal.source_task + " · unverified reference"),
          ...proposal.notes.map(note => body(note.body)));
        proposals.append(detail);
      }
      content.replaceChildren(selection, exportButton, exported, label, review, preview, proposals);
    }
    panel.ontoggle = () => { if (panel.open && !content.childElementCount) work(load); };
    return panel;
  }
  function draw(container, run, brief, schedule, output, work) {
    const first = node("section");
    first.append(node("h3", "Recipient brief"), node("p", brief.goal), node("p", brief.next_action));
    if (brief.same_commit === false) first.append(node("p", "The source revision changed since the prior approval."));
    for (const blocker of brief.blockers) first.append(node("p", blocker));
    if (brief.answers_owed.length) first.append(node("p", brief.answers_owed.length + " answers are still owed."));
    for (const entry of brief.decisions) {
      const detail = node("details");
      detail.append(node("summary", entry.summary), node("p", entry.rationale), node("small", entry.effective_at));
      first.append(detail);
    }
    for (const effect of brief.unresolved_effects) {
      first.append(button("Check action " + effect.id.slice(-8), () => work(async () => {
        const values = {revision:brief.revision, action:effect.id};
        const checked = await request("reconcile-effect", brief.task, values);
        output.textContent = checked.next_action;
        if (checked.proof) first.append(button("Confirm verified effect", () => work(async () => {
          await request("reconcile-effect", brief.task, {...values, approval:checked.digest});
          return "The retained effect was reconciled.";
        }, true)));
      })));
    }
    if (brief.wait) {
      first.append(button("Escalate wait", () => work(async () => {
        await request("wait", brief.task, {revision:brief.revision, operation:"escalate"});
        return "The blocker was recorded for human review.";
      }, true)));
      first.append(button("Clear resolved wait", () => work(async () => {
        await request("wait", brief.task, {revision:brief.revision, operation:"clear"});
        return "The task hold was cleared.";
      }, true)));
    }
    const decision = node("details");
    const summary = field("Decision", "text", ""), rationale = field("Rationale", "text", "");
    const share = node("select"), shareLabel = node("label", "Available to");
    shareLabel.className = "field";
    share.append(new Option("This owner", "author"), new Option("A reviewed replacement owner", "current-owner"));
    shareLabel.append(share);
    decision.append(node("summary", "Record a decision"), summary.wrap, rationale.wrap, shareLabel,
      button("Save decision", () => work(async () => {
        await request("decision", brief.task, {revision:brief.revision, summary:summary.input.value,
          rationale:rationale.input.value, visibility:share.value});
        return "Decision recorded for this project revision.";
      }, true)));
    first.append(decision);
    const second = node("section"), current = schedule.schedule;
    second.append(node("h3", "Recurring work"));
    if (current) {
      second.append(node("p", current.state + " · " + current.document.rule.time_zone));
      second.append(button("Check for due work", () => work(async () => {
        await request("schedule-tick", brief.task);
        return "Occurrences checked. Any due work still needs approval.";
      }, true)));
      if (current.state !== "cancelled") {
        const operation = current.state === "paused" ? "resume" : "pause";
        second.append(button(operation === "resume" ? "Resume schedule" : "Pause schedule", () => work(async () => {
          await request("schedule-control", brief.task, {revision:schedule.revision, operation});
          return "Schedule updated.";
        }, true)));
        let confirmed = false;
        const stop = button("Cancel schedule", () => {
          if (!confirmed) {
            confirmed = true;
            stop.textContent = "Confirm cancellation";
            return;
          }
          work(async () => {
            await request("schedule-control", brief.task, {revision:schedule.revision, operation:"cancel"});
            return "The recurrence was cancelled.";
          }, true);
        });
        second.append(stop);
      }
    }
    for (const item of schedule.occurrences.slice(-10).reverse()) {
      const line = node("p", item.local_due + " · " + item.state.replaceAll("-", " "));
      if (item.state === "approval-needed") {
        const url = new URL(ApolloProjects.url("/office"), location.origin);
        url.searchParams.set("assignment", run.plan.assignment.id);
        url.searchParams.set("assignment_revision", run.plan.assignment.revision);
        url.searchParams.set("task", brief.task);
        url.searchParams.set("occurrence", item.id);
        const link = node("a", "Review occurrence");
        link.href = url;
        line.append(" · ", link);
      }
      second.append(line);
    }
    const rule = node("details"), fields = node("div");
    rule.append(node("summary", "Configure recurrence"));
    fields.className = "task-row";
    const prior = current?.document.rule;
    const local = field("First due", "datetime-local", prior?.local_start || "");
    const zone = field("Time zone", "text", prior?.time_zone || "UTC");
    const expires = field("Expiry in UTC", "datetime-local", prior?.expires_at.slice(0, 16) || "");
    const days = field("Repeat every (days)", "number", String(prior?.interval_days || 7));
    const count = field("Occurrence limit", "number", String(prior?.max_occurrences || 4));
    const missed = node("select"), missedLabel = node("label", "Missed occurrences");
    missedLabel.className = "field";
    missed.append(new Option("Skip", "skip"), new Option("Keep the latest", "keep-latest"));
    missed.value = prior?.missed || "skip";
    missedLabel.append(missed);
    fields.append(local.wrap, zone.wrap, expires.wrap, days.wrap, count.wrap, missedLabel);
    rule.append(fields);
    const reviewed = node("p");
    rule.append(button("Preview recurrence", () => work(async () => {
      if (!local.input.value || !expires.input.value) throw Error("Enter the first due time and expiry.");
      const values = {revision:schedule.revision, rule:{local_start:local.input.value, time_zone:zone.input.value.trim(),
        expires_at:expires.input.value + ":00Z", interval_days:Number(days.input.value),
        max_occurrences:Number(count.input.value), missed:missed.value, grace_seconds:prior?.grace_seconds || 300}};
      const preview = await request("schedule-configure", brief.task, values);
      const selected = preview.rule;
      reviewed.replaceChildren(selected.local_start + " · " + selected.time_zone + " · " +
        selected.max_occurrences + " occurrences · expires " + selected.expires_at + " ",
        button("Enable reviewed recurrence", () => work(async () => {
          await request("schedule-configure", brief.task, {...values, approval:preview.digest});
          return "Recurrence enabled. Every occurrence needs a new plan approval and Start.";
        }, true)));
    })), reviewed);
    fields.oninput = () => reviewed.replaceChildren();
    second.append(rule);
    container.replaceChildren(first, second, noteExchange(brief.task, work));
  }
  function render(run, online) {
    const surface = panel(), id = run?.task?.active_run === run?.id ? run?.task?.current.id : null;
    if (!surface) return;
    if (!online || !id) {
      if (active) { epoch++; active = null; surface.replaceChildren(); }
      surface.hidden = true;
      return;
    }
    const identity = run.id + ":" + run.task.current.generation;
    if (active === identity) return;
    active = identity;
    const token = ++epoch, body = node("div"), output = node("p");
    output.setAttribute("role", "status");
    surface.hidden = false;
    surface.open = false;
    let busy = false;
    async function refresh() {
      const [brief, schedule] = await Promise.all([request("brief", id), request("schedule", id)]);
      if (token === epoch) draw(body, run, brief, schedule, output, work);
    }
    async function work(action, reload = false) {
      if (busy || token !== epoch) return;
      busy = true;
      try {
        const message = await action();
        if (token !== epoch) return;
        if (reload) await refresh();
        if (message) output.textContent = message;
      } catch (error) {
        if (token === epoch) output.textContent = error.message;
      } finally { busy = false; }
    }
    surface.replaceChildren(node("summary", "Continuity and recurring work"), button("Refresh", () => work(refresh)), output, body);
    surface.ontoggle = () => { if (surface.open && !body.childElementCount) work(refresh); };
  }
  return {render};
})();
