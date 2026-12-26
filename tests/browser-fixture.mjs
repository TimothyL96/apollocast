// Shared fixture launch helpers. Never inherit native credentials or Git overrides.
import path from "node:path";
import {createInterface} from "node:readline";

export function fixtureEnvironment(home, inherited = process.env, platform = process.platform) {
  const keep = new Set(["PATH", "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC", "PATHEXT",
    "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "PROGRAMFILES", "PROGRAMFILES(X86)",
    "PROGRAMW6432", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE"]);
  const env = Object.fromEntries(Object.keys(inherited).filter(key => keep.has(key.toUpperCase()))
    .map(key => [key, inherited[key]]));
  return Object.assign(env, {HOME: home, USERPROFILE: home, APPDATA: home, LOCALAPPDATA: home,
    XDG_CONFIG_HOME: home, GIT_CONFIG_NOSYSTEM: "1", GIT_CONFIG_GLOBAL: platform === "win32" ? "NUL" : "/dev/null",
    GIT_TERMINAL_PROMPT: "0", GIT_ALLOW_PROTOCOL: "", GIT_NO_LAZY_FETCH: "1"});
}

// Use the same isolated registry as the fixture server and its worker. HOME
// alone does not redirect Apollo's OS-account registry.
export function fixtureCliArgs(root, account, args) {
  const bootstrap = `import sys\nfrom pathlib import Path\nroot, account, *args = sys.argv[1:]\nsys.path.insert(0, root)\nfrom run_engine import adapters, registration\nregistration.account_state_dir = lambda: Path(account)\nadapters.probe_adapter = lambda kind, **options: adapters._readiness(kind, reason="Native preflight is disabled in this fixture")\nfrom orchestrate import main\nsys.argv = [str(Path(root) / 'orchestrate.py'), *args]\nsys.exit(main())`;
  return ["-I", "-B", "-X", "utf8", "-c", bootstrap, path.resolve(root), path.resolve(account), ...args];
}

export function parseFixtureUrl(line) {
  // Do not include server output in thrown errors: it contains a local bearer.
  let url;
  try { url = new URL(line); } catch { throw Error("Fixture server did not announce a valid loopback URL"); }
  if (url.protocol !== "http:" || url.hostname !== "127.0.0.1" || !url.port || url.username || url.password ||
      url.pathname !== "/" || !url.searchParams.get("project") || !url.hash.slice(1)) {
    throw Error("Fixture server did not announce a valid loopback URL");
  }
  return url.href;
}

export function waitForFixtureUrl(child, timeout = 15000) {
  // Drain the server's output for its lifetime, not just its first line.
  // Reject early on launch errors or exit rather than wait for a dead child.
  const lines = createInterface({input: child.stdout});
  return new Promise((resolve, reject) => {
    let settled = false;
    const finish = (error, url) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      lines.removeListener("line", firstLine);
      child.removeListener("exit", onExit);
      if (error) reject(error); else resolve(url);
    };
    const firstLine = line => {
      try { finish(null, parseFixtureUrl(line)); } catch (error) { finish(error); }
    };
    const onExit = (code, signal) => finish(Error(`Fixture server exited before readiness (${signal ?? `code ${code}`})`));
    const timer = setTimeout(() => finish(Error("Timed out waiting for fixture server URL")), timeout);
    // Keep an error listener until close so a later process error cannot become
    // an unhandled event; exit/cleanup is checked by the caller as well.
    child.on("error", error => finish(Error(`Fixture server launch failed (${error.code ?? error.name})`)));
    child.once("exit", onExit);
    lines.once("line", firstLine);
    lines.once("close", () => finish(Error("Fixture server output closed before readiness")));
    if (child.exitCode !== null || child.signalCode !== null) onExit(child.exitCode, child.signalCode);
  });
}

// Run in the disposable browser at each journey checkpoint. Intentional scrolling
// inside the canvas and evidence panes is independent of page-level overflow.
export function layoutIssues() {
  const issues = [];
  if (document.documentElement.scrollWidth > document.documentElement.clientWidth + 1) issues.push("page overflow");
  const panels = document.querySelectorAll("dialog[open] #project-check, #guided-goal, .journey-steps, .room-controls, .review-overview, .capacity, .execution-header");
  for (const panel of panels) {
    if (!panel.getClientRects().length) continue;
    const label = panel.id || panel.className;
    if (panel.scrollWidth > panel.clientWidth + 2) issues.push(label + " overflow");
    const controls = Array.from(panel.querySelectorAll("button,select,textarea,input:not([type=hidden])"))
      .filter(node => {
        // Chromium can keep the last layout box for controls inside collapsed details.
        // The summary stays interactive. Everything else in that disclosure is hidden.
        for (let owner = node.parentElement; owner; owner = owner.parentElement) {
          if (owner.matches("details:not([open])") && !owner.querySelector(":scope > summary")?.contains(node)) return false;
        }
        return node.getClientRects().length && getComputedStyle(node).visibility === "visible";
      });
    for (const [i, node] of controls.entries()) {
      const a = node.getBoundingClientRect();
      for (const other of controls.slice(0,i)) {
        const b = other.getBoundingClientRect();
        if (Math.min(a.right,b.right) - Math.max(a.left,b.left) > 1 &&
            Math.min(a.bottom,b.bottom) - Math.max(a.top,b.top) > 1) issues.push(label + " overlap " + node.id + " " + other.id);
      }
    }
  }
  return issues;
}
