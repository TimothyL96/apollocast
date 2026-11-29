"use strict";

(() => {
  const dialog = $("catalog-dialog"), choice = $("catalog-choice"), instruction = $("tool-instruction");
  const preview = $("tool-propose"), prepare = $("tool-prepare"), approve = $("tool-approve");
  const output = $("catalog-result"), contract = $("catalog-contract");
  let prepared, loading = false;

  function reset() {
    prepared = null;
    prepare.hidden = approve.hidden = true;
    output.textContent = "";
  }

  async function perform(action) {
    if (loading) return;
    loading = true;
    const controls = dialog.querySelectorAll("button,select,input");
    for (const control of controls) control.disabled = true;
    try { await action(); }
    catch (err) { reset(); output.textContent = err.message; }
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
