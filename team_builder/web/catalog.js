"use strict";

(() => {
  const dialog = $("catalog-dialog"), choice = $("catalog-choice"), instruction = $("tool-instruction");
  const preview = $("tool-propose"), prepare = $("tool-prepare"), approve = $("tool-approve");
  const output = $("catalog-result"), contract = $("catalog-contract");
  let prepared, projectPin, loading = false;

  function reset() {
    prepared = null;
    projectPin = null;
    $("check-register").hidden = true;
    $("check-preview").textContent = "";
    $("check-details").hidden = true;
    $("check-details").open = false;
    $("check-status").textContent = "";
    prepare.hidden = approve.hidden = true;
    output.textContent = "";
  }

  async function perform(action) {
    if (loading) return;
    loading = true;
    const controls = dialog.querySelectorAll("button,select,input,textarea");
    for (const control of controls) control.disabled = true;
    try { await action(); }
    catch (err) {
      reset();
      const problem = $("project-check").open ? $("check-status") : output;
      problem.textContent = err.message;
      problem.scrollIntoView({block:"nearest"});
    }
    finally {
      loading = false;
      for (const control of controls) control.disabled = false;
    }
  }

  async function showContract() {
    contract.textContent = JSON.stringify(await api("tools-show", {ref:choice.value}), null, 2);
  }

  function showCandidate(info) {
    output.textContent = JSON.stringify(info, null, 2);
    output.scrollTop = 0;
    if (info.status === "existing") {
      choice.value = info.tool.ref;
      contract.textContent = JSON.stringify(info.tool, null, 2);
    }
  }

  $("tools").onclick = () => perform(async () => {
    reset();
    catalog.tools = await api("tools-list");
    choice.replaceChildren(...catalog.tools.map(t => new Option(t.ref, t.ref)));
    await showContract();
    dialog.showModal();
  }).then(() => { if (!dialog.open && output.textContent) say(output.textContent); });
  const value = id => $("check-" + id).value.trim();
  function definition() {
    return {ref:value("ref"), description:value("description"), commit:value("commit"), script:value("script"),
      paths:value("paths").split(/\r?\n/).map(line => line.trim()).filter(Boolean),
      limits:{timeout_seconds:Number(value("seconds")), output_bytes:Number(value("output")),
        work_bytes:Number(value("bytes")), work_entries:Number(value("entries"))}};
  }
  $("project-check").oninput = reset;
  $("check-base").onclick = () => perform(async () => {
    reset();
    const base = await api("tools-project-base");
    $("check-commit").value = base.commit;
    $("check-status").textContent = "Selected " + base.runtime + ". Review the script at this commit before registration.";
  });
  $("check-prepare").onclick = () => perform(async () => {
    reset();
    const fields = definition();
    const info = await api("tools-prepare-project", {definition:fields});
    if (JSON.stringify(fields) !== JSON.stringify(definition())) return;
    projectPin = {digest:info.digest, fields};
    const check = info.tool.check;
    $("check-status").textContent = "Ready to register " + info.tool.ref + ". " + check.script.path +
      " will receive " + check.paths.length + (check.paths.length === 1 ? " selected path" : " selected paths") +
      " with a " + check.limits.timeout_seconds + " second limit. No code has run.";
    $("check-details").hidden = false;
    $("check-preview").textContent = JSON.stringify({ref:info.tool.ref, description:info.tool.description,
      permissions:info.tool.permissions, ...info.tool.check, digest:info.digest},null,2);
    $("check-register").hidden = false;
    $("check-register").scrollIntoView({block:"nearest"});
  });
  $("check-register").onclick = () => perform(async () => {
    if (!projectPin || JSON.stringify(projectPin.fields) !== JSON.stringify(definition())) {
      throw Error("The definition changed. Preview the check again.");
    }
    const result = await api("tools-approve", {digest:projectPin.digest});
    reset();
    await refreshCatalog();
    choice.replaceChildren(...catalog.tools.map(t => new Option(t.ref,t.ref)));
    choice.value = result.registered;
    await showContract();
    if (draft) inspect();
    $("check-status").textContent = "Registered " + result.registered + ". Select this version for a combined candidate check in the task editor.";
  });
  $("catalog-close").onclick = () => dialog.close();
  dialog.oncancel = e => { if (loading) e.preventDefault(); };
  choice.onchange = () => perform(async () => { reset(); await showContract(); });
  instruction.oninput = reset;
  $("catalog-test").onclick = () => perform(async () => {
    reset(); output.textContent = JSON.stringify(await api("tools-test", {ref:choice.value}), null, 2);
  });
  preview.onclick = () => perform(async () => {
    reset();
    const info = await api("tools-propose", {instruction:instruction.value});
    showCandidate(info);
    prepare.hidden = info.status !== "candidate";
  });
  prepare.onclick = () => perform(async () => {
    reset();
    const info = await api("tools-prepare", {instruction:instruction.value});
    showCandidate(info);
    if (info.status === "candidate" && info.verification.passed) {
      prepared = info.digest; approve.hidden = false;
    }
  });
  approve.onclick = () => perform(async () => {
    const approved = await api("tools-approve", {digest:prepared});
    reset(); await refreshCatalog();
    choice.replaceChildren(...catalog.tools.map(t => new Option(t.ref, t.ref)));
    choice.value = approved.registered; await showContract();
    if (draft) inspect();
    output.textContent = "Registered " + approved.registered + ". Select it under a seat’s permitted tools.";
  });
})();
