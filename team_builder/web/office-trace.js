"use strict";

const OfficeTrace = (() => {
  const $ = id => document.getElementById(id);
  const names = {
    "plan-approved": "Plan approved",
    "run-started": "Run admitted",
    "run-launch-failed": "Scheduler launch failed",
    "attempt-started": "Attempt admitted",
    "attempt-dispatched": "Attempt dispatched",
    "dependency-handoff": "Prerequisite inputs prepared",
    "attempt-blocked": "Attempt blocked",
    "attempt-failed": "Attempt failed",
    "attempt-passed": "Attempt passed",
    "job-carried": "Earlier evidence carried forward",
    "review-verdict": "Human review recorded",
    "control-accepted": "Operator control accepted",
    "control-stale": "Operator control stale",
    "control-rejected": "Operator control rejected",
    "control-unknown": "Operator control outcome unknown",
  };
  const stages = {
    "session-opened": "Harness session opened",
    "turn-started": "Model turn started",
    "response-received": "Model response received",
    "tool-observed": "Harness tool activity observed",
    "tool-observations": "Harness tool activity summarized",
    "provider-warning": "Provider warning",
    "provider-failed": "Provider failure",
    "turn-completed": "Model turn completed",
  };
  const handoffNames = {
    "candidate-report": "Candidate report", "native-mcp-report": "Native MCP report",
    "tool-receipt": "Tool receipt", "patch-receipt": "Patch receipt",
    "approved-observations": "Approved observations", "dependency-evidence": "Prerequisite evidence",
  };
  const evidenceNames = {receipt: "receipt", candidate: "report", patch: "patch"};
  const harnessNames = {codex: "Codex harness", claude: "Claude Code harness", copilot: "Copilot ACP harness", cline: "Cline ACP harness", opencode: "OpenCode ACP harness"};
  const tokenNames = {
    input_tokens: "input", output_tokens: "output", cached_input_tokens: "cached input",
    cache_read_input_tokens: "cache read", cache_creation_input_tokens: "cache creation",
    reasoning_output_tokens: "reasoning output",
  };
  const title = key => key ? key[0].toUpperCase() + key.slice(1).replaceAll("-", " ") : "";
  const number = value => value?.toLocaleString() ?? "Unknown";
  const smallestDisplayedCost = 0.00000001;
  const usd = new Intl.NumberFormat(undefined, {
    style: "currency", currency: "USD", currencyDisplay: "code", maximumFractionDigits: 8,
  });

  function element(tag, text, className) {
    const item = document.createElement(tag);
    if (text) item.textContent = text;
    if (className) item.className = className;
    return item;
  }

  function timeAt(iso, full = false) {
    const value = new Date(iso);
    const item = element("time", full ? value.toLocaleString() : value.toLocaleTimeString());
    item.dateTime = iso;
    item.title = value.toLocaleString();
    return item;
  }

  function metric(label, value, note) {
    const item = element("div");
    const count = element("dd", value);
    if (note) count.append(element("small", note));
    item.append(element("dt", label), count);
    return item;
  }

  function reporting(item, label) {
    if (item?.observed == null) return metric(label, "Unknown");
    const coverage = item.coverage === "partial" ? "Partial coverage" : null;
    return metric(label, number(item.observed), coverage);
  }

  function attemptCoverage(item) {
    const observed = item?.attempts_reported || 0;
    const missing = item?.attempts_unknown || 0;
    const attempts = observed || missing ?
      observed + (observed === 1 ? " attempt reported" : " attempts reported") + " · " + missing + " unknown" : "";
    return item?.coverage === "partial" ? ["Subtotal · partial coverage", attempts].filter(Boolean).join(" · ") : attempts;
  }

  function costEstimate(value) {
    if (value == null) return "Unknown";
    if (value > 0 && value < smallestDisplayedCost) return "Less than " + usd.format(smallestDisplayedCost);
    return usd.format(value);
  }

  function renderUsage(usage, observations) {
    const area = $("trace-usage");
    const metrics = element("dl", null, "trace-metrics");
    const tokens = Object.entries(usage.tokens?.reported || {}).map(([key, count]) =>
      number(count) + " " + (tokenNames[key] || key.replaceAll("_", " ")));
    metrics.append(reporting(usage.model_requests, "Observed model generations"), reporting(usage.tool_calls, "Observed tool calls"),
      metric("Reported tokens", tokens.join(" · ") || "Unknown", attemptCoverage(usage.tokens)),
      metric("Reported cost estimate", costEstimate(usage.cost?.reported_usd), attemptCoverage(usage.cost)));
    area.replaceChildren(element("h3", "Observed usage"), metrics,
      element("p", "Totals reflect local records. Billed cost is unknown.", "trace-note"));
    if (observations) {
      const counts = element("details");
      counts.append(element("summary","Dispatch and reporting gaps"),
        element("p", observations.model_dispatches + " model dispatches · " + observations.unknown_sessions +
          " without a confirmed session · " + observations.unknown_generations + " without a confirmed generation"));
      if (observations.repeated_requests || observations.conflicting_attempts) {
        counts.append(element("p", observations.repeated_requests + " repeated request IDs · " +
          observations.conflicting_attempts + " attempts excluded for conflicting reports"));
      }
      for (const [reason, count] of Object.entries(observations.rejected))
        counts.append(element("p", reason.replaceAll("-"," ") + " · " + count));
      area.append(counts);
    }
  }

  function renderDay(day, replay, offset) {
    const area = $("trace-day");
    const heading = element("h3", replay ? "Day at this replay frame" : "Today in this run");
    const hours = String(Math.floor(Math.abs(offset) / 60)).padStart(2, "0");
    const minutes = String(Math.abs(offset) % 60).padStart(2, "0");
    const zone = day.timezone_basis === "fixed-offset" ?
      "UTC" + (offset < 0 ? "−" : "+") + hours + ":" + minutes + " (fixed offset)" : day.timezone;
    const scope = element("p", "Selected run only · " + (day.date || "Day unknown") + " · " + zone, "trace-note");
    const metrics = element("dl", null, "trace-metrics");
    const counts = [["Jobs started", day.jobs.started], ["Passed", day.jobs.passed],
      ["Failed", day.jobs.failed], ["Blocked", day.jobs.blocked], ["Jobs ended", day.jobs.ended],
      ["Attempts started", day.attempts.started], ["Attempts ended", day.attempts.ended], ["Retries", day.attempts.retried]];
    metrics.append(...counts.filter(([, count]) => count !== undefined).map(([label, count]) => metric(label, number(count))));
    area.replaceChildren(heading, scope, metrics);
    if (day.review?.approved || day.review?.changes_requested) {
      area.append(element("p", "Review decisions · " + day.review.approved + " approved · " +
        day.review.changes_requested + " changes requested", "trace-note"));
    }
    if (day.coverage === "partial") area.append(element("p", "Counts cover the recorded part of this day.", "trace-note"));
  }

  function create({api, seatName, evidence, badge, elapsedText, openRun}) {
    let current;

    function renderState(summary, overviewAt) {
      const area = $("trace-state");
      const hadFocus = area.contains(document.activeElement);
      const heading = element("div", null, "trace-state-line");
      heading.append(element("h3", "Run status"), badge(summary.launch_pending ? "launch" : summary.state || "Unknown"));
      area.replaceChildren(heading);
      if (summary.blocker) {
        const {job, seat, reason} = summary.blocker;
        const blocker = element("p");
        blocker.append(element("strong", seatName(seat) + " · " + job));
        if (reason || summary.reason) blocker.append(" · " + (reason || summary.reason));
        area.append(blocker);
      } else if (summary.reason) area.append(element("p", summary.reason));
      if (summary.action) {
        const action = element("p");
        action.append(element("strong", "Next action "), document.createTextNode(summary.action));
        area.append(action);
      }
      if (summary.superseded_by) {
        const successor = element("button", "Open successor run ↗", "text-button");
        successor.type = "button";
        successor.addEventListener("click", () => openRun(summary.superseded_by));
        area.append(successor);
        if (hadFocus) successor.focus({preventScroll: true});
      }
      if (summary.started_at || summary.ended_at || summary.elapsed_ms != null) {
        const timing = element("p", null, "trace-note");
        if (summary.started_at) timing.append("Started ", timeAt(summary.started_at, true));
        if (summary.ended_at) timing.append(summary.started_at ? " · Ended " : "Ended ", timeAt(summary.ended_at, true));
        if (summary.elapsed_ms != null) {
          timing.append(summary.started_at || summary.ended_at ? " · " : "", elapsedText(summary.elapsed_ms), " elapsed");
        }
        area.append(timing);
      }
      if (summary.waiting?.length) {
        const waits = element("ul", null, "trace-waiting");
        for (const wait of summary.waiting) {
          const item = element("li");
          item.append(element("strong", seatName(wait.seat) + " · " + wait.job));
          if (wait.reason) item.append(" · " + wait.reason);
          const dependencies = (wait.waiting_for || []).filter(job => !wait.reason?.includes(job));
          if (dependencies.length) item.append(" (" + dependencies.join(", ") + ")");
          waits.append(item);
        }
        area.append(waits);
      }
      if (overviewAt) {
        const captured = element("p", null, "trace-note");
        captured.append("Overview updated ", timeAt(overviewAt, true));
        area.append(captured);
      }
    }

    function party(actor) {
      if (!actor) return "";
      const owner = actor.seat ? seatName(actor.seat) : actor.kind === "operator" ? "Run operator" : actor.tool || title(actor.kind);
      return [owner, actor.job].filter(Boolean).join(" · ");
    }

    function attempts(item, ...actors) {
      const sources = [...new Set(actors.map(actor => actor?.attempt).filter(Boolean))];
      if (!sources.length) return;
      const context = element("small", (sources.length === 1 ? "Attempt " : "Attempts ") +
        sources.map(id => id.slice(0, 12)).join(" → "), "trace-note");
      context.title = sources.join(" → ");
      context.setAttribute("aria-label", (sources.length === 1 ? "Attempt " : "Attempts ") + context.title);
      item.append(context);
    }

    function refs(item, references, original = false) {
      for (const ref of references || []) {
        if (!evidenceNames[ref.kind]) continue;
        const type = (original ? "Open original " : "Open ") + evidenceNames[ref.kind];
        const trigger = element("button", type + " ↗", "text-button trace-reference");
        trigger.type = "button";
        trigger.addEventListener("click", () => evidence(ref.id || current.id, ref, trigger));
        item.append(trigger);
      }
    }

    function receiptKey(attempt, digest) {
      return attempt + ":" + digest;
    }

    function recordReceipts(context, references) {
      for (const ref of references || []) {
        if (ref.kind !== "receipt" || ref.id !== context.id) continue;
        const key = receiptKey(ref.attempt, ref.sha256);
        context.receipts.set(key, ref);
        for (const row of context.awaitingReceipt.get(key) || []) refs(row, [ref], true);
        context.awaitingReceipt.delete(key);
      }
    }

    function toolCall(context, event, call) {
      const target = call.tool || (call.kind === "acp-permission" ? "ACP authority request" : call.kind === "acp-tool" ? "ACP activity (identity unverified)" : title(call.kind));
      const state = call.state === "refused" ? "Client refusal response produced" :
        call.state === "permitted" ? "Reported permitted (check receipt evidence)" : title(call.state);
      const row = element("li", party(event.origin) + " → " + target + " · " + state);
      if (!call.receipt) return row;
      const observed = element("p", "Observed receipt digest " + (call.receipt_state === "unverified-terminal" ? "(no matching terminal receipt) " : ""));
      observed.append(element("code", call.receipt, "hash"));
      row.append(observed);
      const key = receiptKey(event.attempt, call.receipt);
      const reference = call.reference || context.receipts.get(key);
      if (reference) refs(row, [reference], true);
      else {
        const waiting = context.awaitingReceipt.get(key) || [];
        waiting.push(row);
        context.awaitingReceipt.set(key, waiting);
      }
      return row;
    }

    function handoffs(item, entries) {
      if (!entries?.length) return;
      const list = element("ul", null, "trace-handoffs");
      for (const handoff of entries) {
        const exchange = element("li");
        const stage = handoff.phase === "dispatched" ? "Authorized for dispatch" : "Prepared";
        const name = handoffNames[handoff.kind] || title(handoff.kind) || "Prerequisite evidence";
        exchange.append(element("strong", name), " · " + stage);
        const route = [party(handoff.origin), party(handoff.recipient)].filter(Boolean);
        if (route.length) exchange.append(element("p", route.join(" → "), "trace-parties"));
        attempts(exchange, handoff.origin, handoff.recipient);
        const contents = [];
        if (handoff.bytes != null) contents.push(number(handoff.bytes) + " bytes" + (handoff.truncated ? " · truncated excerpt" : ""));
        if (handoff.observation_keys?.length) contents.push("Approved fields " + handoff.observation_keys.join(", "));
        if (handoff.approved_route) {
          const graph = handoff.approved_route;
          contents.push("Planned channel: " + graph.kind + " · " + graph.pass_on);
          if (graph.correlation) contents.push("Correlation " + graph.correlation.slice(0,12));
        }
        if (contents.length) exchange.append(element("p", contents.join(" · "), "trace-note"));
        refs(exchange, handoff.references, true);
        list.append(exchange);
      }
      item.append(list);
    }

    function eventRow(context, event) {
      recordReceipts(context, event.references);
      const row = element("li", null, "trace-event");
      row.dataset.cursor = event.cursor;
      row.dataset.kind = event.kind;
      row.dataset.state = event.state || "";
      const time = element("div");
      time.append(timeAt(event.at));
      const item = element("div");
      const name = (names[event.kind] || stages[event.progress?.stage] || title(event.kind.replace(/^trace-/, ""))) + (event.progress?.provisional ? " (provisional)" : "");
      item.append(element("h4", name));
      if (event.state) item.append(badge(event.state));
      const route = [party(event.origin), party(event.recipient)].filter(Boolean);
      if (route.length) item.append(element("p", route.join(" → "), "trace-parties"));
      const details = element("p", null, "trace-context");
      attempts(details, event.origin, event.recipient, event);
      const facts = [
        event.action && title(event.action),
        event.job && ![event.origin?.job, event.recipient?.job].includes(event.job) && event.job,
        harnessNames[event.harness],
        event.timing?.preparation_ms != null && elapsedText(event.timing.preparation_ms) + " preparation",
        event.timing?.execution_ms != null && elapsedText(event.timing.execution_ms) + " execution",
        event.verdict && title(event.verdict),
      ];
      for (const fact of facts.filter(Boolean)) details.append(element("span", fact));
      if (details.childElementCount) item.append(details);
      if (event.causal) {
        const evidence = element("details");
        evidence.append(element("summary","Event references"), element("p","Event " + event.id));
        if (event.causal.parent) evidence.append(element("p","Parent " + event.causal.parent));
        evidence.append(element("p","Policy " + event.causal.policy_sha256));
        item.append(evidence);
      }
      if (event.reason) item.append(element("p", event.reason));
      if (event.next_action) item.append(element("p", event.next_action, "trace-note"));
      if (event.progress?.advice && event.progress.advice !== event.reason) {
        item.append(element("p", event.progress.advice, "trace-note"));
      }
      if (event.kind === "attempt-dispatched" && event.tool) {
        item.append(element("p", (party(event.recipient) || "Registered check") + " → " + event.tool, "trace-note"));
      }
      if (event.observer_metadata) {
        const observed = event.observer_metadata;
        item.append(element("p", `Scoped observer metadata: ${observed.events}/${observed.total} lifecycle events from ${observed.jobs.join(", ")}. No intervention authority. Digest ${observed.sha256}`, "trace-note"));
      }
      if (event.managed_capacity) item.append(element("p", "Managed descendant capacity: " + event.managed_capacity.active + " / " + event.managed_capacity.max_parallel + " at admission · root " + event.managed_capacity.root.slice(0,12), "trace-note"));
      if (event.adaptive_gate) {
        const gate=event.adaptive_gate;
        item.append(element("p", "Preapproved adaptive report " + (gate.selected ? "activated" : "skipped") + " after " + gate.sources.map(source=>source.job+" · "+source.kind).join(", ") + ". No new authority.", "trace-note"));
        if(gate.vetoed?.length)item.append(element("p","Vetoed by recorded terminal events: "+gate.vetoed.join(", "),"trace-note"));
        if(gate.council){
          const c=gate.council;
          item.append(element("p",`Council: ${c.support}/${c.minimum_support} required support · ${c.reason}. Advice is not verification.`,"trace-note"));
          for(const vote of c.votes)item.append(element("p",vote.job+" · "+vote.recommendation+(vote.report_sha256?" · report "+vote.report_sha256.slice(0,12):""),"trace-note"));
        }
      }
      if (event.observer_trigger) item.append(element("p", "Conditional observer " + (event.observer_trigger.selected ? "activated" : "skipped") + ": " + event.observer_trigger.matched.length + " / " + event.observer_trigger.trigger.minimum + " matching subjects. Verified terminal metadata only.", "trace-note"));
      if(event.typed_reply)item.append(element("p",`Correlated response · ${event.typed_reply.status} (reported, not independently verified) · ${event.typed_reply.bytes} bytes · question ${event.typed_reply.request_sha256.slice(0,12)}`,"trace-note"));
      if (event.request_gate) item.append(element("p", "Approved request slot " + (event.request_gate.selected ? "selected" : "declined") + " by " + event.request_gate.source + " / " + event.request_gate.attempt + (event.request_gate.format === "addressed-v2" ? " · addressed message" + (event.request_gate.selected ? ` (${event.request_gate.message_bytes} bytes)` : "") : "") + " · recorded metadata", "trace-note"));
      if (event.quorum_closed) item.append(element("p", "Unstarted optional slot closed by " + event.quorum_closed.reader + " / " + event.quorum_closed.timeout_event, "trace-note"));
      if (event.quorum_withdrawal) {
        const pin = event.quorum_withdrawal;
        item.append(element("p", `Operator withdrew unclaimed slot for ${pin.reader}; threshold unchanged. ${pin.request_gate ? "Selected request correlation " + pin.request_gate.correlation + "; " : ""}verified event ${pin.event}.`, "trace-note"));
      }
      if (event.slot_cancellation) {
        const pin = event.slot_cancellation;
        item.append(element("p", `Optional slot ${pin.attempt}: ${event.kind === "control-accepted" ? "cancellation requested; exit not yet established" : "cancellation settled"}. Reader ${pin.reader}; control ${pin.event}. Threshold unchanged.`, "trace-note"));
      }
      if (event.quorum_timeout) item.append(element("p", "Optional quorum timed out: " + event.quorum_timeout.selected.length + " of " + event.quorum_timeout.minimum + " before " + event.quorum_timeout.deadline.expires_at, "trace-note"));
      if (event.quorum) item.append(element("p", "Optional quorum reached: " + event.quorum.minimum + " · selected " + event.quorum.selected.map(result=>result.job+" / "+result.attempt).join(", ") + " · late results excluded", "trace-note"));
      if (event.fresh_action) item.append(element("p", "Fresh " + event.fresh_action.kind + " · origin " + event.fresh_action.run + " / " + event.fresh_action.job + " · " + event.fresh_action.coverage, "trace-note"));
      if (event.managed_reply) item.append(element("p", "Reviewed managed reply · correlation " + event.managed_reply.correlation + " · " + event.managed_reply.coverage + " · SHA-256 " + event.managed_reply.sha256, "trace-note"));
      if (event.automatic_policy) item.append(element("p", "Automatically admitted under frozen retry rule; no additional permission", "trace-note"));
      if (event.policy_proposal) item.append(element("p", "Approved retry policy proposal " + event.policy_proposal, "trace-note"));
      if (event.guidance_delivery) {
        const guidance = event.guidance_delivery;
        item.append(element("p", `${guidance.resources} shared guidance resources / ${guidance.files} files bound to dispatch as user-turn text. Native activation and model attention unverified.`, "trace-note"));
      }
      if (event.tool_calls?.coverage === "partial") item.append(element("p", "Partial tool observation; other native activity is unknown.", "trace-note"));
      if (event.tool_calls?.calls?.length) {
        const calls = element("ul", null, "trace-calls trace-note");
        calls.append(...event.tool_calls.calls.map(call => toolCall(context, event, call)));
        item.append(calls);
      }
      handoffs(item, event.handoffs);
      if (!event.handoffs?.length) refs(item, event.references);
      row.append(time, item);
      return row;
    }

    function renderOrdering(ordering) {
      const details = $("trace-order");
      const edges = (ordering || []).filter(item => item.requires.length);
      details.hidden = !edges.length;
      const labels = edges.map(edge => seatName(edge.seat) + " · " + edge.job + " waits for " +
        edge.requires.map(item => seatName(item.seat) + " · " + item.job).join(", "));
      details.querySelector("ul").replaceChildren(...labels.map(label => element("li", label)));
    }

    function renderRoutes(routes) {
      const details = $("trace-routes");
      details.hidden = !routes;
      if (!routes) return;
      const list = details.querySelector("ul");
      const description = !routes.items.length ? "No routes recorded in this window." :
        routes.coverage === "partial" ? "Counts cover the local records available at this point." : "";
      details.querySelector("p").textContent = description;
      const descriptions = {dispatch: ["dispatch", "dispatches"], "handoff-item": ["authorized handoff item", "authorized handoff items"],
        "tool-call": ["tool call", "tool calls"]};
      list.replaceChildren(...routes.items.map(route => {
        const label = [party(route.origin), party(route.recipient)].filter(Boolean).join(" → ");
        const note = route.coverage === "partial" ? " · partial coverage" : "";
        const item = element("li");
        item.append(element("strong", label), " · " + number(route.observed) + " " +
          descriptions[route.kind][route.observed === 1 ? 0 : 1] + note);
        return item;
      }));
    }

    async function read(context, mode = "follow") {
      if (context.request) return;
      const request = context.request = new AbortController();
      const page = mode === "page";
      const overviewOnly = mode === "overview";
      const args = {id: context.id, after: overviewOnly ? context.head : context.after, limit: overviewOnly ? 1 : 50};
      const through = page ? context.head : context.through;
      if (through !== undefined) args.through = through;
      const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone;
      if (timezone) args.timezone = timezone;
      args.utc_offset_minutes = -new Date(context.frameAt || Date.now()).getTimezoneOffset();
      const status = $("trace-message");
      const next = $("trace-more");
      const retry = $("trace-retry");
      next.setAttribute("aria-disabled", "true");
      retry.setAttribute("aria-disabled", "true");
      try {
        const data = await api("trace", args, request.signal);
        if (current !== context) return;
        const historical = context.through !== undefined;
        if (!overviewOnly) {
          context.head = data.through;
          context.after = data.next_after ?? data.through;
          context.more = data.next_after != null;
          if (!page) context.capturedAt = data.captured_at;
          const rows = $("trace-events");
          if (data.events.length) rows.prepend(...data.events.map(event => eventRow(context, event)).reverse());
        }
        if (!page) {
          context.overviewAt = data.captured_at;
          renderState(data.summary, context.more && !historical && context.overviewAt);
          renderDay(data.today, historical, args.utc_offset_minutes);
          renderUsage(data.usage, data.observations);
          renderRoutes(data.routes);
          context.coverage = data.summary.coverage;
          if (!context.ready) renderOrdering(data.ordering);
          context.ready = true;
        }
        const caption = $("trace-as-of");
        const pinned = !historical && (context.more || context.capturedAt !== context.overviewAt);
        const count = $("trace-events").childElementCount;
        caption.replaceChildren();
        if (context.capturedAt) {
          const label = historical ? "Replay through " : pinned ? "Timeline snapshot through " : "Captured ";
          caption.append(label, timeAt(context.capturedAt, true), " · ");
        }
        caption.append(count + " recorded events shown");
        if (context.more) caption.append(" · earliest events loaded first");
        else if (!count) caption.append(" · no events in this window");
        const message = context.coverage === "partial" ? "Some activity predates trace capture or has incomplete local records." : "";
        if (status.textContent !== message) status.textContent = message;
        $("trace-content").hidden = false;
        if (!context.more && document.activeElement === next) $("trace-sequence").focus();
        if (document.activeElement === retry) $("trace-title").focus({preventScroll: true});
        next.hidden = !context.more;
        retry.hidden = true;
      } catch (error) {
        if (current !== context) return;
        context.failedMode = mode;
        status.textContent = "Trace could not refresh. " + error.message;
        retry.hidden = false;
      } finally {
        if (current === context) {
          next.removeAttribute("aria-disabled");
          retry.removeAttribute("aria-disabled");
        }
        context.request = undefined;
      }
    }

    function reset() {
      const previous = current;
      current = undefined;
      previous?.request?.abort();
      $("trace-content").hidden = true;
      $("trace-retry").hidden = true;
      $("trace-events").replaceChildren();
      $("trace-order").open = false;
      $("trace-routes").open = false;
      $("trace-message").textContent = "";
    }

    function show(id, through, frameAt) {
      if (current?.id === id && current.through === through) return;
      reset();
      const context = current = {id, through, frameAt, after: 0, receipts: new Map(), awaitingReceipt: new Map()};
      $("trace-message").textContent = "Reading the recorded trace…";
      read(context);
    }

    function refresh() {
      if (current && current.through === undefined) read(current, current.more ? "overview" : "follow");
    }

    $("trace-more").addEventListener("click", () => {
      if (current && $("trace-more").getAttribute("aria-disabled") !== "true") read(current, "page");
    });
    $("trace-retry").addEventListener("click", () => {
      if (current && $("trace-retry").getAttribute("aria-disabled") !== "true") read(current, current.failedMode);
    });
    return {show, reset, refresh};
  }

  return {create};
})();
