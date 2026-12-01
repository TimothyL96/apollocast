"use strict";

const ApolloProjects = (() => {
  const search = new URLSearchParams(location.search);
  const requested = search.get("project");
  const token = location.hash.slice(1) || sessionStorage.getItem("builder-token") || "";
  if (location.hash) {
    sessionStorage.setItem("builder-token", token);
    history.replaceState(null, "", location.pathname + location.search);
  }
  let opening, projectId, pending = 0;
  const page = location.pathname;
  const url = (path, id) => path + "?project=" + encodeURIComponent(id);

  function scopePageLinks(id) {
    for (const link of document.querySelectorAll('a[href="/"], a[href="/office"], a[href="/research"]')) {
      link.href = url(link.getAttribute("href"), id);
    }
  }
  if (requested !== null) scopePageLinks(requested);

  async function send(action, body, id, signal) {
    const headers = {"Content-Type": "application/json", "X-Builder-Token": token};
    if (id !== null) headers["X-Builder-Project"] = id;
    const response = await fetch("/api/" + action, {
      method: "POST", headers, body: JSON.stringify(body), signal,
    });
    return {ok: response.ok, status: response.status, data: await response.json()};
  }

  async function open(switchBlock) {
    const {ok, data} = await send("projects", {}, requested, AbortSignal.timeout(12000));
    if (!ok) throw Error(data.error || "Could not open this project.");
    const {current, projects} = data;
    projectId = current;
    if (requested === null) {
      history.replaceState(null, "", url(page, current));
      scopePageLinks(current);
    }

    const control = document.getElementById("project-picker");
    const name = document.getElementById("project-name");
    const dialog = document.getElementById("project-dialog");
    const choices = document.getElementById("project-choices");
    const message = document.getElementById("project-message");
    name.textContent = projects.find(project => project.id === current).name;
    name.title = name.textContent;
    if (projects.length > 1) {
      control.setAttribute("aria-label", "Switch project. Current project: " + name.textContent);
      control.hidden = false;
      for (const project of projects) {
        const row = document.createElement("li");
        if (project.id === current) {
          row.setAttribute("aria-current", "true");
          const label = document.createElement("span");
          const state = document.createElement("small");
          label.textContent = project.name;
          state.textContent = "Current project";
          row.append(label, state);
        } else {
          const select = document.createElement("button");
          select.type = "button";
          select.dataset.project = project.id;
          select.textContent = project.name;
          select.onclick = () => {
            const blocked = switchBlock?.() || (pending && "Wait for the current request before switching projects.");
            if (blocked) message.textContent = blocked;
            else location.assign(url(page, project.id));
          };
          row.append(select);
        }
        choices.append(row);
      }
      control.onclick = () => {
        message.textContent = "";
        dialog.showModal();
        choices.querySelector("button").focus();
      };
      document.getElementById("project-close").onclick = () => dialog.close();
      dialog.onclose = () => control.focus();
    }
    document.getElementById("project-control").hidden = false;
    return current;
  }

  async function request(action, body, {signal, background = false} = {}) {
    const id = await opening;
    if (background) return send(action, body, id, signal);
    pending++;
    try { return await send(action, body, id, signal); }
    finally { pending--; }
  }

  return {
    init: switchBlock => opening ??= open(switchBlock),
    request,
    key: key => key + ":" + projectId,
    url: path => url(path, projectId),
  };
})();
