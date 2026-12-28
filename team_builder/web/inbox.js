"use strict";

// Receipt IDs belong to this tab and conversation. Never automatically replay
// an unconfirmed request after reconnect, owner change or page reload.
const ApolloInbox = (() => {
  const $ = id => document.getElementById("inbox-" + id);
  const panel = document.getElementById("live-inbox"), draft = $("draft"), mode = $("mode");
  const ownerNotice = document.createElement("p"), replyPanel = document.createElement("div");
  ownerNotice.hidden = true;
  panel.before(ownerNotice);
  replyPanel.id = "inbox-reply-editor";
  $("requirements").before(replyPanel);
  const labels = {collect:"Collect",steer:"Steer",queue:"Queue next",withdraw:"Withdraw",promote:"Use now",defer:"Move to queue",edit:"Edit"};
  const modeHelp = {steer:"Steer needs a fresh plan.", queue:"Queue next waits for promotion.", collect:"Collect saves related fragments to the queue."};
  const sessions = new Map();
  let current, history = false, after, version = 0, refreshed = 0;
  const key = () => ApolloProjects.key("send-mode");
  const isStop = item => item.method === "stop";
  const sendHeld = s => s.sendPaused && s.unsent.some(item => !isStop(item));
  const retryStop = button("Check Stop again", () => transmit(current,true));
  const retrySend = button("Retry in order", () => transmit(current,false));
  const retryPreview = line("");
  const recover = button("Return first to draft", recoverDraft);
  retrySend.id = "inbox-retry-send";
  recover.id = "inbox-recover";
  $("retry").append(retryStop,retrySend,retryPreview,recover);
  function note(text) { $("receipt").textContent = text; }
  function store(session) {
    try {
      sessionStorage.setItem(session.key, JSON.stringify({draft:session.draft, unsent:session.unsent, reply:session.reply}));
      return true;
    } catch { return false; }
  }
  function open(owner) {
    const id = ApolloProjects.key("inbox:" + owner.id + ":" + owner.conversation);
    if (sessions.has(id)) return sessions.get(id);
    let saved;
    try { saved = JSON.parse(sessionStorage.getItem(id)); } catch {}
    const unsent = Array.isArray(saved?.unsent) ? saved.unsent : [];
    const session = {id:owner.id,conversation:owner.conversation,key:id,draft:saved?.draft || "",
      unsent,reply:saved?.reply || null,online:false,sending:false,stopping:false,
      sendPaused:unsent.some(item => !isStop(item))};
    sessions.set(id,session);
    return session;
  }
  async function request(session, method, fields) {
    const result = await ApolloProjects.request("tasks-" + method,{...fields,id:session.id},
      {signal:AbortSignal.timeout(12000),background:method === "inbox" || method === "context" && fields.scope === "auto"});
    if (!result.ok) throw Object.assign(Error(result.data.error || "The local inbox is unavailable."), {status:result.status});
    return result.data;
  }
  function button(label, fn) {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = label;
    button.onclick = fn;
    return button;
  }
  function recoverDraft() {
    const s = current;
    if (!s || s.sending || draft.value) return;
    const first = s.unsent.findIndex(item => !isStop(item));
    if (first === -1 || !confirm("Check delivery history first. Returning an unconfirmed request to the draft can lead to a second message.")) return;
    const [item] = s.unsent.splice(first,1);
    draft.value = s.draft = item.fields.text;
    note(store(s) ? "Message returned to the draft." : "Draft is held in this tab until reload.");
    controls();
    draft.focus();
  }
  function controls() {
    const s = current;
    if (!s) return;
    scopedMemory.draftChanged();
    $("send").textContent = labels[mode.value];
    $("collect-help").hidden = mode.value !== "collect";
    $("finish").hidden = !s.burst;
    $("other").textContent = labels[mode.value === "steer" ? "queue" : "steer"];
    $("stop").disabled = !s.online || s.stopping || s.stopped;
    const hold = !s.online ? "Offline. Reconnect to send your draft." :
      sendHeld(s) ? "Check delivery history and resolve earlier sends before sending this draft." :
      s.unsent.length >= 64 ? "64 sends await confirmation. Check delivery history before retrying." :
      new TextEncoder().encode(draft.value).length > 8192 ? "Shorten this draft to 8,192 UTF-8 bytes to send it." :
      draft.value && !draft.value.trim() ? "Type a message before sending." : "";
    if ($("boundary").textContent !== hold) $("boundary").textContent = hold;
    $("send").disabled = $("other").disabled = Boolean(hold) || !draft.value;
    $("send").title = $("other").title = hold || (draft.value ? "" : "Enter a follow-up first.");
    $("stop").title = !s.online ? "Reconnect to stop the task." : s.stopping ? "Waiting for confirmation." :
      s.stopped ? "Stop already requested." : "Stop dispatching new work.";
    $("view").textContent = history ? "Waiting messages" : "Delivery history";
    $("hint").textContent = modeHelp[mode.value] + " Sent actions may finish after Stop.";
    $("groups").inert = $("messages").inert = $("memory").inert = $("work").inert = !s.online;
    retryStop.hidden = s.stopping || !s.unsent.some(isStop);
    retryStop.disabled = !s.online;
    const pending = s.unsent.filter(item => !isStop(item)), first = pending[0];
    retrySend.hidden = retryPreview.hidden = recover.hidden = s.sending || !first;
    retrySend.disabled = !s.online;
    retrySend.textContent = "Retry in order (" + pending.length + ")";
    retryPreview.textContent = first ? "Waiting for confirmation · " + labels[first.fields.mode] + " · " + first.fields.text : "";
    recover.disabled = Boolean(draft.value);
  }
  function pauseSends(s) {
    s.sendPaused = true;
    clearTimeout(s.burst?.timer);
    s.burst = null;
  }
  window.addEventListener("pagehide", () => { if (current) pauseSends(current); });
  window.addEventListener("pageshow", event => { if (event.persisted) controls(); });
  function seal(s) {
    if (!s?.burst) return;
    clearTimeout(s.burst.timer);
    s.burst = null;
    if (s === current) { controls(); refresh(); }
  }
  function collect(s, fields) {
    const now = performance.now(), bytes = new TextEncoder().encode(fields.text).length;
    if (!s.burst || now >= s.burst.due || s.burst.bytes + bytes > 24576) {
      seal(s);
      s.burst = {id:"web-" + crypto.randomUUID(), first:now, count:0, bytes:0};
    }
    const burst = s.burst;
    fields.collect = burst.id;
    burst.count++;
    burst.bytes += bytes;
    clearTimeout(burst.timer);
    burst.due = Math.min(burst.first + 1000,now + 250);
    if (burst.count >= 16 || burst.bytes >= 24576) seal(s);
    else burst.timer = setTimeout(() => { if (s.burst === burst) seal(s); },burst.due-now);
  }
  $("finish").onclick = () => seal(current);
  function submit(kind) {
    const s = current, stop = kind === "stop";
    if (!s?.online || (stop ? s.stopping || s.stopped : !draft.value.trim())) return;
    if (stop && s.unsent.some(isStop)) return transmit(s,true);
    if (!stop && sendHeld(s)) return;
    if (!stop && (new TextEncoder().encode(draft.value).length > 8192 || s.unsent.length >= 64)) {
      note("Draft retained. Shorten to 8192 UTF-8 bytes or resolve earlier sends.");
      return;
    }
    const fields = {conversation:s.conversation,client_request:"web-" + crypto.randomUUID()};
    if (!stop) {
      fields.mode = kind === "collect" ? "queue" : kind;
      fields.text = draft.value;
      if (kind === "collect") collect(s,fields);
      draft.value = s.draft = "";
    }
    if (kind !== "collect") seal(s);
    s.unsent.push({method:stop ? "stop" : "send",fields});
    const persisted = store(s);
    note(persisted ? "Waiting for confirmation…" : "Waiting for confirmation. Keep this tab open.");
    transmit(s,stop);
    controls();
  }
  async function transmit(s,stop) {
    const flag = stop ? "stopping" : "sending";
    if (!s?.online || s !== current || s[flag]) return;
    s[flag] = true;
    if (!stop) s.sendPaused = false;
    controls();
    try {
      while (s.online && s === current && (stop || !s.sendPaused)) {
        const item = s.unsent.find(entry => isStop(entry) === stop);
        if (!item) break;
        const receipt = await request(s,item.method,item.fields);
        if (receipt.client_request !== item.fields.client_request || receipt.conversation !== s.conversation ||
            receipt.task !== s.id) throw Error("No matching receipt.");
        s.unsent.splice(s.unsent.indexOf(item),1);
        store(s);
        if (stop) s.stopped = true;
        if (s === current) note(stop ? "Stop saved. Wait for active actions to settle." :
          "Saved locally · " + labels[receipt.mode] + " · message " + receipt.sequence +
          (receipt.mode === "steer" ? ". Review a fresh plan before continuing." : ". Current plan unchanged."));
      }
    } catch (error) {
      if (!stop) pauseSends(s);
      if (s === current) note("Waiting for confirmation. " + error.message);
    } finally {
      s[flag] = false;
      if (s === current) {
        controls();
        refresh();
        if ($("work").open) requirements(false);
      }
    }
  }
  function message(s,item,queue,revision) {
    const li = document.createElement("li"), body = document.createElement("p"), tag = document.createElement("strong");
    const earlier = item.delivery === "included" && item.delivery_scope === "historical";
    const status = {included:"Included",waiting:"Saved locally",withdrawn:"Withdrawn",resolved:"Resolved",
      claimed:earlier ? "Included in an earlier input" : "Waiting for confirmation"}[item.state] || item.state;
    tag.textContent = labels[item.mode] + " · " + status;
    body.textContent = item.text;
    li.append(tag,body);
    async function update(method,fields) {
      if (s !== current || !s.online) return;
      li.inert = true;
      try {
        await request(s,method,fields);
        if (s === current) { note("Change saved."); refresh(); }
      } catch (error) { if (s === current) note(error.message); }
      finally { li.inert = false; }
    }
    for (const action of item.actions) {
      li.append(button(labels[action], () => {
        const fields = {message:item.id,version:item.version,action};
        if (action === "edit") {
          const edit = document.createElement("textarea");
          edit.value = item.text;
          edit.setAttribute("aria-label","Edit waiting message");
          const save = button("Save edit",() => update("inbox-edit",{...fields,text:edit.value}));
          const cancel = button("Cancel",() => { edit.remove(); save.remove(); cancel.remove(); });
          if (li.querySelector("textarea")) return;
          li.append(edit,save,cancel);
          edit.focus();
          return;
        }
        if (["defer","promote"].includes(action)) fields.queue_revision = revision;
        if (action === "withdraw" && !confirm("Withdraw this message from all affected tasks?")) return;
        update("inbox-edit",fields);
      }));
    }
    const index = queue.indexOf(item.id);
    for (const step of [-1,1]) {
      if (history || index === -1 || !queue[index + step]) continue;
      li.append(button(step < 0 ? "Move up" : "Move down",() => {
        const messages = [...queue];
        messages.splice(index + step,0,...messages.splice(index,1));
        update("inbox-reorder",{messages,queue_revision:revision});
      }));
    }
    return li;
  }
  async function refresh(more = false, automatic = false) {
    const s = current;
    if (!s || !panel.open || !s.online) return;
    const list = $("messages"), groups = $("groups");
    const reviewing = () => history || groups.querySelector("details[open]") || groups.contains(document.activeElement) ||
      list.querySelector("textarea") || list.contains(document.activeElement);
    if (automatic && reviewing()) return;
    refreshed = Date.now();
    const ticket = ++version;
    try {
      const page = await request(s,"inbox",{after:more ? after : 0, waiting:!history});
      if (ticket !== version || s !== current || !panel.open || !s.online || page.conversation !== s.conversation) return;
      if (automatic && reviewing()) return;
      if (!more) list.replaceChildren();
      groups.replaceChildren();
      for (const proposal of page.groups || []) {
        if (s.burst && proposal.members.some(member => page.messages.some(m =>
            m.id === member.message && m.collect === s.burst.id))) continue;
        const group = document.createElement("details"), label = document.createElement("summary");
        label.textContent = "Review " + proposal.members.length + " related follow-ups · " +
          [...new Set(proposal.reasons)].join(", ");
        group.append(label);
        for (const member of proposal.members) {
          const item = page.messages.find(m => m.id === member.message);
          group.append(line(item.text));
        }
        if (proposal.review_change) {
          group.append(line("These instructions may conflict. Edit or withdraw the earlier request, or handle each separately."));
          groups.append(group);
          continue;
        }
        group.append(line("Move all shown messages to Steer for this owner. A new plan is required."),
          button("Use together",async () => {
            if (s !== current || !s.online) return;
            try {
              await request(s,"use-together",{approval:proposal.approval});
              if (s === current) { note("Moved to Steer. Review the revised plan."); refresh(); }
            } catch (error) { if (s === current) note(error.message); }
          }));
        groups.append(group);
      }
      const queue = page.messages.filter(m => m.mode === "queue").map(m => m.id);
      for (const item of page.messages) list.append(message(s,item,queue,page.queue_revision));
      $("state").textContent = history ? "Saved messages in arrival order" :
        (page.messages.length ? page.messages.length + " waiting" : "No messages waiting");
      const incoming = !history && page.messages.length;
      $("waiting-count").textContent = incoming ? " · " + incoming + " waiting" : "";
      after = page.next_after;
      $("more").hidden = after == null;
    } catch (error) { if (ticket === version) $("state").textContent = error.message; }
  }
  function render(run, online, verdict, review) {
    const task = run?.task, owner = task?.current;
    const transferred = owner && task.active_run === run.id && task.state !== "retired" &&
      task.approval.conversation !== owner.conversation;
    const next = owner && task.active_run === run.id && task.state !== "retired" && !transferred ? open(owner) : null;
    ownerNotice.hidden = !transferred;
    ownerNotice.textContent = transferred ? "Pending input stays with this task. Preview and approve a plan for the current owner to reopen its Office inbox." : "";
    const switched = current !== next;
    if (switched) {
      version++;
      if (current) { current.online = false; pauseSends(current); }
      current = next;
      panel.open = Boolean(next);
      $("history").open = history = false;
      $("messages").replaceChildren();
      $("groups").replaceChildren();
      resetMemory();
      $("state").textContent = "";
      $("waiting-count").textContent = "";
      $("more").hidden = true;
      draft.value = next?.draft || "";
      note(next?.unsent.length ? "Some sends need confirmation. Check history before retrying." : "");
      mode.value = "steer";
      try { const saved = localStorage.getItem(key()); if (["collect","queue"].includes(saved)) mode.value = saved; } catch {}
    }
    panel.hidden = !current;
    if (!current) {
      scopedMemory.sync(null);
      return;
    }
    current.review = review;
    current.run = run.id;
    current.approved = verdict?.verdict === "approved" && !run.superseded_by;
    if (current.online && !online) pauseSends(current);
    current.online = online;
    scopedMemory.sync(current);
    current.stopped = task.state === "stopped";
    current.replyAllowed = task.state === "active" && !run.task_blocker?.startsWith("The task owner is ");
    if (switched) renderReply(current);
    replyPanel.inert = !current.replyAllowed || !online;
    const recipient = review.recipient || "task owner";
    $("heading").textContent = "Message " + recipient;
    draft.setAttribute("aria-label", "Message to " + recipient);
    controls();
    if (Date.now() - refreshed > 4000) refresh(false,true);
  }
  let editNote, memoryVersion = 0, selection, checkpoint, nextNotes, revision, nextRequests;
  function line(text) {
    const p = document.createElement("p");
    p.textContent = text;
    return p;
  }
  const scopedMemory = (() => {
    const field = name => $("scoped-" + name);
    const details = field("memory"), editor = field("editor"), scope = field("scope");
    const folder = field("folder"), text = field("text"), list = field("list"), status = field("status");
    const scopeNames = {session:"This chat", project:"This project", folder:"Folder", general:"All projects"};
    let session, editing, revision, after, command, available = false, reading = false, writing = false, sequence = 0;
    const scopeName = item => item.scope === "folder" ? "Folder · " + item.folder : scopeNames[item.scope];
    const live = () => Boolean(session?.online && panel.open);
    function rememberText() {
      const match = draft.value.trim().match(/^remember(?:\s+(?:that|this(?=\s*[:—-])))?\b(?:\s*[:—-]\s*|\s+)([\s\S]+)$/i);
      const body = match?.[1].trim();
      if (!body || /^(?:that|this)$/i.test(body) || body.length > 4000 ||
          /(?:;|\n|[.!?]\s+|\b(?:and|then|also)\s+)\s*(?:please\s+)?(?:add|change|edit|fix|run|update|remove|create|check|answer|explain|tell)\b/i.test(body)) return null;
      return body;
    }
    function updateRemember() {
      const body = rememberText();
      $("remember").hidden = !body;
      const unavailable = !live() || !revision || reading || writing;
      $("remember-save").disabled = $("remember-scope").disabled = unavailable;
      $("remember-state").textContent = !unavailable ? "" : reading ? "Checking memory…" :
        writing ? "Saving memory…" : !live() ? "Reconnect to save memory." : "Open Memory to refresh.";
    }
    function updateEditor() {
      field("folder-field").hidden = scope.value !== "folder";
      field("general").hidden = scope.value !== "general";
      scope.disabled = folder.disabled = Boolean(editing);
      field("draft").hidden = Boolean(editing || text.value.trim() || !draft.value.trim());
      const reason = !live() ? "Reconnect to save memory." : reading ? "Checking memory…" :
        !revision ? "Refresh memory first." : writing ? "Saving memory…" : !text.value.trim() ?
        "Enter a memory first." : scope.value === "folder" && !folder.value.trim() ? "Enter a project folder." : "";
      field("save").disabled = Boolean(reason);
      field("save").title = reason;
      updateRemember();
    }
    function resetEditor() {
      editor.open = false;
      editing = null;
      command = null;
      scope.value = "session";
      folder.value = text.value = "";
      field("edit-heading").textContent = "Add memory";
      updateEditor();
    }
    function memoryRow(item) {
      const detail = document.createElement("details"), heading = document.createElement("summary");
      const title = item.body.trim().split(/\r?\n/)[0];
      heading.textContent = scopeName(item) + " · " + title.slice(0,65) + (title.length > 65 ? "…" : "");
      const actions = document.createElement("div");
      actions.className = "task-row";
      const edit = button("Edit", () => {
        if (writing) return;
        if (editor.open && text.value.trim() && editing?.id !== item.id) {
          status.textContent = "Finish or cancel the current memory draft.";
          text.focus();
          return;
        }
        editing = item;
        command = null;
        scope.value = item.scope;
        folder.value = item.folder || "";
        text.value = item.body;
        status.textContent = "";
        field("edit-heading").textContent = "Edit memory";
        editor.open = true;
        updateEditor();
        text.focus();
      });
      const forget = button("Forget", () => {
        const confirm = button("Confirm forget", () => write(item, true));
        actions.replaceChildren(line("Forget this memory and its previous versions?"), confirm,
          button("Cancel", () => { actions.replaceChildren(edit,forget); forget.focus(); }));
        confirm.focus();
      });
      actions.append(edit, forget);
      detail.append(heading, line(item.body), actions);
      return detail;
    }
    async function load(more = false, announceFailure = true) {
      if (!live() || reading || writing) return;
      const s = session, ticket = ++sequence;
      reading = true;
      updateEditor();
      try {
        const page = await request(s,"context",{scope:"auto", after:more ? after : 0, limit:12, query:""});
        if (ticket !== sequence || session !== s) return;
        if (page.task !== s.id || page.owner?.conversation !== s.conversation)
          throw Error("This chat changed. Refresh the run to see its memory.");
        revision = page.revision;
        if (!more) list.replaceChildren();
        for (const item of page.notes) list.append(memoryRow(item));
        if (!page.total) list.replaceChildren(line("No memory available for this chat."));
        field("summary").textContent = page.total ? "Memory · " + page.total : "Memory";
        field("plan").hidden = !page.total;
        if (field("plan").hidden) delete field("plan").dataset.task;
        else field("plan").dataset.task = s.id;
        after = page.next_after;
        field("more").hidden = after == null;
        return true;
      } catch (error) {
        if (ticket !== sequence || session !== s) return;
        revision = null;
        list.replaceChildren();
        field("more").hidden = true;
        field("plan").hidden = true;
        field("summary").textContent = "Memory unavailable";
        if (details.open && announceFailure) status.textContent = error.message;
        return false;
      } finally {
        if (ticket === sequence) {
          reading = false;
          updateEditor();
        }
      }
    }
    async function write(item, forget = false, inline = null) {
      if (!live() || reading || writing || !revision) return;
      const s = session, chosen = inline ? "session" : item?.scope || scope.value;
      const submitted = inline ? draft.value : !item && command;
      const fields = {scope:chosen, revision};
      if (chosen === "folder") fields.folder = item?.folder || folder.value.trim();
      if (item) Object.assign(fields,{note:item.id,version:item.version});
      if (forget) fields.forget = true;
      else fields.text = inline || text.value;
      status.textContent = "";
      writing = details.inert = true;
      updateEditor();
      let receipt = "";
      try {
        const result = await request(s,"note",fields);
        if (s !== session) return;
        if (!result.id || result.scope !== chosen || !Number.isInteger(result.version) ||
            item && (result.id !== item.id || result.version < item.version ||
              result.version === item.version && result.changed !== false)) {
          throw Error("Memory change could not be confirmed. Refresh memory before trying again.");
        }
        const state = result.changed === false ? "Memory already saved" : forget ? "Memory forgotten" : "Memory updated";
        receipt = state + " · " + scopeName(result);
        // Clear only the exact memory command the user submitted. New typing and ordinary drafts survive.
        if (submitted && draft.value === submitted && rememberText() === fields.text && result.body === fields.text) {
          draft.value = s.draft = "";
          store(s);
          controls();
        }
        if (!inline) resetEditor();
      } catch (error) {
        if (s === session) {
          status.textContent = error.status ? error.message + " Refresh memory to try again." :
            "Memory change could not be confirmed. Refresh memory before trying again.";
          revision = null;
          updateEditor();
        }
      } finally {
        if (s === session) {
          writing = false;
          details.inert = !live();
        }
      }
      if (!receipt) return;
      if (!s.unsent.length && !s.reply?.pending) note("");
      status.textContent = receipt;
      (inline ? draft : field("summary")).focus();
      const fresh = await load(false, false);
      if (fresh === false && s === session && status.textContent === receipt) {
        status.textContent = receipt + " · List unavailable";
      }
    }
    details.ontoggle = () => { if (details.open && live() && !revision) load(); };
    field("refresh").onclick = () => { status.textContent = ""; load(); };
    field("more").onclick = () => load(true);
    field("save").onclick = () => write(editing);
    field("cancel").onclick = () => { status.textContent = ""; resetEditor(); field("summary").focus(); };
    field("draft").onclick = () => {
      if (editing || text.value.trim() || !draft.value.trim()) return;
      scope.value = "session";
      text.value = draft.value;
      status.textContent = "";
      updateEditor();
      text.focus();
    };
    $("remember-save").onclick = () => {
      const body = rememberText();
      if (body) write(null, false, body);
    };
    $("remember-scope").onclick = () => {
      const body = rememberText();
      if (!body || !live() || writing) return;
      details.open = editor.open = true;
      if (text.value.trim()) {
        status.textContent = "Finish or cancel the current memory draft.";
        text.focus();
        return;
      }
      editing = null;
      command = draft.value;
      scope.value = "session";
      text.value = body;
      status.textContent = "";
      updateEditor();
      scope.focus();
    };
    for (const input of [scope,folder,text]) input.oninput = () => {
      status.textContent = "";
      updateEditor();
    };
    return {
      sync(s) {
        if (s !== session) {
          sequence++;
          session = s;
          available = reading = writing = false;
          revision = after = null;
          details.open = false;
          field("plan").hidden = true;
          field("summary").textContent = "Memory";
          status.textContent = "";
          list.replaceChildren();
          field("more").hidden = true;
          resetEditor();
        }
        const ready = live();
        details.inert = !ready || writing;
        if (ready && !available) load();
        available = ready;
        updateEditor();
      },
      draftChanged: updateEditor,
      draftInput() { status.textContent = ""; updateEditor(); },
    };
  })();
  function clearPreview() {
    checkpoint = null;
    $("preview-text").replaceChildren();
    $("compact").hidden = true;
  }
  function clearEdit() {
    editNote = null;
    $("note").value = "";
    $("save").textContent = "Save note";
    $("cancel-note").hidden = true;
  }
  function resetMemory() {
    memoryVersion++;
    revision = null;
    $("memory").open = $("work").open = false;
    $("notes").replaceChildren();
    $("requirements").replaceChildren();
    replyPanel.replaceChildren();
    $("next-notes").hidden = $("next").hidden = true;
    $("memory-status").textContent = $("query").value = "";
    selection = new Set();
    clearEdit();
    clearPreview();
  }
  function renderReply(s) {
    replyPanel.replaceChildren();
    const reply = s.reply;
    if (!reply) return;
    const field = document.createElement("label"), input = document.createElement("textarea");
    field.className = "field";
    field.append("Operator reply",input);
    input.value = reply.text;
    input.rows = 3;
    input.readOnly = Boolean(s.replyBusy || reply.pending);
    input.setAttribute("maxlength","8192");
    input.oninput = () => { reply.text = input.value; store(s); };
    const publish = button(reply.pending ? "Check reply again" : "Publish operator reply",async () => {
      if (s !== current || !s.online || !s.replyAllowed || s.replyBusy) return;
      const text = reply.text;
      if (!text.trim() || new TextEncoder().encode(text).length > 8192) {
        note("Reply draft retained. Enter up to 8192 UTF-8 bytes.");
        return;
      }
      s.replyBusy = publish.disabled = input.readOnly = true;
      try {
        if (!reply.pending) {
          const page = await request(s,"requirements",{after:reply.cursor-1,limit:1});
          if (s !== current || !s.online || !s.replyAllowed || s.reply !== reply) return;
          const part = page.requirements[0];
          if (page.task !== s.id || part?.id !== reply.id || part.version !== reply.version ||
              part.state !== "open" || part.kind !== "answer" || part.timing !== "steer") {
            throw Error("This request changed. Review it again; your reply draft is retained.");
          }
          reply.pending = {revision:page.revision,steering_revision:page.steering_revision,partial:true,
            client_request:"web-" + crypto.randomUUID(),text,
            parts:[{id:reply.id,version:reply.version,start:0,end:Array.from(text).length}]};
          if (!store(s)) note("Waiting for confirmation. Keep this tab open.");
        }
        const receipt = await request(s,"answer",reply.pending);
        if (receipt.task !== s.id || receipt.client_request !== reply.pending.client_request ||
            receipt.text !== reply.pending.text || receipt.state !== "published-locally") throw Error("No matching reply receipt.");
        s.reply = null;
        store(s);
        if (s === current) {
          renderReply(s);
          note("Operator reply published locally.");
          await requirements(false);
          refresh();
        }
      } catch (error) {
        if (error.status === 409 && (error.message.startsWith("The task or its current inputs changed") ||
            error.message.startsWith("A partial reply must reference"))) {
          delete reply.pending;
          store(s);
        }
        if (s === current) {
          renderReply(s);
          note(reply.pending ? "Waiting for reply confirmation. Check the same reply again. " + error.message : error.message);
        }
      } finally {
        s.replyBusy = false;
        if (s === current && s.reply === reply) {
          replyPanel.querySelector("button").disabled = false;
          replyPanel.querySelector("textarea").readOnly = Boolean(reply.pending);
        }
      }
    });
    publish.disabled = Boolean(s.replyBusy);
    replyPanel.append(line("Reply to: " + reply.question),
      line("For the owner or an operator recording the owner's actual reply. Apollo publishes the reply locally."),
      field,publish);
    if (!reply.pending) replyPanel.append(button("Discard reply draft",() => {
      if (s.replyBusy || s.reply !== reply || (reply.text.trim() && !confirm("Discard this reply draft?"))) return;
      s.reply = null;
      store(s);
      renderReply(s);
    }));
  }
  async function memoryCall(method, fields, done) {
    const s = current;
    if (!s?.online) return;
    const ticket = ++memoryVersion;
    $("memory-status").textContent = "Loading…";
    try {
      const page = await request(s,method,fields);
      if (s !== current || ticket !== memoryVersion) return;
      $("memory-status").textContent = "";
      done(page);
    } catch (error) {
      if (ticket === memoryVersion) $("memory-status").textContent = error.message;
    }
  }
  function listNotes(more,initial) {
    clearPreview();
    memoryCall("context",{after:more ? nextNotes : 0,query:$("query").value},page => {
      revision = page.revision;
      if (initial) selection = new Set((page.checkpoint?.notes || []).map(n => n.id));
      if (!more) $("notes").replaceChildren();
      for (const entry of page.notes) {
        const label = document.createElement("label"), box = document.createElement("input");
        box.type = "checkbox";
        box.checked = selection.has(entry.id);
        box.onchange = () => {
          if (box.checked) selection.add(entry.id);
          else selection.delete(entry.id);
          clearPreview();
        };
        label.append(box," " + entry.body + " · v" + entry.version);
        const row = document.createElement("div");
        row.append(label,button("Edit",() => {
          editNote = {note:entry.id,version:entry.version};
          $("save").textContent = "Save correction";
          $("cancel-note").hidden = false;
          $("note").value = entry.body;
          $("note").focus();
        }),button("Forget",() => {
          if (!confirm("Remove this note and all earlier versions from local project memory?")) return;
          memoryCall("note",{revision,note:entry.id,version:entry.version,forget:true},() => {
            selection.delete(entry.id);
            if (editNote?.note === entry.id) clearEdit();
            listNotes(false,false);
          });
        }));
        $("notes").append(row);
      }
      nextNotes = page.next_after;
      $("next-notes").hidden = nextNotes == null;
      $("memory-status").textContent = selection.size + " selected for preview · " + page.method;
    });
  }
  $("memory").ontoggle = () => { if ($("memory").open) listNotes(false,!revision); };
  $("search").onclick = () => listNotes(false,false);
  $("next-notes").onclick = () => listNotes(true,false);
  $("cancel-note").onclick = clearEdit;
  $("save").onclick = () => {
    const text = $("note").value;
    if (!text.trim()) return;
    memoryCall("note",{revision,text,...editNote},() => {
      if (text === $("note").value) clearEdit();
      listNotes(false,false);
    });
  };
  $("preview").onclick = () => memoryCall("context",{selected:[...selection]},page => {
    checkpoint = page;
    $("preview-text").replaceChildren(line("Recipient " + page.checkpoint.owner.agent + " · " +
      page.bytes + " bytes · " + page.checkpoint.covered.length + " message references. Current instructions remain separate."),
      ...page.content.notes.map(note => line(note.body)));
    if (page.content.prior) $("preview-text").append(line("Previous run · " + page.content.prior.state +
      " · " + page.content.prior.attempts.length + " recent attempt references"));
    $("compact").hidden = false;
  });
  $("compact").onclick = () => {
    if (!checkpoint) return;
    memoryCall("context",{selected:[...selection],approval:checkpoint.id},() => {
      clearPreview();
      $("memory-status").textContent = "Context saved locally. Preview a new plan to use it.";
    });
  };
  let requestEpoch = 0;
  function requirement(s, part, page) {
    const entry = document.createElement("article");
    entry.append(line([part.kind, part.state, part.timing, part.text].join(" · ")));
    if (part.before_work && part.state === "open") {
      entry.append(line(part.timing === "steer" ? "An answer is due before this task can make changes." :
        "Answer before making changes when this request is promoted."));
    }
    if (part.kind === "answer" && part.state === "open" && part.timing === "steer") {
      entry.append(button("Record an operator reply",() => {
        if (s.replyBusy) return;
        if (!s.replyAllowed) {
          note("Resume the task with its active owner to publish a reply.");
          return;
        }
        if (s.reply && (s.reply.id !== part.id || s.reply.version !== part.version)) {
          note("Finish or discard the current reply draft first.");
          replyPanel.querySelector("textarea")?.focus();
          return;
        }
        s.reply ??= {id:part.id,version:part.version,cursor:part.cursor,question:part.text,text:""};
        store(s);
        renderReply(s);
        replyPanel.querySelector("textarea")?.focus();
      }));
    }
    const proof = part.outcome;
    if (proof?.answer) entry.append(line("Answer · " + proof.text));
    if (proof?.run) {
      entry.append(line("Verified at review · " + proof.criterion + " · " + proof.checks.join(", ")),
        button("Reopen checks and patch",event => s.review.openReview(proof.run,event.currentTarget,true)));
    }
    if (s.approved && part.state === "open" && part.timing === "steer" && ["work","followup"].includes(part.kind)) {
      const run = s.run, detail = document.createElement("div");
      const live = () => s === current && s.online && s.run === run && s.approved && entry.isConnected;
      entry.append(button("Link a reviewed check",async () => {
        try {
          const result = await s.review.api("review",{id:run});
          if (!live()) return;
          if (result.verdict?.verdict !== "approved" || result.handoff.issues.length) throw Error("Review this handoff again.");
          detail.replaceChildren(line("Choose the passed criterion covering this request. The link records your judgment."));
          for (const criterion of result.handoff.criteria.filter(c => c.state === "passed")) {
            const caption = criterion.requested + " · " + criterion.evidence.join(", ");
            detail.append(button(caption,async () => {
              if (!live() || !confirm("Mark this request verified by " + caption + "?")) return;
              try {
                await request(s,"verify-work",{requirement:part.id,version:part.version,run,
                  handoff:result.handoff_id,criterion:criterion.id,revision:page.revision,
                  steering_revision:page.steering_revision});
                if (live()) { requirements(false); refresh(); }
              } catch (error) { if (live()) note(error.message); }
            }));
          }
        } catch (error) { if (live()) note(error.message); }
      }), detail);
    }
    return entry;
  }
  async function requirements(more) {
    const s = current;
    if (!s?.online) return;
    try {
      const ticket = ++requestEpoch, run = s.run;
      const page = await request(s,"requirements",{after:more ? nextRequests : 0});
      if (s !== current || s.run !== run || ticket !== requestEpoch) return;
      const body = $("requirements");
      if (!more) body.replaceChildren();
      for (const part of page.requirements) {
        body.append(requirement(s, part, page));
      }
      if (!body.children.length) body.append(line("No requests recorded."));
      nextRequests = page.next_after;
      $("next").hidden = nextRequests == null;
    } catch (error) { if (current === s) note(error.message); }
  }
  $("work").ontoggle = () => { if ($("work").open) requirements(false); };
  $("next").onclick = () => requirements(true);
  draft.oninput = () => {
    if (!current) return;
    current.draft = draft.value;
    if (!store(current)) note("Draft is held in this tab until reload.");
    controls();
    scopedMemory.draftInput();
  };
  draft.onkeydown = event => {
    if ((event.metaKey || event.ctrlKey) && event.key === "Enter" && !event.isComposing && !event.repeat) {
      event.preventDefault();
      submit(mode.value);
    }
  };
  mode.onchange = () => {
    seal(current);
    try { localStorage.setItem(key(),mode.value); } catch { note("Send default applies to this tab only."); }
    controls();
  };
  $("send").onclick = () => submit(mode.value);
  $("other").onclick = () => submit(mode.value === "steer" ? "queue" : "steer");
  $("stop").onclick = () => submit("stop");
  $("view").onclick = () => { history = !history; controls(); refresh(); };
  $("refresh").onclick = () => refresh();
  $("more").onclick = () => refresh(true);
  panel.ontoggle = () => {
    scopedMemory.sync(current);
    if (panel.open) refresh();
  };
  return {render};
})();
