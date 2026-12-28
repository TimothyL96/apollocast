// Run with Node 22+ and BROWSER_BIN pointing to Chromium, Chrome or Edge.
import assert from "node:assert/strict";
import {execFileSync, spawn} from "node:child_process";
import {once} from "node:events";
import fs from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import {fileURLToPath} from "node:url";
import {startBrowser} from "./browser-startup.mjs";
import {fixtureEnvironment, fixtureCliArgs, waitForFixtureUrl, layoutIssues} from "./browser-fixture.mjs";

const browser = process.env.BROWSER_BIN;
if (!browser) throw Error("Set BROWSER_BIN to a local Chromium browser");
const script = fileURLToPath(new URL("../orchestrate.py", import.meta.url));
const temp = await fs.realpath(os.tmpdir());
const fixture = await fs.mkdtemp(path.join(temp, "team-builder-browser-"));
const project = path.join(fixture, "Billing exports");
const otherProject = path.join(fixture, "Catalog indexing");
const profile = path.join(fixture, "browser-profile");
const home = path.join(fixture, "home");
const account = path.join(fixture, "account");
const worker = path.join(fixture, "worker.py");
const env = fixtureEnvironment(home);
env.APOLLO_OPENAI_ACCOUNT_REVISION = "offline-preview";
const python = process.env.PYTHON_BIN || "python";
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
async function bounded(promise, label, ms = 10000) {
  let timer;
  try {
    return await Promise.race([promise, new Promise((_, reject) => {
      timer = setTimeout(() => reject(Error("Timed out waiting for " + label)), ms);
    })]);
  } finally { clearTimeout(timer); }
}
async function until(check, label) {
  for (let n = 0; n < 120; n++) {
    const result = await check();
    if (result) return result;
    await delay(80);
  }
  throw Error("Timed out waiting for " + label);
}

const running = child => child && child.pid !== undefined && child.exitCode === null && child.signalCode === null;
async function stop(child, closed, label) {
  if (!running(child)) return;
  child.kill();
  await bounded(closed, label);
}

let server, chromium, ws, closingBrowser, testError;
try {
  await Promise.all([fs.mkdir(project), fs.mkdir(otherProject), fs.mkdir(home)]);
  const cliAt = (cwd, ...args) => execFileSync(python, fixtureCliArgs(path.dirname(script), account, args), {cwd, env, timeout:10000, windowsHide:true});
  const cli = (...args) => cliAt(project, ...args);
  cli("prepare", "--select", "workspace", "--apply");
  cliAt(otherProject, "prepare", "--select", "workspace", "--apply");
  const portable = JSON.parse(cli("profile", "export", "Delivery"));
  portable.team.nodes.reverse();
  const importedWorker = portable.team.nodes.find(node => node.id === "worker-2");
  importedWorker.instructions = "Review the file manifest";
  importedWorker.settings.harness = "codex";
  const withheldWorker = portable.team.nodes.find(node => node.id === "worker-3");
  withheldWorker.instructions = "Legacy guidance withheld by the profile.";
  withheldWorker.context = {version:1, mode:"standard",
    inputs:["assignment_note", "written_scope", "source", "dependency_outputs", "native_tool"]};
  portable.version = 2;
  const portableFile = path.join(project, "reordered-profile.json");
  await fs.writeFile(portableFile, JSON.stringify(portable));
  cli("profile", "import", "--name", "Coordinator last", "--file", portableFile);
  const literal = JSON.stringify;
  const mcpEndpoint = "https://docs.example.com/mcp";
  const codexConfig = path.join(project, ".codex", "config.toml");
  const copilotConfig = path.join(project, ".github", "mcp.json");
  await Promise.all([codexConfig, copilotConfig].map(file => fs.mkdir(path.dirname(file), {recursive:true})));
  await Promise.all([
    fs.writeFile(codexConfig, `[mcp_servers.project-docs]
url = "${mcpEndpoint}"
enabled_tools = ["search_docs", "read_page"]
disabled_tools = []

[mcp_servers.release-notes]
url = "${mcpEndpoint}"
environment_id = "fixture-remote"
disabled_tools = ["publish_release"]
`),
    fs.writeFile(copilotConfig, JSON.stringify({mcpServers:{"project-docs":{
      type:"sse", url:"https://docs.example.org/events", tools:["*"],
    }}})),
  ]);
  await fs.writeFile(worker, `import sys
from pathlib import Path
sys.path.insert(0, ${literal(path.dirname(script))})
from run_engine import adapters, registration, process
from team_builder.run_launch import work
registration.account_state_dir = lambda: Path(${literal(account)})
adapters.probe_adapter = lambda kind, **options: adapters._readiness(kind, reason="Native preflight is disabled in this fixture")
def refuse_native(*args, **kwargs):
    raise AssertionError("Unexpected native execution in the local-check fixture")
adapters.prepare_adapter = refuse_native
process.execute = refuse_native
project, run, expected = sys.argv[1:]
sys.exit(work(Path(project), run, expected))
`);
  const bootstrap = `import os, runpy, secrets, sys
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, ${literal(path.dirname(script))})
from run_engine import adapters, provider_keys, registration
from team_builder import mcp_check, mcp_inventory, run_launch
registration.account_state_dir = lambda: Path(${literal(account)})
adapters.probe_adapter = lambda kind, **options: adapters._readiness(kind, reason="Native preflight is disabled in this fixture")
run_launch.WORKER = Path(${literal(worker)})
mcp_inventory.shutil = SimpleNamespace(which=lambda name: name if name == "codex" else None)
mcp_inventory.observed_at = lambda: "2026-11-27T10:05:00Z"
os.environ["ANTHROPIC_API_KEY"] = secrets.token_hex(16)
provider_keys._windows = lambda: True
real_provider_status = provider_keys.status
def fixture_provider_status(project, **kwargs):
    if project == Path(${literal(otherProject)}):
        return dict(supported=False, stored=False, revision=None)
    return real_provider_status(project, **kwargs)
provider_keys.status = fixture_provider_status
def fixture_protection(_value, _scope, *, protect):
    assert protect, "Setup must read only credential metadata"
    return b"fixture-protected-record"
provider_keys._crypt = fixture_protection
def probe_fixture(endpoint):
    assert endpoint == ${literal(mcpEndpoint)}
    return dict(status="reachable", tools=["search_docs", "read_page", "list_sections"], complete=False, note="")
mcp_check.check_endpoint = probe_fixture
sys.argv = [${literal(script)}, "ui", "--include-project", ${literal(otherProject)}]
runpy.run_path(sys.argv[0], run_name="__main__")`;
  server = spawn(python, ["-I", "-B", "-X", "utf8", "-c", bootstrap], {cwd:project, env, windowsHide:true, stdio:["ignore", "pipe", "inherit"]});
  const url = await waitForFixtureUrl(server);
  const launched = startBrowser(browser, profile, url, "1400,1000");
  chromium = launched.child;
  closingBrowser = launched.closed;
  ws = await launched.ready;
  const pending = new Map(), errors = [];
  let serial = 0, dragged;
  ws.addEventListener("close", () => {
    for (const {reject} of pending.values()) reject(Error("Browser debugging connection closed"));
    pending.clear();
  });
  ws.addEventListener("message", event => {
    const msg = JSON.parse(event.data);
    if (msg.id && pending.has(msg.id)) {
      const {resolve, reject} = pending.get(msg.id); pending.delete(msg.id);
      if (msg.error) reject(Error(msg.error.message)); else resolve(msg.result);
    }
    if (msg.method === "Input.dragIntercepted") dragged = msg.params.data;
    if (msg.method === "Runtime.exceptionThrown") {
      const {text, lineNumber, columnNumber, exception, url} = msg.params.exceptionDetails;
      errors.push([text, exception?.className, url?.split("/").pop()?.split("?")[0], lineNumber + 1, columnNumber + 1]);
    }
  });
  const send = (method, params = {}, sessionId, label = method) => bounded(new Promise((resolve, reject) => {
    const id = ++serial; pending.set(id, {resolve,reject}); ws.send(JSON.stringify({id,method,params,sessionId}));
  }), label);
  const output = process.env.BUILDER_SCREENSHOT_DIR;
  async function capture(name, directory = output) {
    if (!directory) return;
    await js("new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))");
    if (/^(guided-|research-start|navigation-options|project-check-preview|plan-preview|team-builder|apollo-cast-office-|office-review)/.test(name)) {
      const issues = await js("(" + layoutIssues.toString() + ")()");
      assert.deepEqual(issues, [], "Check layout at " + name + ": " + issues.join(", "));
    }
    const {data} = await send("Page.captureScreenshot", {format:"png"});
    await fs.mkdir(directory, {recursive:true});
    await fs.writeFile(path.join(directory, "apollo-cast-" + name + ".png"), Buffer.from(data, "base64"));
  }
  async function js(expression, sessionId) {
    const label = "browser evaluation " + expression.trim().slice(0, 140);
    const response = await send("Runtime.evaluate", {expression, returnByValue:true, awaitPromise:true}, sessionId, label);
    if (response.exceptionDetails) throw Error(response.exceptionDetails.exception?.description || expression);
    return response.result.value;
  }
  const click = selector => js("document.querySelector(" + JSON.stringify(selector) + ").click()");
  async function wait(expr) {
    try { return await until(() => js(expr), expr); }
    catch (error) {
      const page = await js(`({path:location.pathname,ready:document.readyState,
        hasApplication:!!document.querySelector("#notice")})`).catch(() => null);
      throw Error(`${error.message}; page=${JSON.stringify(page)}; browser exception count=${errors.length}`, {cause:error});
    }
  }
  async function assertNoDocumentOverflow() {
    await send("Page.bringToFront");
    // Wait for emulated viewport and responsive layout to settle. Keep the exact
    // no-page-scroll assertion; report rendered offenders on a real failure.
    await js("new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))");
    const layout = await js(`(() => {
      const width = document.documentElement.clientWidth;
      return {width, scrollWidth:document.documentElement.scrollWidth,
        offenders:[...document.querySelectorAll("body *")].filter(el => {
          const r=el.getBoundingClientRect();
          if (!r.width || !r.height || (r.right <= width + 0.5 && r.left >= -0.5) ||
              el.closest("[hidden],dialog:not([open])")) return false;
          for (let parent=el.parentElement; parent; parent=parent.parentElement) {
            if (["hidden","clip","auto","scroll"].includes(getComputedStyle(parent).overflowX)) return false;
          }
          return true;
        }).slice(0,20).map(el => ({tag:el.tagName,id:el.id,cls:typeof el.className === "string" ? el.className : "",
          right:Math.round(el.getBoundingClientRect().right),width:Math.round(el.getBoundingClientRect().width)}))};
    })()`);
    assert.equal(layout.scrollWidth, layout.width, `Unexpected document overflow: ${JSON.stringify(layout)}`);
  }
  async function reload() {
    const loader = async () => (await send("Page.getFrameTree")).frameTree.frame.loaderId;
    const previous = await loader();
    await send("Page.reload");
    await until(async () => (await loader()) !== previous, "replacement document");
    await wait("document.readyState === 'complete' && document.querySelector('.assignment-bar')?.inert === false");
  }
  async function key(name, virtualKeyCode) {
    const event = {key:name, code:name === " " ? "Space" : name, windowsVirtualKeyCode:virtualKeyCode};
    const text = name === "Enter" ? "\r" : name === " " ? " " : "";
    await send("Input.dispatchKeyEvent", {type:"keyDown", ...event, text});
    await send("Input.dispatchKeyEvent", {type:"keyUp", ...event});
  }
  async function type(selector, value) {
    await js("document.querySelector(" + JSON.stringify(selector) + ").focus()");
    await send("Input.insertText", {text:value});
  }
  async function openOption(selector) {
    if (await js("!document.querySelector(" + literal(selector) + ").getClientRects().length")) {
      await pointerClick("#setup-more");
    }
    await pointerClick(selector);
  }
  async function pointerClick(selector) {
    let previous;
    const point = await until(async () => {
      const current = await js(`(() => {
        const element = document.querySelector(${literal(selector)});
        if (!element || element.matches(":disabled") || element.closest("[inert]")) return null;
        const box = element.getBoundingClientRect();
        const x = box.left + box.width / 2, y = box.top + box.height / 2;
        if (element.contains(document.elementFromPoint(x, y))) return {x, y};
        element.scrollIntoView({block:"center", inline:"nearest", behavior:"instant"});
        return null;
      })()`);
      const settled = current && previous && previous.x === current.x && previous.y === current.y;
      previous = current;
      return settled && current;
    }, "settled pointer target " + selector);
    for (const kind of ["mousePressed","mouseReleased"])
      await send("Input.dispatchMouseEvent", {type:kind,...point,button:"left",clickCount:1});
  }
  async function mouseDrag(from, to) {
    await js("for (const selector of " + JSON.stringify([from,to]) + ") " +
      "document.querySelector(selector).scrollIntoView({block:'nearest',inline:'nearest'})");
    const center = sel => js("(() => { const r=document.querySelector(" + JSON.stringify(sel) +
      ").getBoundingClientRect(); return {x:r.left+r.width/2,y:r.top+r.height/2}; })()");
    const a = await center(from), b = await center(to);
    dragged = null;
    await send("Input.setInterceptDrags", {enabled:true});
    await send("Input.dispatchMouseEvent", {type:"mouseMoved", ...a});
    await send("Input.dispatchMouseEvent", {type:"mousePressed", ...a, button:"left", buttons:1, clickCount:1});
    await send("Input.dispatchMouseEvent", {type:"mouseMoved", x:a.x+12, y:a.y+2, button:"left", buttons:1});
    await send("Input.dispatchMouseEvent", {type:"mouseMoved", ...b, button:"left", buttons:1});
    const data = await until(() => dragged, "native dragstart");
    for (const type of ["dragEnter","dragOver","drop"]) await send("Input.dispatchDragEvent", {type,...b,data});
    await send("Input.dispatchMouseEvent", {type:"mouseReleased", ...b, button:"left", clickCount:1});
    await send("Input.setInterceptDrags", {enabled:false});
  }
  await send("Runtime.enable"); await send("Page.enable");
  await send("Page.navigate", {url});
  await wait("document.querySelector('#empty')?.hidden === false");
  assert.equal(await js("document.querySelector('#assignment-picker').hidden"), true);
  const promptReady = () => js(`(() => {
    const visible = node => node.getClientRects().length && getComputedStyle(node).visibility !== "hidden";
    const inputs = [...document.querySelectorAll("main input,main textarea,main select")].filter(visible);
    return inputs.length === 1 && inputs[0].id === "first-title" &&
      document.querySelector("#guided-first").getBoundingClientRect().bottom <= innerHeight;
  })()`);
  assert.equal(await promptReady(), true);
  await capture("guided-goal");
  for (const width of [320,390]) {
    await send("Emulation.setDeviceMetricsOverride",{width,height:740,deviceScaleFactor:1,mobile:false});
    await assertNoDocumentOverflow();
    assert.equal(await promptReady(),true);
  }
  await capture("guided-goal-mobile");
  await send("Emulation.clearDeviceMetricsOverride");
  await pointerClick("#goal-sample");
  await wait("!document.querySelector('#guided-create').disabled");
  assert.equal(await js("document.querySelector('#guided-outcome').value"),"check");
  assert.equal(await js("document.querySelector('#guided-check').open"),false);
  await pointerClick("#guided-cancel");
  await openOption("#apply-profile");
  await wait("document.querySelectorAll('.profile-roster li').length === 4");
  assert.equal(await js("document.activeElement.dataset.profile"), "Delivery");
  assert.match(await js("document.querySelector('#profile-impact').textContent"), /Start a new assignment/);
  await key("Tab",9);
  assert.equal(await js("document.activeElement.dataset.profile"), "Checks only");
  await key("Enter",13);
  await wait("!!document.querySelector('.profile-no-seats')");
  await key("Escape",27);
  await wait("!document.querySelector('#profile-dialog').open");
  const imported = JSON.parse(cli("profile", "export", "Delivery"));
  imported.team.slots = 3;
  await fs.writeFile(portableFile, JSON.stringify(imported));
  cli("profile", "import", "--name", "Added from CLI", "--file", portableFile);
  await openOption("#apply-profile");
  await wait("!!document.querySelector('.profile-card[data-profile=\"Added from CLI\"]')");
  await pointerClick('.profile-card[data-profile="Added from CLI"]');
  await wait("document.querySelector('.profile-heading h3')?.textContent === 'Added from CLI'");
  await pointerClick("#profile-apply");
  assert.equal(await js("document.querySelector('#fields select').value"), "Added from CLI");
  await type("#fields input", "Export filtered rows");
  await type("#fields textarea", "Export all 33 filtered rows");
  await click("#confirm");
  await wait("document.querySelectorAll('.seat').length === 4 && !document.querySelector('#dialog').open");
  assert.equal(await js("document.activeElement.id"), "subtitle");
  assert.match(await js("document.querySelector('#team-facts').textContent"), /3 parallel slots/);
  assert.equal(await js('document.querySelector("#seat-inspector").hidden'), true);
  assert.equal(await js('document.querySelector("nav [href^=\'/office?project=\']").textContent'), "Live Office");
  assert.equal(await js('document.querySelector("#canvas").dataset.view'), "crew");
  assert.equal(await js('document.querySelector("#crew-view").textContent'), "Crew Portrait");
  assert.equal(await js('document.querySelector("#execution-open").classList.contains("primary")'), true);
  assert.equal(await js('document.querySelectorAll(".crew .full-portrait").length'), 4);
  assert.equal(await js('document.querySelector(".seat[data-id=reviewer-4] canvas").parentElement.dataset.cast'), "vega");
  const contextButton = '.seat-context-control button';
  const contextInput = group => `#context-choices input[value="${group}"]`;
  const effectiveInstructions = () => js('document.querySelector("#instructions-effective").textContent');
  const effectiveContext = () => js('Array.from(document.querySelectorAll("#context-effective li"), item => item.textContent)');
  // Native popups can take navigation keys outside the page on macOS.
  // Send a printable key to the focused control and check the selected value.
  async function typeInitial(initial) {
    const upper = initial.toUpperCase();
    const letter = {key:initial, code:"Key" + upper, windowsVirtualKeyCode:upper.charCodeAt(0)};
    await send("Input.dispatchKeyEvent", {type:"keyDown", ...letter, text:initial});
    await send("Input.dispatchKeyEvent", {type:"keyUp", ...letter});
  }
  const selectMode = async (selector, expected) => {
    const control = `document.querySelector(${literal(selector)})`;
    await js(control + ".focus()");
    await typeInitial(expected[0].toLowerCase());
    assert.equal(await js(control + ".value"), expected);
  };
  for (const id of ["coordinator-1", "worker-2", "worker-3", "reviewer-4"]) {
    await pointerClick(`.seat[data-id="${id}"]`);
    await pointerClick(contextButton);
    assert.equal(await js('document.querySelector("#context-customization").selectedOptions[0].text'), "Use default");
    assert.equal(await js('document.querySelector("#instructions-customization").selectedOptions[0].text'), "Use default");
    assert.equal((await effectiveContext()).length, 5);
    assert.equal(await effectiveInstructions(),
      await js(`catalog.seat_defaults.instructions[seat(${literal(id)}).role]`));
    assert.ok((await effectiveInstructions()).length > 20);
    await pointerClick("#seat-context-apply");
    assert.equal(await js('document.querySelector("#save").hidden'), true);
  }
  await pointerClick("#close-seat");
  await pointerClick("#hierarchy-view");
  await wait("document.querySelectorAll('.branch').length === 4");
  await send("Emulation.setDeviceMetricsOverride", {width:390,height:844,deviceScaleFactor:1,mobile:false});
  assert.equal(await js(`(() => {
    const bounds = document.querySelector("#canvas").getBoundingClientRect();
    return [...document.querySelectorAll("#tree .seat")].every(seat => {
      const box = seat.getBoundingClientRect();
      return box.left >= bounds.left && box.right <= bounds.right;
    });
  })()`), true);
  await capture("team-hierarchy-narrow");
  await send("Emulation.clearDeviceMetricsOverride");
  await js('document.querySelector("#crew-view").focus()'); await key("Enter",13);
  await wait("document.querySelectorAll('.crew-seats > li').length === 4");
  await js('document.querySelector(".seat[data-id=worker-2]").focus()'); await key("Enter",13);
  assert.equal(await js("document.activeElement.id"), "seat-heading");
  assert.equal(await js("document.activeElement.textContent"), "worker-2");
  assert.match(await js('document.querySelector("#reporting-caption").textContent'), /worker-2 reports to coordinator-1/);
  assert.equal(await js('document.querySelectorAll(".handoff-list li").length'), 0);
  await pointerClick("#close-seat");
  assert.equal(await js("document.activeElement.dataset.id"), "worker-2");
  await send("Emulation.setDeviceMetricsOverride", {width:390,height:915,deviceScaleFactor:1,mobile:false});
  await send("Emulation.setEmulatedMedia", {features:[{name:"prefers-reduced-motion",value:"reduce"}]});
  await pointerClick('.seat[data-id="worker-2"]');
  assert.equal(await js("document.activeElement.id"), "seat-heading");
  await pointerClick(".seat-overrides > summary");
  const beforeRuntime = await js('JSON.stringify(seat("worker-2").settings)');
  await pointerClick(".seat-overrides [data-runtime-check]");
  await wait(`document.querySelector(".seat-overrides [data-runtime-check-result]").textContent.includes("No account, model access")`);
  assert.equal(await js('JSON.stringify(seat("worker-2").settings)'), beforeRuntime);
  assert.equal(await js('document.querySelector("#save").hidden'), true);
  await assertNoDocumentOverflow();
  await pointerClick(".seat-overrides [data-manage-integrations]");
  await wait("document.activeElement.id === 'integrations-heading'");
  await wait("!document.querySelector('#integrations-content').hidden");
  await wait("!document.querySelector('#integrations-refresh').disabled");
  await pointerClick("#navigation-sources summary");
  await pointerClick("#navigation-check");
  await wait("document.querySelector('#navigation-status').textContent.includes('IntelliJ MCP')");
  await assertNoDocumentOverflow();
  await pointerClick("#navigation-sources summary");
  await pointerClick("#team-setup");
  assert.equal(await js('JSON.stringify(seat("worker-2").settings)'), beforeRuntime);
  await pointerClick("#close-seat");
  await send("Emulation.clearDeviceMetricsOverride");
  await send("Emulation.setEmulatedMedia", {features:[]});
  // Integration discovery is metadata only. Never run a real installed CLI
  // merely to exercise this browser fixture.
  await openOption("#integrations-setup");
  await wait("!document.querySelector('#integrations-content').hidden");
  const integrationHarnesses = ["codex", "claude", "copilot", "cline", "opencode"];
  async function assertUncheckedIntegrations() {
    // Summary facts and installation details are separate lists. Inspect the
    // actual version/account/inference fields, not concatenated card text.
    const observed = await js(`(() => {
      const facts = list => Object.fromEntries([...list.children].map(row => [
        row.querySelector("dt").textContent, row.querySelector("dd").textContent
      ]));
      return [...document.querySelectorAll(".integration-card")].map(card => {
        const summary = facts(card.querySelector("[data-integration-checks] > .integration-facts"));
        const details = facts(card.querySelector("[data-integration-installation] > .integration-facts"));
        return {harness:card.dataset.harness, version:summary.Version,
          account:summary.Account, inference:details.Inference};
      });
    })()`);
    assert.deepEqual(observed, integrationHarnesses.map(harness => ({harness,
      version:"Not checked", account:"Not checked", inference:"Not verified"})));
  }
  assert.match(await js("document.querySelector('#integration-openchamber').textContent"), /\bnot (?:been )?paired\b/);
  await assertUncheckedIntegrations();
  await js("scrollTo(0,0)");
  await capture("integrations");
  await wait("!document.querySelector('#native-catalog-refresh').disabled");
  assert.deepEqual(await js("[...document.querySelectorAll('[data-resources]')].map(e => e.dataset.resources)"), integrationHarnesses);
  assert.equal(await js("document.querySelector('[data-catalog-for=cline]').disabled"), false);
  await pointerClick("[data-resources=claude] summary");
  await js("document.querySelector('[data-harness=claude].integration-card').scrollIntoView({block:'center'})");
  await capture("agent-resources");
  await pointerClick("[data-catalog-for=claude]");
  assert.equal(await js("document.activeElement.id"), "native-catalog-source");
  assert.equal(await js("document.activeElement.value"), "claude-project-settings");
  assert.match(await js("document.querySelector('#native-catalog-records').textContent"), /Uninspected/);
  await pointerClick("[data-shared-for=claude]");
  assert.equal(await js("document.activeElement.id"), "shared-guidance-heading");
  // Inspect only explicit text files in the disposable fixture. Confirm the
  // copy for this revision only, without installing or activating any skill.
  const guidanceRoot = path.join(fixture, "local-guide");
  await fs.mkdir(guidanceRoot);
  await fs.writeFile(path.join(guidanceRoot, "notes.md"), "Review [extra](extra.md).");
  await fs.writeFile(path.join(guidanceRoot, "extra.md"), "unselected-private-text");
  await pointerClick("#shared-reference-form > summary");
  await type("#shared-reference-name", "LocalReview");
  await type("#shared-reference-root", guidanceRoot);
  await type("#shared-reference-files", "notes.md");
  const confirmGuidance = async (name, message) => js(`(() => {
    const original = window.confirm;
    try {
      window.confirm = prompt => prompt.startsWith(${literal(message)});
      [...document.querySelectorAll("#integrations-page button")].find(b => b.textContent === ${literal(name)}).click();
    } finally { window.confirm = original; }
  })()`);
  await confirmGuidance("Inspect selected text files", "Read only the selected local text files?");
  await wait("!!document.querySelector('#shared-reference-preview button')");
  await pointerClick("#shared-reference-preview button");
  await wait("document.querySelector('#shared-guidance-list').textContent.includes('LocalReview')");
  await js(`(() => {
    const scope = document.querySelector('#shared-guidance-list [aria-label="Native scope"]');
    scope.value = "project";
    scope.dispatchEvent(new Event("change"));
  })()`);
  await pointerClick("#shared-guidance-list button:first-of-type");
  await wait("document.querySelector('#shared-guidance-list').textContent.includes('1 link outside the selection')");
  assert.doesNotMatch(await js("document.querySelector('#shared-guidance-list').textContent"), /extra.md|unselected-private-text/);
  const canAuthor = await js("api('runs-shared-guidance').then(r => r.author_supported)");
  if (canAuthor) {
    await confirmGuidance("Import as owned copy", "Copy these registered text files into a new private revision of LocalReview?");
    await wait("document.querySelector('#shared-guidance-list').textContent.includes('Imported from revision')");
    const copy = await js("api('runs-shared-guidance').then(r => r.resources.find(item => item.origin === 'owned'))");
    assert.deepEqual(copy.files.map(file => file.path), ["notes.md"]);
    assert.equal(await fs.readFile(path.join(copy.source_root, "notes.md"), "utf8"), "Review [extra](extra.md).");
    await assert.rejects(fs.access(path.join(copy.source_root, "extra.md")), {code:"ENOENT"});
  }
  await js(`(async () => {
    const {resources} = await api("runs-shared-guidance");
    for (const {ref, revision, name} of resources) {
      if (name === "LocalReview") await api("runs-shared-guidance-forget", {ref, revision});
    }
    document.querySelector("#shared-reference-form").open = false;
  })()`);
  await pointerClick("#shared-guidance-refresh");
  await wait("!document.querySelector('#shared-guidance-list').textContent.includes('LocalReview')");
  // Hold the first inventory response while switching agents.
  await js(`(() => {
    const original = window.fetch;
    window.fetch = (url, options) => {
      if (url !== "/api/runs-mcp-inventory") return original(url, options);
      window.fetch = original;
      return new Promise(resolve => {
        window.finishInventory = () => resolve(original(url, options));
      });
    };
  })()`);
  await pointerClick("[data-resources=codex] summary");
  await pointerClick("[data-resources=codex] button:first-of-type");
  await wait("typeof window.finishInventory === 'function'");
  await openOption("#integrations-setup");
  await wait("!document.querySelector('#integrations-refresh').disabled");
  await pointerClick("[data-resources=claude] summary");
  await pointerClick("[data-resources=claude] button:first-of-type");
  assert.equal(await js("document.querySelector('#inventory-content').hidden"), true);
  await js("window.finishInventory(); delete window.finishInventory");
  await wait("document.querySelector('#inventory-sources [aria-pressed=true]')?.dataset.source === 'claude-user'");
  await js(`(() => {
    const original = window.fetch;
    window.fetch = (url, options) => {
      if (url !== "/api/runs-mcp-inventory") return original(url, options);
      window.fetch = original;
      return Promise.resolve(new Response(JSON.stringify({error: "Fixture unavailable"}), {status: 400}));
    };
  })()`);
  await pointerClick("#inventory-refresh");
  await wait("!document.querySelector('#inventory-refresh').disabled");
  assert.equal(await js("document.querySelector('#inventory-content').hidden"), true);
  await openOption("#integrations-setup");
  await wait("!document.querySelector('#native-catalog-refresh').disabled");
  // Inspect only disposable project fixtures. No native process or account check.
  for (const [suffix, source, model] of [
    ["json", "opencode-project-settings", "local/one"],
    ["jsonc", "opencode-project-jsonc", "local/two"],
  ]) {
    await fs.writeFile(path.join(project, "opencode." + suffix), JSON.stringify({model, apiKey:"private-fixture"}), {flag:"wx"});
    await js(`api("runs-native-catalog-inspect", {source:${literal(source)}, approved:true}).then(() => true)`);
  }
  await wait("!document.querySelector('#native-catalog-refresh').disabled");
  await pointerClick("#native-catalog-refresh");
  await wait("!document.querySelector('#native-catalog-refresh').disabled");
  await js(`(() => {
    const select = document.querySelector("#native-catalog-source");
    select.value = "opencode-project-settings";
    select.dispatchEvent(new Event("change"));
  })()`);
  await pointerClick("#native-compare");
  await wait("document.querySelector('#native-comparison-result').textContent.includes('local/two')");
  const sourceComparison = await js("document.querySelector('#native-comparison-result').textContent");
  assert.match(sourceComparison, /local\/one/);
  assert.doesNotMatch(sourceComparison, /private-fixture/);
  await js("document.querySelector('#native-catalog-heading').scrollIntoView()");
  await capture("native-compare");
  await send("Emulation.setDeviceMetricsOverride", {width:390,height:844,deviceScaleFactor:1,mobile:false});
  await assertNoDocumentOverflow();
  await js("document.querySelector('#native-comparison').scrollIntoView()");
  await capture("native-compare-narrow");
  await js("scrollTo(0,0)");
  await capture("integrations-narrow");
  await send("Emulation.clearDeviceMetricsOverride");
  await pointerClick("#integrations-refresh");
  await wait("!document.querySelector('#integrations-refresh').disabled");
  await assertUncheckedIntegrations();
  await pointerClick("#integrations-mcp");
  await wait("!document.querySelector('#inventory-content').hidden");
  await openOption("#project-setup");
  await wait("!document.querySelector('#project-grid').hidden");
  await pointerClick("#setup-open-integrations");
  await wait("document.activeElement.id === 'integrations-heading'");
  await openOption("#project-setup");
  assert.equal(await js("document.querySelectorAll('.readiness-label').length"), 3);
  assert.match(await js("document.querySelector('#bound-project').textContent"), /team-builder-browser-/);
  assert.equal(await js("document.querySelector('#setup-apply').disabled"), true);
  await pointerClick('#setup-options input[value="codex"]');
  await pointerClick("#setup-preview");
  await wait("!document.querySelector('#setup-apply').disabled");
  const codexMarker = path.join(project, ".orchestrate", "harnesses", "codex.enabled");
  await assert.rejects(fs.access(codexMarker), {code:"ENOENT"});
  await pointerClick('#setup-options input[value="copilot"]');
  assert.equal(await js("document.querySelector('#setup-apply').disabled"), true);
  assert.equal(await js("document.querySelector('#setup-result').hidden"), true);
  await pointerClick('#setup-options input[value="copilot"]');
  await pointerClick("#setup-preview");
  await wait("!document.querySelector('#setup-apply').disabled");
  await pointerClick("#setup-apply");
  await wait("document.querySelector('#setup-result-heading').textContent === 'Prepared files'");
  await fs.access(codexMarker);

  const inventoryText = 'document.querySelector("#inventory-source").textContent';
  const inspectButton = "#inventory-source .inventory-actions button:first-child";
  const forgetButton = "#inventory-source .inventory-actions button:last-child";
  const checkButton = '.inventory-observation button[aria-label="Check endpoint for project-docs"]';
  await openOption("#inventory-setup");
  await wait("!document.querySelector('#inventory-content').hidden");
  await pointerClick('#inventory-sources button[data-source="claude-project"]');
  assert.match(await js(inventoryText), /configuration and server reachability are unknown/);
  await pointerClick(inspectButton);
  await pointerClick("#inventory-approval-submit");
  await wait(`${inventoryText}.includes("File missing")`);
  await pointerClick('#inventory-sources button[data-source="copilot-project-github"]');
  await pointerClick(inspectButton);
  await pointerClick("#inventory-approval-submit");
  await wait(`${inventoryText}.includes("All tools (*)")`);
  assert.match(await js(inventoryText), /Reachability for this transport is unknown/);
  await pointerClick('#inventory-sources button[data-source="codex-project"]');
  await pointerClick(inspectButton);
  assert.match(await js('document.querySelector("#inventory-approval-scope").textContent'), /\.codex\/config\.toml.*Project scope/);
  await key("Escape", 27);
  assert.match(await js(inventoryText), /Approval is required/);
  await pointerClick(inspectButton);
  await pointerClick("#inventory-approval-submit");
  await wait(`${inventoryText}.includes("project-docs")`);
  assert.match(await js(inventoryText), /Declared tool filters/);
  assert.match(await js(inventoryText), /DenyEmpty list/);
  assert.match(await js(inventoryText), /AllowNot declaredDenypublish_release/);
  assert.match(await js(inventoryText), /Enabled in this file/);
  assert.match(await js(inventoryText), /reachability from this host unknown/);
  assert.equal(await js('document.querySelectorAll(".inventory-observation button").length'), 1);
  await pointerClick(checkButton);
  assert.equal(await js('document.activeElement.id'), "inventory-endpoint");
  assert.equal(await js('document.querySelector("#inventory-endpoint").value'), "");
  await type("#inventory-endpoint", mcpEndpoint + "?credential=fixture");
  await click("#inventory-approval-submit");
  assert.equal(await js('document.querySelector("#inventory-approval").open'), true);
  assert.match(await js('document.querySelector("#inventory-endpoint").validationMessage'), /without credentials/);
  await pointerClick("#inventory-approval-cancel");
  await pointerClick(checkButton);
  assert.equal(await js('document.querySelector("#inventory-endpoint").value'), "");
  await type("#inventory-endpoint", "http://127.0.0.1:45132/mcp");
  await pointerClick("#inventory-approval-submit");
  await wait('!document.querySelector("#inventory-content").inert');
  assert.match(await js('document.querySelector("#inventory-message").textContent'), /could not be matched/);
  assert.equal(await js('document.querySelector("#inventory-endpoint").value'), "");
  await pointerClick(checkButton);
  await type("#inventory-endpoint", mcpEndpoint);
  assert.equal(await js('document.querySelector("#inventory-endpoint").value'), mcpEndpoint);
  await pointerClick("#inventory-approval-submit");
  await wait('!document.querySelector("#inventory-content").inert');
  assert.equal(await js('document.querySelector("#inventory-message").textContent'), "Endpoint check recorded.");
  assert.match(await js(inventoryText), /list_sections/);
  assert.match(await js(inventoryText), /Last endpoint checkReachable/);
  assert.equal(await js('document.querySelectorAll("#inventory-source time").length'), 2);
  assert.equal(await js('document.querySelector("#inventory-endpoint").value'), "");
  assert.equal(await js(`${inventoryText}.includes(${literal(mcpEndpoint)})`), false);
  await pointerClick("#inventory-overview summary");
  assert.equal(await js('document.querySelector("#inventory-overview-counts").textContent'), "Codex 2 · Claude Code 0 · GitHub Copilot CLI 1");
  const overview = 'document.querySelector("#inventory-overview-groups").textContent';
  assert.match(await js(overview), /3 advertised tools · Partial listing/);
  assert.match(await js(overview), /Unchecked.*Tool count unknown/);
  assert.equal(await js('Array.from(document.querySelectorAll(".inventory-overview-server strong")).filter(name => name.textContent === "project-docs").length'), 2);
  await pointerClick('#inventory-overview-groups button[data-source="copilot-project-github"]');
  assert.match(await js(inventoryText), /GitHub Copilot.*All tools \(\*\)/);
  assert.equal(await js('document.activeElement.id'), "inventory-source");
  await pointerClick('#inventory-overview-groups button[data-source="codex-project"]');
  assert.match(await js(inventoryText), /\.codex\/config\.toml.*list_sections/);
  await send("Emulation.setTimezoneOverride", {timezoneId:"UTC"});
  await send("Emulation.setDeviceMetricsOverride", {width:1400,height:1300,deviceScaleFactor:1,mobile:false});
  await pointerClick("#inventory-refresh");
  await wait(`!document.querySelector("#inventory-content").inert && ${inventoryText}.includes("list_sections")`);
  await js("scrollTo(0,0)");
  if (output) {
    await js("new Promise(resolve => requestAnimationFrame(resolve))");
    const {cssContentSize:{height}} = await send("Page.getLayoutMetrics");
    await send("Emulation.setDeviceMetricsOverride", {width:1400,height:Math.ceil(height),deviceScaleFactor:1,mobile:false});
    await capture("mcp-inventory");
  }
  await send("Emulation.setTimezoneOverride", {timezoneId:""});
  await send("Emulation.setDeviceMetricsOverride", {width:390,height:915,deviceScaleFactor:1,mobile:false});
  await assertNoDocumentOverflow();
  assert.equal(await js('document.querySelector(".inventory-harnesses").getClientRects().length'), 1);
  await send("Emulation.clearDeviceMetricsOverride");
  await pointerClick(inspectButton);
  await pointerClick("#inventory-approval-submit");
  await wait(`${inventoryText}.includes("This endpoint has no saved check")`);
  assert.equal(await js(`${inventoryText}.includes("list_sections")`), false);
  await js('api("runs-mcp-inspect", {source:"codex-project", approved:true}).then(() => true)');
  await pointerClick(forgetButton);
  await wait('!document.querySelector("#inventory-content").inert');
  assert.match(await js('document.querySelector("#inventory-message").textContent'), /changed/);
  await pointerClick("#inventory-refresh");
  await wait('!document.querySelector("#inventory-content").inert');
  await pointerClick(forgetButton);
  await wait(`${inventoryText}.includes("Approval is required")`);
  await Promise.all([fs.unlink(codexConfig), fs.unlink(copilotConfig)]);

  const providerText = 'document.querySelector("#provider-content").textContent';
  const providerStatus = 'document.querySelector("#provider-message").textContent';
  const credentialField = "#provider-key";
  const manageKey = '[data-provider-action="save"]';
  const removeKey = ".provider-card-featured .provider-actions button:last-child";
  const keyDialog = 'document.querySelector("#provider-approval").open';
  const emptyKey = 'document.querySelector("#provider-key").value.length === 0';
  const approveProvider = "#provider-approval-submit";
  const providerIdle = '!document.querySelector("#provider-refresh").disabled';
  await pointerClick("#inventory-open-providers");
  await wait('!document.querySelector("#provider-content").hidden');
  assert.equal(await js('document.activeElement.id'), "provider-heading");
  assert.equal(await js('document.querySelector("#provider-setup").getAttribute("aria-pressed")'), "true");
  assert.equal(await js('document.querySelector("#inventory-page").hidden'), true);
  assert.match(await js(providerText), /Project keyMissingRuntime keyEnvironment variable detectedAPI endpointhttps:\/\/api\.anthropic\.comCredential for new plansRuntime environmentProvider acceptanceUnverified/);
  assert.match(await js(providerText), /ChatGPTCodexManaged by harness.*GitHub Copilot.*Discovery only/);
  assert.equal(await js('document.querySelector("#provider-content").querySelectorAll("button").length'), 1);
  assert.equal(await js(`document.querySelector(${literal(manageKey)}).textContent`), "Add key…");
  await send("Emulation.setDeviceMetricsOverride", {width:390,height:820,deviceScaleFactor:1,mobile:false});
  await assertNoDocumentOverflow();
  await pointerClick(manageKey);
  assert.equal(await js('document.activeElement.id'), "provider-key");
  assert.equal(await js('document.activeElement.type'), "password");
  assert.equal(await js('document.activeElement.hasAttribute("name")'), false);
  assert.match(await js('document.querySelector("#provider-approval-project").textContent'), /Billing exports/);
  assert.equal(await js('document.querySelector("#provider-approval").scrollWidth'),
    await js('document.querySelector("#provider-approval").clientWidth'));
  assert.equal(await js(emptyKey), true);
  await type(credentialField, crypto.randomUUID());
  await key("Escape", 27);
  assert.equal(await js(keyDialog), false);
  assert.equal(await js(emptyKey), true);
  assert.equal(await js(`document.activeElement.matches(${literal(manageKey)})`), true);
  await send("Emulation.clearDeviceMetricsOverride");
  if (output) {
    await send("Emulation.setDeviceMetricsOverride", {width:1400,height:755,deviceScaleFactor:1,mobile:false});
    await js("scrollTo(0,0)");
    await pointerClick(manageKey);
    assert.equal(await js(emptyKey), true);
    await capture("provider-access");
    await pointerClick("#provider-approval-cancel");
    await send("Emulation.clearDeviceMetricsOverride");
  }

  await pointerClick(manageKey);
  await pointerClick(approveProvider);
  assert.equal(await js(keyDialog), true);
  assert.equal(await js('document.querySelector("#provider-key").getAttribute("aria-invalid")'), "true");
  assert.equal(await js(emptyKey), true);
  assert.equal(await js(`(() => {
    const clipboardData = new DataTransfer();
    clipboardData.setData("text/plain", "First line\\nSecond line");
    return document.querySelector("#provider-key").dispatchEvent(new ClipboardEvent("paste", {clipboardData,cancelable:true}));
  })()`), false);
  assert.equal(await js(emptyKey), true);
  await type(credentialField, crypto.randomUUID());
  await js('window.dispatchEvent(new PageTransitionEvent("pagehide"))');
  assert.equal(await js(keyDialog), false);
  assert.equal(await js(emptyKey), true);

  await pointerClick(manageKey);
  await type(credentialField, crypto.randomUUID());
  await pointerClick(approveProvider);
  assert.equal(await js(emptyKey), true);
  await wait(`${providerStatus} === "Project key saved." && ${providerIdle}`);
  assert.match(await js(providerText), /Project keyEncrypted record savedRuntime keyEnvironment variable detected.*Credential for new plansSaved project keyProvider acceptanceUnverified/);
  assert.equal(await js(`document.querySelector(${literal(manageKey)}).textContent`), "Replace key…");

  // A concurrent approval changes the revision without updating this tab’s rendered controls.
  await js(`(async () => {
    const {providers} = await api("providers-status", {});
    const {revision} = providers.find(provider => provider.id === "anthropic");
    await api("providers-save", {provider:"anthropic", approved:true, expected_revision:revision, key:crypto.randomUUID()});
  })()`);
  await pointerClick(manageKey);
  await type(credentialField, crypto.randomUUID());
  await pointerClick(approveProvider);
  await wait(`${providerStatus}.includes("Could not update the project key") && ${providerIdle}`);
  assert.equal(await js(emptyKey), true);
  assert.match(await js(providerText), /Encrypted record saved/);

  await pointerClick(manageKey);
  await type(credentialField, crypto.randomUUID());
  await pointerClick(approveProvider);
  await wait(`${providerStatus} === "Project key replaced." && ${providerIdle}`);
  await pointerClick(removeKey);
  assert.equal(await js('document.activeElement.id'), "provider-approval-cancel");
  assert.equal(await js('document.querySelector("#provider-key-field").hidden'), true);
  await key("Enter", 13);
  assert.equal(await js(keyDialog), false);
  assert.match(await js(providerText), /Encrypted record saved/);
  await pointerClick(removeKey);
  await pointerClick(approveProvider);
  await wait(`${providerStatus} === "Project key removed." && ${providerIdle}`);
  assert.match(await js(providerText), /Project keyMissingRuntime keyEnvironment variable detected.*Credential for new plansRuntime environmentProvider acceptanceUnverified/);

  await pointerClick("#team-setup");
  assert.equal(await js("document.querySelector('#subtitle').textContent"), "Export filtered rows");
  await openOption("#tools"); await wait('document.querySelector("#catalog-dialog").open');
  const registered = await js('document.querySelector("#catalog-choice").options.length');
  await click("#catalog-test");
  await wait('document.querySelector("#catalog-result").textContent.includes(\'"passed": true\')');
  await type("#tool-instruction", "List removed CLI options");
  await click("#tool-propose"); await wait('!document.querySelector("#tool-prepare").hidden');
  assert.equal(await js('document.querySelector("#catalog-choice").options.length'), registered);
  await click("#tool-prepare"); await wait('!document.querySelector("#tool-approve").hidden');
  assert.equal(await js('document.querySelector("#catalog-choice").options.length'), registered);
  await click("#tool-approve");
  await wait('document.querySelector("#catalog-result").textContent.includes("Registered removed-cli-options@1.0.0") && !document.querySelector("#catalog-close").disabled');
  await click("#catalog-close");
  await pointerClick(".team-options summary");
  await click('[aria-label="More sub-orchestrators"]');
  const sub = await js('document.querySelector(".seat[data-role=sub-orchestrator]").dataset.id');
  await pointerClick(`.seat[data-id="${sub}"]`);
  await pointerClick(contextButton);
  assert.equal(await js('document.querySelector("#context-default-source").textContent'), "Sub-orchestrator role default");
  assert.equal(await js('document.querySelector("#instructions-default-source").textContent'), "Sub-orchestrator role default");
  assert.equal(await effectiveInstructions(), await js('catalog.seat_defaults.instructions["sub-orchestrator"]'));
  await key("Escape",27);
  await mouseDrag('.seat[data-id="worker-2"]', '.seat[data-role="sub-orchestrator"]');
  const parent = 'Array.from(document.querySelectorAll("#inspector label")).find(e=>e.firstChild.textContent==="Reports to").querySelector("select")';
  assert.equal(await js(parent + ".value"), sub);
  assert.match(await js('document.querySelector("#reporting-caption").textContent'), new RegExp(sub));
  assert.equal(await js('document.querySelectorAll(".handoff-list li").length'), 0);
  // Reparent back to the root with only the keyboard.
  await js(parent + ".focus()");
  await typeInitial("c");
  await wait(parent + '.value === "coordinator-1"');
  assert.equal(await js(parent + " === document.activeElement"), true);
  assert.match(await js('document.querySelector("#reporting-caption").textContent'), /worker-2 reports to coordinator-1/);
  // Drop a new role from the palette, then retire its manager and keep the child.
  await pointerClick("#add-seat summary");
  await mouseDrag('[aria-label="Add Worker"]', '.seat[data-role="sub-orchestrator"]');
  const child = await js('document.querySelector(".seat[aria-pressed=true]").dataset.id');
  assert.equal(await js(parent + ".value"), sub);
  await click('[aria-label="Fewer sub-orchestrators"]');
  assert.equal(await js('document.querySelectorAll("#fields select")[1].value'), "coordinator-1");
  await click("#confirm");
  await wait('document.querySelectorAll(".seat[data-role=sub-orchestrator]").length === 0');
  await click('.seat[data-id="' + child + '"]');
  assert.equal(await js(parent + ".value"), "coordinator-1");
  await click('[aria-label="More sub-orchestrators"]');
  await click('[aria-label="More reviewers"]');
  await wait('document.querySelectorAll(".seat[data-role=reviewer]").length === 2');
  await click('[aria-label="Fewer reviewers"]'); await click("#confirm");
  await wait('document.querySelectorAll(".seat[data-role=reviewer]").length === 1');
  await click('.seat[data-id="worker-2"]');
  await pointerClick(".seat-options > summary");
  await selectMode("#name-mode", "generated");
  await wait('document.querySelector(".seat[data-id=worker-2] strong").textContent !== "worker-2"');
  assert.equal(await js('document.querySelector(".seat[data-id=worker-2] .identity").dataset.cast'), "atlas");
  const fieldControl = name => 'Array.from(document.querySelectorAll("#inspector label")).find(e=>e.firstChild.textContent===' +
    JSON.stringify(name) + ').querySelector("input,textarea")';
  const grantedTool = 'Array.from(document.querySelectorAll("#inspector label")).find(e=>e.textContent.includes("removed-cli-options@1.0.0")).querySelector("input")';
  await js(grantedTool + ".closest('details').open = true");
  await js(grantedTool + ".click()");
  await pointerClick(contextButton);
  assert.equal(await js('document.activeElement.id'), 'seat-context-close');
  assert.equal(await js('document.querySelector("#seat-context-mode-field").hidden'), true);
  assert.match(await js('document.querySelector("#seat-context-edits").textContent'), /require approval for each job/);
  const workerDefault = await effectiveInstructions();
  await key("Tab",9);
  assert.equal(await js('document.activeElement.id'), 'context-customization');
  await typeInitial("r");
  assert.deepEqual(await effectiveContext(), ["Required job context only"]);
  await mouseDrag('#context-choices label[data-context="written_scope"]', '.seat-effective:has(#context-effective)');
  assert.equal(await js(`document.querySelector(${literal(contextInput("written_scope"))}).checked`), true);
  await mouseDrag('#context-effective li[data-context="written_scope"]', '#context-choices');
  assert.deepEqual(await effectiveContext(), ["Required job context only"]);
  await pointerClick(contextInput("written_scope"));
  await js(`document.querySelector(${literal(contextInput("source"))}).focus()`);
  await key(" ",32);
  assert.ok((await effectiveContext()).includes("Committed job files"));
  await pointerClick(contextInput("native_tool"));
  assert.equal(await effectiveInstructions(), workerDefault);
  await selectMode("#instructions-customization", "replace");
  const overrideLimit = await js("catalog.seat_defaults.override_limit");
  await type("#seat-instructions", "📌".repeat(overrideLimit - 1) + "a");
  assert.equal(await js('document.querySelector("#seat-instructions").validity.valid'), true);
  await type("#seat-instructions", "b");
  assert.equal(await js('document.querySelector("#seat-instructions").validity.customError'), true);
  await js('document.querySelector("#seat-instructions").select()');
  await type("#seat-instructions", "Check the export contract");
  assert.equal(await effectiveInstructions(), "Check the export contract");
  await send("Emulation.setDeviceMetricsOverride", {width:390,height:820,deviceScaleFactor:1,mobile:false});
  await assertNoDocumentOverflow();
  assert.equal(await js('document.querySelector("#seat-context-apply").getBoundingClientRect().bottom <= innerHeight'), true);
  await pointerClick("#seat-context-apply");
  await send("Emulation.clearDeviceMetricsOverride");
  assert.equal(await js('document.activeElement.textContent'), 'Context & instructions');
  assert.equal(await js('document.querySelector("#seat-context-summary").textContent'), 'Context · Replaced / Instructions · Replaced');
  await pointerClick('.seat[data-role="reviewer"]');
  await pointerClick(contextButton);
  await key("Tab",9);
  assert.equal(await js('document.activeElement.id'), 'seat-context-mode');
  await typeInitial("s");
  assert.match(await js('document.querySelector("#seat-context-baseline").textContent'), /approved numeric or boolean check observations/);
  assert.equal(await js('document.querySelector("#seat-context-edits").hidden'), true);
  assert.equal(await js('document.querySelector("#seat-customizations").hidden'), true);
  assert.equal(await js('document.querySelector("#seat-context-protected").hidden'), false);
  await pointerClick("#seat-context-apply");
  assert.match(await js('document.querySelector("#seat-context-summary").textContent'), /Source-blind acceptance only/);
  await click("#save"); await wait('document.querySelector("#status").textContent.includes("revision 2")');
  await click("#templates"); await type("#fields input", "Export team"); await click("#confirm");
  await wait('document.querySelector("#notice").textContent.includes("Profile saved")');
  await openOption("#new"); await type("#fields input", "Second ticket");
  await selectMode("#fields select", "Export team");
  await click("#confirm");
  await wait('document.querySelector("#subtitle").textContent === "Second ticket" && !document.querySelector("#dialog").open');
  await click('.seat[data-id="worker-2"]');
  assert.equal(await js(grantedTool + ".checked"), true);
  await pointerClick(contextButton);
  assert.equal(await effectiveInstructions(), "Check the export contract");
  assert.equal(await js('document.querySelector("#instructions-default-source").textContent'), "Saved profile default");
  assert.deepEqual(await effectiveContext(), ["Written assignment scope", "Committed job files", "Approved native tool call"]);
  await selectMode("#context-customization", "add");
  await pointerClick(contextInput("assignment_note"));
  assert.ok((await effectiveContext()).includes("Assignment notes"));
  await pointerClick("#context-reset");
  assert.equal(await js('document.activeElement.id'), "context-customization");
  assert.deepEqual(await effectiveContext(), ["Written assignment scope", "Committed job files", "Approved native tool call"]);
  await selectMode("#instructions-customization", "add");
  await type("#seat-instructions", "Keep the audit output separate.");
  assert.equal(await effectiveInstructions(), "Check the export contract\n\nKeep the audit output separate.");
  await pointerClick("#instructions-reset");
  assert.equal(await js('document.activeElement.id'), "instructions-customization");
  assert.equal(await effectiveInstructions(), "Check the export contract");
  await selectMode("#context-customization", "replace");
  await key("Escape",27);
  assert.equal(await js('document.querySelector("#seat-context-summary").textContent'), 'Using team defaults');
  assert.equal(await js('document.querySelector("#save").hidden'), true);
  await pointerClick('.seat[data-role="reviewer"]');
  await pointerClick(contextButton);
  assert.equal(await js('document.querySelector("#seat-context-mode").value'), 'source-blind-acceptance');
  await key("Escape",27);
  await pointerClick('.seat[data-id="worker-2"]');
  assert.equal(await js('document.querySelectorAll(".seat[data-role=sub-orchestrator]").length'), 1);
  for (const [label, value] of [["Assignment notes","Preserve row order"],
                               ["Assignment scope","CSV export filter"], ["Harness","codex"]]) {
    const control = fieldControl(label);
    await js(control + ".closest('details')?.setAttribute('open',''); " + control + ".focus()");
    await send("Input.insertText", {text:value});
  }
  await pointerClick('.seat-inputs input');
  await wait('document.querySelector(".seat-inputs input").checked');
  assert.match(await js("document.querySelector('#handoffs').textContent"), /coordinator-1/);
  assert.match(await js("document.querySelector('#seat-runtime').textContent"), /HarnesscodexSeat override/);
  await openOption("#apply-profile");
  await wait("document.querySelector('.profile-heading h3')?.textContent === 'Export team'");
  assert.match(await js("document.querySelector('#profile-impact').textContent"), /Replaces team members, scope, context, runtimes and tools in this draft/);
  await send("Emulation.setDeviceMetricsOverride", {width:390,height:820,deviceScaleFactor:1,mobile:false});
  assert.equal(await js("document.querySelector('#profile-dialog').getBoundingClientRect().right <= innerWidth"), true);
  assert.equal(await js("document.querySelector('#profile-apply').getBoundingClientRect().bottom <= innerHeight"), true);
  await send("Emulation.clearDeviceMetricsOverride");
  assert.match(await js("document.querySelector('.profile-roster').textContent"), /removed-cli-options@1\.0\.0/);
  assert.match(await js("document.querySelector('.profile-roster').textContent"), /Source-blind acceptance only/);
  await pointerClick('.profile-card[data-profile="Delivery"]');
  await wait("document.querySelector('.profile-heading h3')?.textContent === 'Delivery'");
  const comparison = await js("document.querySelector('.profile-comparison').textContent");
  assert.match(comparison, /Permitted toolsremoved-cli-options@1\.0\.0 → None/);
  assert.match(comparison, /Effective instructionsCheck the export contract → /);
  assert.match(comparison, /Seat contextSource-blind acceptance only → /);
  assert.equal(await js("document.querySelector('.profile-comparison').open"), false);
  assert.equal(await js('document.querySelectorAll(".seat").length'), 6);
  await key("Tab",9); await key("Enter",13);
  await wait("document.querySelector('.profile-heading h3')?.textContent === 'Checks only'");
  await pointerClick(".profile-comparison summary");
  assert.equal(await js("document.querySelector('.profile-comparison').open"), true);
  const removal = await js("document.querySelector('.profile-comparison').textContent");
  assert.match(removal, /Seats6 → 0/);
  assert.match(removal, /Assignment notesPreserve row order → None/);
  assert.match(removal, /Assignment scopeCSV export filter → None/);
  assert.match(removal, /Job dependenciescoordinator-1 → None/);
  assert.match(removal, /Runtime override · harnesscodex → None/);
  await pointerClick("#profile-apply");
  await wait('document.querySelectorAll(".seat").length === 0 && !document.querySelector("#profile-dialog").open');
  assert.equal(await js("document.activeElement.id"), "save");
  await key("Enter",13);
  await wait('document.querySelector("#status").textContent.includes("revision 2")');
  await wait('document.activeElement.id === "execution-open"');
  await reload();
  await wait('document.querySelector("#tree")?.textContent.includes("Checks only")');
  await openOption("#apply-profile");
  await wait('!!document.querySelector(\'[data-profile="Coordinator last"]\')');
  await pointerClick('[data-profile="Coordinator last"]');
  await wait("document.querySelector('.profile-heading h3')?.textContent === 'Coordinator last'");
  await pointerClick(".profile-comparison summary");
  const addition = await js("document.querySelector('.profile-comparison').textContent");
  assert.match(addition, /Effective instructionsNone → Review the file manifest/);
  assert.match(addition, /Runtime override · harnessNone → codex/);
  assert.doesNotMatch(addition, /Legacy guidance withheld by the profile/);
  await pointerClick("#profile-apply");
  await wait('document.querySelectorAll(".seat").length === 4 && document.querySelector("#seat-inspector").hidden');
  await pointerClick('.seat[data-id="worker-3"]');
  await pointerClick(contextButton);
  assert.equal(await js('document.querySelector("#context-default-source").textContent'), "Saved profile default");
  assert.equal(await js('document.querySelector("#instructions-default-source").textContent'), "Worker role default");
  assert.equal(await effectiveInstructions(), await js("catalog.seat_defaults.instructions.worker"));
  await key("Escape",27);
  await pointerClick("#add-seat summary");
  await pointerClick('[aria-label="Add Worker"]');
  assert.equal(await js(parent + ".value"), "coordinator-1");
  await pointerClick("#save");
  await wait('document.querySelector("#status").textContent.includes("revision 3")');
  await js(`(async () => {
    const data = await api("create", {title:"Large team", profile:"Delivery"});
    for (let sequence = 5; sequence <= 32; sequence++) {
      data.team.nodes.push({
        id:"worker-" + sequence, role:"worker", parent:"coordinator-1",
        name_mode:"custom", name:"Release workstream " + sequence, needs:[], settings:{}
      });
    }
    data.team.next_id = 33;
    accept(await api("update", data));
    await refreshCatalog();
  })()`);
  assert.equal(await js('document.querySelectorAll(".crew-seats .seat").length'), 32);
  await js('document.querySelector("#find-seat summary").focus()'); await key("Enter",13);
  await wait('document.querySelector("#find-seat").open');
  assert.equal(await js('document.querySelector("#seat-picker").options.length'), 32);
  await js('document.querySelector("#seat-picker").value = "worker-32"');
  await js('document.querySelector("#edit-picked-seat").focus()'); await key("Enter",13);
  assert.equal(await js('document.activeElement.textContent'), "Release workstream 32");
  assert.equal(await js('document.querySelector("#seat-label code").textContent'), "worker-32");
  await pointerClick("#close-seat");
  assert.equal(await js('document.activeElement.parentElement.id'), "find-seat");
  await send("Emulation.setDeviceMetricsOverride", {width:320,height:800,deviceScaleFactor:1,mobile:false});
  await assertNoDocumentOverflow();
  // The menu and each view remain operable, not merely clipped to fit.
  await pointerClick("#find-seat summary");
  await wait('document.querySelector("#find-seat").open');
  await assertNoDocumentOverflow();
  assert.equal(await js('document.querySelector("#seat-picker").options.length'), 32);
  await js('document.querySelector("#seat-picker").value = "worker-32"');
  await pointerClick("#edit-picked-seat");
  assert.equal(await js('document.querySelector("#seat-label code").textContent'), "worker-32");
  await assertNoDocumentOverflow();
  await pointerClick("#close-seat");
  await send("Emulation.clearDeviceMetricsOverride");
  const git = (...args) => execFileSync("git", ["-c", "user.name=Apollo Fixture",
    "-c", "user.email=fixture@example.invalid", ...args], {cwd:project, env, timeout:10000}).toString().trim();
  git("init", "-q", "--template=");
  await fs.writeFile(path.join(project, "export.csv"), "member,label\nm01,First\n");
  await fs.writeFile(path.join(project, "options.json"), '{"before":["--quiet"],"after":["--quiet","--verbose"]}\n');
  await fs.writeFile(path.join(project, "verify.py"), "raise RuntimeError('registration must never execute the script')\n");
  git("add", "verify.py");
  git("add", "export.csv", "options.json"); git("commit", "-qm", "Initial export");
  const baseline = git("rev-parse", "HEAD");
  await fs.writeFile(path.join(project, "export.csv"), "member,label\nm01,First\nm02,Second\nm03,Third\n");
  git("add", "export.csv"); git("commit", "-qm", "Export the complete selection");
  await openOption("#tools");
  await wait("document.querySelector('#catalog-dialog').open");
  await click("#project-check summary");
  await type("#check-ref","verify-export@1.0.0");
  await type("#check-description","Verify selected exports");
  await type("#check-script","verify.py");
  await type("#check-paths","export.csv");
  await click("#check-base");
  await wait("document.querySelector('#check-commit').value.length >= 40");
  await click("#check-prepare");
  await wait("!document.querySelector('#check-register').hidden && !document.querySelector('#check-register').disabled");
  await js("document.querySelector('#project-check').scrollIntoView({block:'start'})");
  await capture("project-check-preview");
  await type("#check-description","Review selected exports");
  assert.ok(await js("document.querySelector('#check-register').hidden"));
  await click("#check-prepare");
  await wait("!document.querySelector('#check-register').hidden && !document.querySelector('#check-register').disabled");
  await click("#check-register");
  await wait("document.querySelector('#check-status').textContent.includes('Registered verify-export@1.0.0')");
  await click("#catalog-close");
  const inheritedJobs = await js(`(async () => {
    const data = await api("create", {title:"Review the export with role defaults",
      criteria:"Check membership and order.", profile:"Delivery"});
    const jobs = data.team.nodes.map(({id}) => ({id, seat:id, kind:"harness",
      instruction:"Check the committed row order.", paths:["export.csv"]}));
    await api("plan-draft-save", {assignment:data.id, revision:data.revision, draft_revision:0, spec:{jobs}});
    accept(data);
    await refreshCatalog();
    return jobs;
  })()`);
  const previewFacts = () => js(`Object.fromEntries([...document.querySelectorAll(".execution-preview-job")].map(card =>
    [card.querySelector("summary").textContent.split(" · ")[0],
      Object.fromEntries([...card.querySelectorAll("dt")].map(term => [term.textContent, term.nextElementSibling.textContent]))]))`);
  await pointerClick("#execution-open");
  await wait('!document.querySelector("#execution-preview").disabled');
  await pointerClick("#execution-preview");
  await wait('!document.querySelector("#execution-result").hidden');
  const untouched = await previewFacts();
  assert.equal(await js('document.querySelector("#status").textContent'), "Saved · revision 1");
  for (const {id} of inheritedJobs) {
    assert.equal(untouched[id]["Effective seat instructions"],
      await js(`catalog.seat_defaults.instructions[seat(${literal(id)}).role]`));
    assert.equal(untouched[id]["Task instruction"], "Check the committed row order.");
    assert.equal(untouched[id]["Requested read paths"], "export.csv");
  }
  const extraReview = "Cite the first missing member ID and the matching check receipt.";
  await pointerClick('.seat[data-id="reviewer-4"]');
  await pointerClick(contextButton);
  await selectMode("#context-customization", "replace");
  await pointerClick(contextInput("dependency_outputs"));
  await selectMode("#instructions-customization", "add");
  await type("#seat-instructions", extraReview);
  const reviewerInstructions = untouched["reviewer-4"]["Effective seat instructions"] + "\n\n" + extraReview;
  assert.equal(await effectiveInstructions(), reviewerInstructions);
  assert.deepEqual(await effectiveContext(), ["Dependency receipts and outputs"]);
  await pointerClick("#seat-context-apply");
  await pointerClick("#save");
  await wait('document.querySelector("#status").textContent === "Saved · revision 2"');
  await pointerClick("#execution-save");
  await wait('!document.querySelector("#execution-preview").disabled');
  await pointerClick("#execution-preview");
  await wait('!document.querySelector("#execution-result").hidden');
  const mixed = await previewFacts();
  assert.deepEqual(mixed["worker-2"], untouched["worker-2"]);
  assert.equal(mixed["reviewer-4"]["Effective seat instructions"], reviewerInstructions);
  assert.equal(mixed["reviewer-4"]["Selected optional groups"], "Dependency receipts and outputs");
  assert.equal(mixed["reviewer-4"]["Requested read paths"], undefined);
  assert.equal(mixed["reviewer-4"]["Task instruction"], untouched["reviewer-4"]["Task instruction"]);
  assert.match(mixed["reviewer-4"]["Effective task inputs"], /Assignment intent, Task instruction/);
  await pointerClick("#templates");
  await type("#fields input", "Folded reviewer defaults");
  await pointerClick("#confirm");
  await wait('document.querySelector("#notice").textContent.includes("Profile saved")');
  await openOption("#apply-profile");
  await wait('document.querySelector(".profile-heading h3")?.textContent === "Folded reviewer defaults"');
  await pointerClick(".profile-comparison summary");
  const foldedProfile = await js('document.querySelector(".profile-comparison").textContent');
  assert.match(foldedProfile, /Context customizationReplace default → Use default/);
  assert.match(foldedProfile, /Context defaultAll optional input groups → Dependency receipts and outputs/);
  assert.match(foldedProfile, /Instructions customizationAdd to default → Use default/);
  assert.ok(foldedProfile.includes("Instructions default" + untouched["reviewer-4"]["Effective seat instructions"] +
    " → " + reviewerInstructions));
  assert.doesNotMatch(foldedProfile, /Effective instructions|Seat context|The team settings match/);
  await key("Escape",27);
  await pointerClick(contextButton);
  await selectMode("#seat-context-mode", "source-blind-acceptance");
  assert.equal(await js('document.querySelector("#acceptance-instructions-effective").textContent'),
    await js("catalog.seat_defaults.acceptance_instructions"));
  assert.equal(await effectiveInstructions(), "");
  assert.deepEqual(await effectiveContext(), []);
  await pointerClick("#seat-context-apply");
  await pointerClick(contextButton);
  assert.equal(await js('document.querySelector("#seat-customizations").hidden'), true);
  await selectMode("#seat-context-mode", "standard");
  assert.equal(await effectiveInstructions(), reviewerInstructions);
  assert.deepEqual(await effectiveContext(), ["Dependency receipts and outputs"]);
  await pointerClick("#context-reset");
  await pointerClick("#instructions-reset");
  await pointerClick("#seat-context-apply");
  await pointerClick("#save");
  await wait('document.querySelector("#status").textContent === "Saved · revision 3"');
  await pointerClick(contextButton);
  assert.equal(await effectiveInstructions(), untouched["reviewer-4"]["Effective seat instructions"]);
  assert.equal((await effectiveContext()).length, 5);
  await key("Escape",27);
  await openOption("#apply-profile");
  await wait('document.querySelector(".profile-heading h3")?.textContent === "Folded reviewer defaults"');
  await pointerClick("#profile-apply");
  await wait('!document.querySelector("#profile-dialog").open');
  await pointerClick('.seat[data-id="reviewer-4"]');
  await pointerClick(contextButton);
  assert.equal(await js('document.querySelector("#seat-context-summary").textContent'), "Using team defaults");
  await selectMode("#context-customization", "replace");
  await pointerClick(contextInput("source"));
  await selectMode("#instructions-customization", "replace");
  await type("#seat-instructions", "Inspect the original export.");
  assert.deepEqual(await effectiveContext(), ["Committed job files"]);
  assert.equal(await effectiveInstructions(), "Inspect the original export.");
  await pointerClick("#context-reset");
  await pointerClick("#instructions-reset");
  assert.deepEqual(await effectiveContext(), ["Dependency receipts and outputs"]);
  assert.equal(await effectiveInstructions(), reviewerInstructions);
  await pointerClick("#seat-context-apply");
  await pointerClick("#save");
  await wait('document.querySelector("#status").textContent === "Saved · revision 4"');
  await js(`(async () => {
    accept(await api("create", {title:"Pin the current reviewer defaults", profile:"Delivery"}));
    await refreshCatalog();
  })()`);
  await pointerClick('.seat[data-id="reviewer-4"]');
  await pointerClick(contextButton);
  const roleContext = await effectiveContext();
  const roleGuidance = await effectiveInstructions();
  assert.equal(await js('document.querySelector("#context-default-source").textContent'), "Reviewer role default");
  assert.equal(await js('document.querySelector("#instructions-default-source").textContent'), "Reviewer role default");
  await selectMode("#context-customization", "replace");
  for (const group of await js("catalog.seat_defaults.context.inputs")) await pointerClick(contextInput(group));
  await selectMode("#instructions-customization", "replace");
  await type("#seat-instructions", roleGuidance);
  assert.deepEqual(await effectiveContext(), roleContext);
  assert.equal(await effectiveInstructions(), roleGuidance);
  await pointerClick("#seat-context-apply");
  await pointerClick("#save");
  await wait('document.querySelector("#status").textContent === "Saved · revision 2"');
  await pointerClick("#templates");
  await type("#fields input", "Pinned reviewer defaults");
  await pointerClick("#confirm");
  await wait('!document.querySelector("#dialog").open');
  await openOption("#apply-profile");
  await wait('document.querySelector(".profile-heading h3")?.textContent === "Pinned reviewer defaults"');
  await pointerClick("#profile-apply");
  await wait('!document.querySelector("#profile-dialog").open');
  await pointerClick('.seat[data-id="reviewer-4"]');
  await pointerClick(contextButton);
  assert.equal(await js('document.querySelector("#seat-context-summary").textContent'), "Using team defaults");
  assert.equal(await js('document.querySelector("#context-default-source").textContent'), "Saved profile default");
  assert.equal(await js('document.querySelector("#instructions-default-source").textContent'), "Saved profile default");
  assert.deepEqual(await effectiveContext(), roleContext);
  assert.equal(await effectiveInstructions(), roleGuidance);
  await key("Escape",27);
  await openOption("#apply-profile");
  await wait('document.querySelector(".profile-heading h3")?.textContent === "Pinned reviewer defaults"');
  await pointerClick('.profile-card[data-profile="Delivery"]');
  await wait('document.querySelector(".profile-heading h3")?.textContent === "Delivery"');
  await pointerClick(".profile-comparison summary");
  assert.match(await js('document.querySelector(".profile-comparison").textContent'),
    /Context default sourceSaved profile default → Reviewer role defaultInstructions default sourceSaved profile default → Reviewer role default/);
  assert.equal(await js('document.querySelectorAll(".profile-comparison dt").length'), 2);
  await key("Escape",27);
  const planningAssignment = await js(`(async () => {
    const data = await api("create", {title:"Verify the filtered CSV export",
      criteria:"The exported member IDs match the selected rows.", profile:"Delivery"});
    const author = data.team.nodes.find(node => node.id === "worker-2");
    Object.assign(author, {name_mode:"custom", name:"Atlas", scope:"CSV export changes",
      instructions:"Check the changed paths against the delivery scope.", note:"Keep the audit outside the release directory.",
      context:{version:1, mode:"standard", inputs:["role_instructions", "written_scope", "source", "native_tool"]}});
    const reviewer = data.team.nodes.find(node => node.id === "reviewer-4");
    Object.assign(reviewer, {name_mode:"custom", name:"Vega", scope:"Check the committed CSV identities independently.",
      tools:["csv-rows@1.0.0"]});
    accept(await api("update", data)); await refreshCatalog();
    return draft.id;
  })()`);
  const setField = (label, value, event = "input") => js(`(() => {
    const control = [...document.querySelectorAll("#execution-editor label.field")]
      .find(node => node.firstChild.textContent === ${JSON.stringify(label)}).querySelector("input,select,textarea");
    control.value = ${JSON.stringify(value)};
    control.dispatchEvent(new Event(${JSON.stringify(event)}, {bubbles:true}));
  })()`);
  await click("#execution-open");
  await wait('document.querySelector("#execution-state").textContent === "No saved plan draft"');
  assert.match(await js('document.querySelector("#execution-guidance").textContent'), /Add a task or import/);
  assert.equal(await js('document.querySelector("#execution-preview").disabled'), true);
  assert.match(await js('document.querySelector("#execution-preview").title'), /Add a task or import/);
  assert.match(await js('document.querySelector("#execution-preview").getAttribute("aria-describedby")'), /execution-guidance/);
  await click("#execution-add");
  await setField("Task ID", "scope-check", "change");
  await setField("Task instruction", "Verify that the release only changed the approved export file.");
  await setField("Pinned tool version", "change-scope@1.0.0", "change");
  await wait('document.querySelector("#execution-job").textContent.includes("Base commit")');
  await setField("Base commit", baseline);
  await js('[...document.querySelectorAll(".execution-input-row button")].at(1).click()');
  await setField("Allowed paths (one per line)", "export.csv");
  await click("#execution-add");
  await setField("Task ID", "row-identities", "change");
  await setField("Owning seat", "reviewer-4", "change");
  await setField("Task instruction", "Compare the exact member identities in the committed export.");
  await setField("Pinned tool version", "csv-rows@1.0.0", "change");
  await wait('document.querySelector("#execution-job").textContent.includes("CSV path")');
  await click(".execution-input-row button");
  await setField("CSV path", "export.csv");
  await setField("Identity column", "member");
  await setField("Expected row IDs (one per line)", "m01\nm02\nm03");
  await click("#execution-review .execution-subhead button");
  await setField("Reviewer seat", "reviewer-4", "change");
  await click('.execution-criterion input[value="row-identities"]');
  await pointerClick("#execution-save");
  await wait('document.querySelector("#execution-state").textContent === "Plan draft · revision 1"');
  await wait('document.activeElement.id === "execution-preview"');
  assert.match(await js('document.querySelector("#status").textContent'), /revision 2/);
  await reload();
  await wait('document.querySelector("#subtitle")?.textContent === "Verify the filtered CSV export"');
  await click("#execution-open");
  await wait('document.querySelectorAll("#execution-jobs button[data-job]").length === 2');
  await click('[data-job="row-identities"]');
  await wait('document.querySelector("#execution-job").textContent.includes("Expected row IDs")');
  assert.equal(await js(`[...document.querySelectorAll("#execution-job textarea")].at(-1).value`), "m01\nm02\nm03");
  assert.equal(await js('document.querySelector(\'.execution-criterion input[value="row-identities"]\').checked'), true);
  await send("Emulation.setDeviceMetricsOverride", {width:390,height:915,deviceScaleFactor:1,mobile:false});
  await assertNoDocumentOverflow();
  await send("Emulation.clearDeviceMetricsOverride");
  if (output) {
    await send("Emulation.setDeviceMetricsOverride", {width:1440,height:1200,deviceScaleFactor:1,mobile:false});
    await js('document.querySelector("#execution-editor").scrollIntoView(); document.activeElement.blur()');
    await capture("plan-draft");
  }
  await click("#execution-preview");
  await wait('!document.querySelector("#execution-result").hidden');
  assert.match(await js('document.querySelector(".execution-handoff p").textContent'), /1 task blocks approval/);
  assert.equal(await js('document.querySelector(".execution-office").hidden'), true);
  await pointerClick(".execution-handoff button");
  const needsGrant = '#execution-readiness .readiness-job[data-job="scope-check"]';
  assert.equal(await js(`document.activeElement.matches(${literal(needsGrant + " h4")})`), true);
  assert.equal(await js("document.activeElement.textContent"), "scope-check · Atlas");
  await pointerClick(needsGrant + " > button");
  await wait(`!!document.querySelector(${literal(needsGrant + " .readiness-preview button")})`);
  await pointerClick(needsGrant + " .readiness-preview button");
  await wait('!document.querySelector(".execution-office").hidden');
  await pointerClick(".plan-readiness > button");
  await wait('document.activeElement.id === "execution-preview-heading"');
  assert.match(await js('document.querySelector(".execution-handoff p").textContent'), /All tasks are ready at preview/);
  const plan = JSON.parse(cli("plan", planningAssignment));
  assert.equal(plan.draft_revision, 1);
  assert.equal(Object.values(plan.readiness).every(item => item.ready), true);
  assert.equal(plan.plan.review.reviewer, "reviewer-4");
  assert.deepEqual(plan.plan.review.criteria[0].evidence, ["row-identities"]);
  assert.match(await js('document.querySelector("#execution-result").textContent'), new RegExp(plan.id));
  assert.match(await js('document.querySelector("#execution-result").textContent'), /Criterion observations.*row-identities/i);
  assert.match(await js('document.querySelector("#execution-result").textContent'), /Keep the audit outside the release directory/);
  if (output) {
    await js('document.querySelector("#execution-result").scrollIntoView(); document.activeElement.blur()');
    await capture("plan-preview");
  }
  await click('[data-job="scope-check"]');
  await click('#execution-job input[value="row-identities"]');
  await click("#execution-save");
  await wait('document.querySelector("#execution-state").textContent === "Plan draft · revision 2"');
  assert.deepEqual(JSON.parse(cli("plan", planningAssignment)).plan.jobs[0].needs, ["row-identities"]);
  const importedPlan = await js(`(async () => (await api("plan-draft", {assignment:draft.id})).draft.spec)()`);
  const specFile = path.join(project, "execution.json");
  await fs.writeFile(specFile, JSON.stringify(importedPlan));
  assert.equal(JSON.parse(cli("plan", planningAssignment, "--file", specFile)).id,
    JSON.parse(cli("plan", planningAssignment)).id);
  await js(`(async () => {
    const previous = draft;
    const data = await api("create", {title:"Import a checked plan", criteria:previous.criteria, profile:"Delivery"});
    data.team = previous.team;
    accept(await api("update", data)); await refreshCatalog();
  })()`);
  await click("#execution-open");
  await wait('document.querySelector("#execution-state").textContent === "No saved plan draft"');
  await click(".execution-import summary");
  const {root:dom} = await send("DOM.getDocument");
  const fileControl = await send("DOM.querySelector", {nodeId:dom.nodeId, selector:"#execution-import"});
  await send("DOM.setFileInputFiles", {nodeId:fileControl.nodeId, files:[specFile]});
  await wait('document.querySelector("#execution-message").textContent.includes("Specification imported")');
  await click("#execution-save");
  await wait('document.querySelector("#execution-state").textContent === "Plan draft · revision 1"');
  await click("#execution-preview");
  await wait('!document.querySelector("#execution-result").hidden');
  assert.match(await js('document.querySelector("#execution-result").textContent'), /Effective dependenciesrow-identities/);
  await click('#execution-job [data-job-dependencies] input[value="row-identities"]');
  await click('[data-job="row-identities"]');
  await setField("Pinned tool version", "removed-cli-options@1.0.0", "change");
  await setField("Tool inputs", "file", "change");
  await setField("Committed input file", "options.json");
  const gate = "[data-satisfaction-check]";
  await click(gate);
  await setField("Tool inputs", "inline", "change");
  assert.match(await js('document.querySelector("#execution-message").textContent'), /Cleared the satisfaction gate/);
  assert.equal(await js(`Boolean(document.querySelector(${JSON.stringify(gate)}))`), false);
  await setField("Tool inputs", "file", "change");
  assert.equal(await js(`document.querySelector(${JSON.stringify(gate)}).checked`), false);
  await setField("Committed input file", "options.json");
  await click(gate);
  await setField("Pinned tool version", "change-scope@1.0.0", "change");
  assert.match(await js('document.querySelector("#execution-message").textContent'), /Cleared the satisfaction gate/);
  assert.equal(await js(`Boolean(document.querySelector(${JSON.stringify(gate)}))`), false);
  await setField("Pinned tool version", "removed-cli-options@1.0.0", "change");
  assert.equal(await js(`document.querySelector(${JSON.stringify(gate)}).checked`), false);
  await click(gate);
  await click('[data-job="scope-check"]');
  await click('#execution-job [data-job-dependencies] input[value="row-identities"]');
  assert.match(await js('document.querySelector("#execution-message").textContent'), /Cleared the satisfaction gate/);
  await click('[data-job="row-identities"]');
  assert.equal(await js(`document.querySelector(${JSON.stringify(gate)}).disabled`), true);
  assert.equal(await js(`document.querySelector(${JSON.stringify(gate)}).checked`), false);
  assert.match(await js(`document.querySelector(${JSON.stringify(gate)}).closest("fieldset").textContent`),
    /is a prerequisite for another job/);
  await click('[data-job="scope-check"]');
  await click('.execution-criterion input[value="scope-check"]');
  await setField("Task type", "edit", "change");
  assert.match(await js('document.querySelector("#execution-message").textContent'), /Cleared the review references for scope-check/);
  assert.equal(await js('Boolean(document.querySelector(\'#execution-review input[value="scope-check"]\'))'), false);
  assert.equal(await js('document.querySelector("#execution-review .execution-subhead button").disabled'), true);
  assert.match(await js('document.querySelector("#execution-review").textContent'), /Live Office to inspect its patch/);
  await setField("Approved read paths (one per line)", "export.csv");
  await setField("Existing files to replace (one per line)", "export.csv");
  const additions = ["src/export_rows.py", "tests/test_export_rows.py"];
  await setField("New files to create (one per line)", additions.join("\n"));
  const editInstruction = "Add a helper and a test for all filtered rows. Preserve the export adapter behavior.";
  await setField("Task instruction", editInstruction);
  if (output) {
    await send("Emulation.setDeviceMetricsOverride", {width:1440,height:1100,deviceScaleFactor:1,mobile:false});
    await js('document.querySelector("#execution-editor").scrollIntoView(); document.activeElement.blur()');
    await capture("new-files-draft");
  }
  await send("Emulation.setDeviceMetricsOverride", {width:412,height:970,deviceScaleFactor:1,mobile:false});
  await assertNoDocumentOverflow();
  if (output) {
    await js('document.querySelector("#execution-job").scrollIntoView()');
    await capture("new-files-mobile");
    await send("Emulation.setDeviceMetricsOverride", {width:1440,height:1100,deviceScaleFactor:1,mobile:false});
  } else await send("Emulation.clearDeviceMetricsOverride");
  if (!output) await setField("Task instruction", "Use the existing column order. ".repeat(70) + editInstruction);
  await click(".execution-criterion button");
  await click("#execution-save");
  await wait('document.querySelector("#execution-state").textContent === "Plan draft · revision 2"');
  await click("#execution-preview");
  await wait('!document.querySelector("#execution-result").hidden');
  assert.match(await js('document.querySelector("#execution-result").textContent'), /Preserve the export adapter behavior/);
  assert.match(await js('document.querySelector("#execution-result").textContent'), /Order-only dependenciesrow-identities/);
  assert.doesNotMatch(await js('document.querySelector("#execution-result").textContent'), /Keep the audit outside the release directory/);
  assert.match(await js('document.querySelector("#execution-readiness").textContent'), /Effective task inputsAssignment intent/);
  for (const panel of ["#execution-result", "#execution-readiness"]) {
    const paths = await js(`(() => {
      const term = [...document.querySelectorAll(${JSON.stringify(panel + " dt")})]
        .find(node => node.textContent === "Approved new files");
      return term?.nextElementSibling.textContent;
    })()`);
    assert.equal(paths, additions.join("\n"));
  }
  if (output) {
    await js('document.querySelector("#execution-result").scrollIntoView(); document.activeElement.blur()');
    await capture("new-files-preview");
  }
  const transitioned = JSON.parse(cli("plan", await js("draft.id")));
  assert.match(await js('document.querySelector("#execution-result").textContent'), new RegExp(transitioned.id));
  assert.deepEqual(transitioned.plan.satisfaction, []);
  assert.equal(transitioned.plan.review, undefined);
  assert.deepEqual(transitioned.plan.jobs[0].needs, ["row-identities"]);
  assert.deepEqual(transitioned.plan.jobs[0].write_paths, ["export.csv"]);
  assert.deepEqual(transitioned.plan.jobs[0].new_paths, additions);
  await js(`(async () => {
    const saved = (await api("plan-draft", {assignment:draft.id})).draft;
    await api("plan-draft-save", {assignment:draft.id, revision:draft.revision, draft_revision:saved.revision,
      spec:{...saved.spec, satisfaction:["scope-check"]}});
  })()`);
  await click("#execution-reload");
  await wait('document.querySelector("#execution-state").textContent === "Plan draft · revision 3"');
  await click('[data-job="scope-check"]');
  assert.equal(await js(`Array.from(document.querySelectorAll("#execution-job label.field"))
    .find(label => label.firstChild.textContent === "New files to create (one per line)").querySelector("textarea").value`),
    additions.join("\n"));
  assert.equal(await js(`document.querySelector(${JSON.stringify(gate)}).checked`), true);
  await js(`document.querySelector(${JSON.stringify(gate)}).focus()`);
  await key(" ", 32);
  assert.equal(await js('document.activeElement.matches("#execution-job h3")'), true);
  assert.equal(await js(`Boolean(document.querySelector(${JSON.stringify(gate)}))`), false);
  await click("#execution-save");
  await wait('document.querySelector("#execution-state").textContent === "Plan draft · revision 4"');
  assert.deepEqual(JSON.parse(cli("plan", await js("draft.id"))).plan.satisfaction, []);
  await setField("Task type", "harness", "change");
  await pointerClick(".navigation-options summary");
  await pointerClick(".navigation-options button");
  await wait("document.querySelector('.navigation-options [role=status]').textContent.includes('SCIP')");
  await setField("Team navigation", "scip", "change");
  await setField("Task navigation", "", "change");
  await wait("document.querySelector('.navigation-options summary').textContent.includes('SCIP')");
  await js("document.querySelector('.navigation-options').scrollIntoView({block:'start'})");
  await capture("navigation-options");
  await send("Emulation.setDeviceMetricsOverride", {width:390,height:844,deviceScaleFactor:1,mobile:false});
  await assertNoDocumentOverflow();
  await js("document.querySelector('.navigation-options').scrollIntoView({block:'start'})");
  await capture("navigation-options-mobile");
  await send("Emulation.clearDeviceMetricsOverride");
  await setField("Task navigation", "intellij", "change");
  await setField("Navigation query", "callers", "change");
  assert.match(await js("document.querySelector('.navigation-options').textContent"), /Fully qualified method/);
  await setField("Task navigation", "", "change");
  await setField("Member navigation", "off", "change");
  assert.match(await js("document.querySelector('.navigation-options summary').textContent"), /Off/);
  await setField("Member navigation", "", "change");
  await setField("Team navigation", "off", "change");
  await click("#execution-save");
  await wait('document.querySelector("#execution-state").textContent === "Plan draft · revision 5"');
  const reportSpec = await js('(async () => (await api("plan-draft", {assignment:draft.id})).draft.spec.jobs[0])()');
  assert.equal(reportSpec.write_paths, undefined);
  assert.equal(reportSpec.new_paths, undefined);
  await js(`(async () => {
    const saved = (await api("plan-draft", {assignment:draft.id})).draft;
    await api("plan-draft-save", {assignment:draft.id, revision:draft.revision, draft_revision:saved.revision,
      spec:{...saved.spec, jobs:[...saved.spec.jobs, {id:"check-csv", kind:"tool", seat:"reviewer-4",
        tool:"project-check@1.0.0", input:{}, candidate:true, needs:["scope-check"], instruction:"Check the combined tree."}],
        review:{authors:["scope-check"], criteria:[{id:"rows", requested:draft.criteria,
          evidence:["scope-check","check-csv"]}]}}});
  })()`);
  await click("#execution-reload");
  await wait('document.querySelector("#execution-state").textContent === "Plan draft · revision 6"');
  await click('[data-job="scope-check"]');
  await setField("Task type", "edit", "change");
  assert.match(await js('document.querySelector("#execution-message").textContent'), /Cleared the review references for scope-check/);
  const author = '#execution-review > fieldset input[value="scope-check"]';
  assert.equal(await js(`document.querySelector(${JSON.stringify(author)}).checked`), false);
  assert.equal(await js('Boolean(document.querySelector(\'#execution-review .execution-criterion input[value="scope-check"]\'))'), false);
  await click(author);
  await click("#execution-save");
  await wait('document.querySelector("#execution-state").textContent === "Plan draft · revision 7"');
  const combinedCheckpoint = await js('(async () => (await api("plan-draft", {assignment:draft.id})).draft.spec.review)()');
  assert.deepEqual(combinedCheckpoint.authors, ["scope-check"]);
  assert.deepEqual(combinedCheckpoint.criteria[0].evidence, ["check-csv"]);
  // A valid Direct plan still needs credential and account checks at Start.
  await js(`(async () => {
    const draft = await api("create", {title:"Inspect matching export rows", profile:"Delivery", criteria:"Review row m02."});
    const worker = draft.team.nodes.find(node => node.id === "worker-2");
    worker.settings = {harness:"direct", provider:"openai", model:"fixture"};
    const saved = await api("update", draft);
    const job = {id:"find-row", kind:"harness", seat:worker.id, instruction:"Report matching rows",
      paths:["export.csv"], retrieval_query:"m02", direct:{max_calls:2,max_input_bytes:8192,max_output_tokens:64}};
    await api("plan-draft-save", {assignment:saved.id, revision:saved.revision, draft_revision:0, spec:{jobs:[job]}});
    accept(saved);
    await refreshCatalog();
  })()`);
  await click("#execution-open");
  await wait('document.querySelector("#execution-state").textContent === "Plan draft · revision 1"');
  await click("#execution-preview");
  await wait('document.querySelector(".readiness-job[data-job=find-row]")');
  const directFacts = (await previewFacts())["find-row"];
  assert.equal(directFacts["Targeted lexical query"], "m02");
  assert.equal(directFacts["Direct call limit"], "2 calls per attempt");
  assert.match(directFacts["Direct request limit"], /8.?192 bytes per request/);
  assert.equal(directFacts["Direct response limit"], "64 output tokens per call");
  const readinessText = await js('document.querySelector("#execution-readiness").textContent');
  assert.match(readinessText, /Checks pending/);
  assert.match(readinessText, /Direct local toolsNone/);
  assert.match(readinessText, /OpenAI API account · usage may incur charges/);
  assert.match(readinessText, /APOLLO_OPENAI_API_KEY · Presence unchecked/);
  assert.doesNotMatch(readinessText, /CLI version check|Sign-in route|Held/);
  assert.equal(await js('document.querySelector(".execution-office").hidden'), false);
  await js(`(async () => {
    const data = await api("create", {title:"Create a release checklist", criteria:"Add the new checklist.", profile:"Delivery"});
    data.team.nodes.find(node => node.id === "worker-2").context = {version:1, mode:"standard", inputs:[]};
    accept(await api("update", data)); await refreshCatalog();
  })()`);
  await click("#execution-open");
  await wait('document.querySelector("#execution-state").textContent === "No saved plan draft"');
  await click("#execution-add");
  await setField("Task type", "edit", "change");
  await setField("Task instruction", "Add the export release checklist at the approved destination.");
  await setField("Approved read paths (one per line)", "export.csv");
  await setField("New files to create (one per line)", "docs/release-checklist.md");
  assert.match(await js('document.querySelector("#execution-job").textContent'), /enter only new file destinations/);
  await click("#execution-save");
  await wait('document.querySelector("#execution-state").textContent === "Plan draft · revision 1"');
  await click("#execution-preview");
  await wait('!document.querySelector("#execution-result").hidden');
  for (const panel of ["#execution-result", "#execution-readiness"]) {
    const manifest = await js(`Object.fromEntries([...document.querySelectorAll(${literal(panel + ' dt')})]
      .map(term => [term.textContent, term.nextElementSibling.textContent]))`);
    assert.equal(manifest["Selected optional groups"], "None");
    assert.match(manifest["Effective task inputs"], /Edit protocol and approved destinations/);
    assert.doesNotMatch(manifest["Effective task inputs"], /Committed job files/);
    assert.equal(manifest["Approved new files"], "docs/release-checklist.md");
    assert.equal(manifest["Approved replacements"], undefined);
  }
  const claudeFacts = await js(`(() => {
    const panel = document.querySelector("#execution-readiness");
    const jobs = [{id:"claude-ready",seat:"worker-2"}, {id:"claude-held",seat:"worker-3"},
      {id:"claude-environment",seat:"worker-2"}, {id:"claude-unavailable",seat:"worker-3"}];
    const route = {name:"Claude Code", version:"2.1.328", cli_status:"verified", sign_in:"Anthropic Console API key",
      sign_in_status:"unverified", billing:"Anthropic API", live_inference:"unverified", profile:"claude-report-only"};
    ApolloReadiness.render(panel, {plan:{jobs}, readiness:{
      "claude-ready":{ready:true, route:{...route, status:"verified", credential_status:"present", credential_source:"saved-project"}},
      "claude-held":{ready:false, reason:"Save an Anthropic Console API key for this project or supply ANTHROPIC_API_KEY.",
        route:{...route, status:"unverified", credential_status:"missing"}},
      "claude-environment":{ready:true, route:{...route, status:"verified", credential_status:"present", credential_source:"runtime-environment"}},
      "claude-unavailable":{ready:false, route:{...route, status:"unverified", credential_status:"unavailable"}}}});
    return Object.fromEntries([...panel.querySelectorAll(".readiness-job")].map(card => [card.dataset.job,
      Object.fromEntries([...card.querySelectorAll("dt")].map(term => [term.textContent, term.nextElementSibling.textContent]))]));
  })()`);
  for (const state of Object.keys(claudeFacts)) {
    assert.equal(claudeFacts[state].Billing, "Anthropic API · usage may incur charges");
    assert.equal(claudeFacts[state]["Sign-in route"], "Anthropic Console API key · unverified");
    assert.equal(claudeFacts[state]["Live inference"], "unverified");
  }
  assert.equal(claudeFacts["claude-ready"]["API credential"], "Saved for this project · acceptance unverified");
  assert.equal(claudeFacts["claude-held"]["API credential"], "Anthropic API key missing");
  assert.equal(claudeFacts["claude-environment"]["API credential"], "Present in runtime environment · acceptance unverified");
  assert.equal(claudeFacts["claude-unavailable"]["API credential"], "Saved key status unavailable");
  if (output) {
    await send("Emulation.setDeviceMetricsOverride", {width:1440,height:1050,deviceScaleFactor:1,mobile:false});
    await js('document.querySelector("#execution-readiness").scrollIntoView(); document.activeElement.blur()');
    await capture("claude-readiness");
    await js(`(async () => {
      const data = await api("create", {title:"Release the filtered CSV export", criteria:"Export all 33 filtered rows, preserve column order, and attach independent review evidence.", profile:"Delivery"});
      data.team.defaults = {harness:"codex", provider:"openai", model:"gpt-5.4", reasoning:"medium"};
      data.team.role_defaults = {reviewer:{reasoning:"high"}};
      const cast = [
        ["Mira", "Coordinate the export and hold the review gate", []],
        ["Atlas", "Normalize the source records", []],
        ["Rook", "Validate the 33-row export", ["worker-2"]],
        ["Vega", "Review the exported rows and columns", ["worker-2", "worker-3"]]
      ];
      for (const [index, node] of data.team.nodes.entries()) {
        const [name, scope, needs] = cast[index];
        Object.assign(node, {name_mode:"custom", name, scope, needs});
      }
      const reviewer = data.team.nodes.find(node => node.role === "reviewer");
      reviewer.settings = {model:"gpt-5.5"};
      reviewer.tools = [catalog.tools[0].ref];
      accept(await api("update", data));
      await refreshCatalog();
      say("");
      await api("save-profile", {id:draft.id, revision:draft.revision, name:"Export delivery"});
      profileChoice = "Export delivery";
      window.scrollTo(0,0);
    })()`);
    await pointerClick('.seat[data-id="worker-3"]');
    await js("window.scrollTo(0,0)");
    await send("Input.dispatchMouseEvent", {type:"mouseMoved",x:1,y:1});
    assert.equal(await js('document.querySelector("#seat-label code").textContent'), "worker-3");
    assert.equal(await js('document.querySelector("#seat-picker").value'), "worker-3");
    assert.deepEqual(await js('Array.from(document.querySelectorAll(".seat-inputs label"), label => label.textContent)'), ["Mira","Atlas"]);
    if (await js("document.querySelector('#setup-more').getAttribute('aria-expanded') === 'true'")) await pointerClick("#setup-more");
    await js("window.scrollTo(0,0)");
    await capture("team-builder");
    await pointerClick('.seat[data-id="reviewer-4"]');
    await pointerClick(contextButton);
    await selectMode("#context-customization", "replace");
    await pointerClick(contextInput("assignment_note"));
    await selectMode("#instructions-customization", "add");
    await type("#seat-instructions", "Compare the exported member IDs in order and cite the matching check receipt.");
    await pointerClick("#seat-context-apply");
    await pointerClick("#save");
    await wait('document.querySelector("#status").textContent.includes("revision 3")');
    await pointerClick(contextButton);
    await js("document.activeElement.blur()");
    await capture("seat-context");
    await key("Escape",27);
    await pointerClick('.seat[data-id="worker-3"]');
    await openOption("#apply-profile");
    await wait("document.querySelector('.profile-heading h3')?.textContent === 'Export delivery'");
    await capture("profile-library");
    await key("Escape",27);
    await pointerClick("#hierarchy-view");
    await js("window.scrollTo(0,0)");
    await capture("team-hierarchy");
    await pointerClick("#crew-view");
    await send("Emulation.setDeviceMetricsOverride", {width:412,height:1030,deviceScaleFactor:1,mobile:false});
    await js("document.activeElement.blur(); window.scrollTo(0,0)");
    await capture("team-builder-mobile");
    await pointerClick('.seat[data-id="worker-3"]');
    await js('document.querySelector("#seat-inspector").scrollIntoView({block:"center"})');
    await capture("team-builder-seat-mobile");
    await send("Emulation.setDeviceMetricsOverride", {width:1440,height:1050,deviceScaleFactor:1,mobile:false});
    await openOption("#project-setup");
    await wait("!document.querySelector('#project-grid').hidden");
    await pointerClick('#setup-options input[value="claude"]');
    await pointerClick("#setup-preview");
    await wait("!document.querySelector('#setup-apply').disabled");
    await js("window.scrollTo(0,0)");
    await capture("project-setup");
  }
  const projectScreenshots = process.env.PROJECT_SCREENSHOT_DIR;
  const switcher = "#project-picker";
  const choice = "#project-choices button";
  await click("#team-setup");
  if (projectScreenshots) {
    await send("Emulation.setDeviceMetricsOverride", {width:1280,height:900,deviceScaleFactor:1,mobile:false});
    await js("window.scrollTo(0, 0)");
    await pointerClick(switcher);
    await capture("project-picker", projectScreenshots);
    await send("Emulation.setDeviceMetricsOverride", {width:412,height:860,deviceScaleFactor:1,mobile:false});
    await capture("project-picker-mobile", projectScreenshots);
    await send("Emulation.clearDeviceMetricsOverride");
    await click("#project-close");
  }

  const openProject = async () => {
    await js(`document.querySelector(${literal(switcher)}).focus()`);
    await key("Enter", 13);
    await wait("document.querySelector('#project-dialog').open");
    assert.equal(await js(`document.activeElement.matches(${literal(choice)})`), true);
  };
  await openProject();
  assert.equal(await js("document.activeElement.textContent"), "Catalog indexing");
  await key("Escape", 27);
  await wait("document.activeElement.id === 'project-picker'");
  await send("Emulation.setDeviceMetricsOverride", {width:390,height:820,deviceScaleFactor:1,mobile:false});
  await openProject();
  await assertNoDocumentOverflow();
  await key("Escape", 27);
  await send("Emulation.clearDeviceMetricsOverride");

  const gitOther = (...args) => execFileSync("git",
    ["-c","user.name=Apollo Fixture","-c","user.email=fixture@example.invalid",...args],
    {cwd:otherProject,env,timeout:10000});
  await fs.writeFile(path.join(otherProject, "index.csv"), "id\na01\na02\n");
  gitOther("init", "-q", "--template=");
  gitOther("add", "index.csv");
  gitOther("commit", "-qm", "Catalog fixture");

  async function seedRun(title, source, column, expected) {
    return js(`(async () => {
      const saved = await api("create", {title:${literal(title)}, criteria:"Check recorded identifiers.", profile:"Checks only"});
      accept(saved);
      await refreshCatalog();
      const where = {assignment:saved.id, revision:saved.revision};
      const {commit} = await api("plan-draft", {assignment:saved.id});
      await api("plan-draft-save", {...where, draft_revision:0,
        spec:{jobs:[{id:"check-identifiers", kind:"tool", seat:"local-check", tool:"csv-rows@1.0.0",
          instruction:"Check committed row identifiers.",
          input:{commit, path:${literal(source)}, column:${literal(column)}, expected:${literal(expected)}}}]}});
      const preview = await api("runs-plan", where);
      const run = await api("runs-approve", {...where, digest:preview.id});
      return {assignment:saved.id, run:run.id};
    })()`);
  }
  const billing = await seedRun("Verify invoice export", "export.csv", "member", ["m01","m02","m03"]);
  const {targetId} = await send("Target.createTarget", {url:"about:blank", background:true});
  const {sessionId} = await send("Target.attachToTarget", {targetId,flatten:true});
  await send("Runtime.enable", {}, sessionId);
  await send("Page.navigate", {url}, sessionId);
  await until(() => js("document.querySelector('#subtitle')?.textContent === 'Verify invoice export'", sessionId),
    "the original project in a second tab");

  await js(`document.querySelector("#brief").open = true;
    document.querySelector("#title").value = "Verify saved invoice export";
    document.querySelector("#title").dispatchEvent(new Event("input"))`);
  await pointerClick("#execution-open");
  assert.match(await js("document.querySelector('#execution-state').textContent"), /Save the assignment/);
  await pointerClick("#execution-team-save");
  assert.equal(await js("document.activeElement.id"), "save");
  await pointerClick("#execution-back");
  assert.equal(await js("document.activeElement.id"), "execution-open");
  await key("Enter", 13);
  assert.equal(await js("document.activeElement.id"), "execution-heading");
  await openProject();
  await key("Enter", 13);
  assert.match(await js("document.querySelector('#project-message').textContent"), /Save or reload/);
  assert.equal(await js("document.querySelector('#title').value"), "Verify saved invoice export");
  await key("Escape", 27);
  await pointerClick("#execution-team-save");
  await key("Enter", 13);
  await wait("document.querySelector('#status').textContent === 'Saved · revision 2' && !document.querySelector('#editor').inert");
  assert.equal(await js("document.activeElement.id"), "execution-heading");
  await wait("Boolean(document.querySelector('#execution-job textarea')) && !document.querySelector('#execution-fields').inert");
  await setField("Task instruction", "Check the revised invoice export without changing the approved run.");
  await openProject();
  await key("Enter", 13);
  assert.match(await js("document.querySelector('#project-message').textContent"), /Save or reload/);
  await key("Escape", 27);
  await click("#execution-save");
  await wait("document.querySelector('#execution-state').textContent === 'Plan draft · revision 2'");

  // Keep a real write pending until the picker has rejected the switch.
  await js(`(() => {
    const fetchRequest = window.fetch;
    window.fetch = (url, options) => {
      if (url !== "/api/create") return fetchRequest(url, options);
      window.fetch = fetchRequest;
      return new Promise(resolve => {
        window.releaseAssignment = () => resolve(fetchRequest(url, options));
      });
    };
    window.pendingAssignment = api("create", {title:"Review invoice rounding"});
  })()`);
  await wait("typeof window.releaseAssignment === 'function'");
  await openProject();
  await key("Enter", 13);
  assert.match(await js("document.querySelector('#project-message').textContent"), /Wait for the current request/);
  await key("Escape", 27);
  await js("window.releaseAssignment(); window.pendingAssignment");

  await openProject();
  await key("Enter", 13);
  await wait("document.querySelector('#project-name')?.textContent === 'Catalog indexing' && !document.querySelector('#empty').hidden");
  await openOption("#provider-setup");
  await wait('!document.querySelector("#provider-content").hidden');
  assert.match(await js(providerText), /Saving a project key requires Windows.*qualified runtime can use ANTHROPIC_API_KEY/);
  assert.equal(await js('document.querySelector("#provider-content").querySelectorAll("button").length'), 0);
  await pointerClick("#team-setup");
  const indexing = await seedRun("Verify catalog index", "index.csv", "id", ["a01","a02"]);
  assert.equal(await js(`api("get", {id:${literal(billing.assignment)}}).then(() => "unexpected", error => error.message)`),
    "Unknown assignment");
  assert.equal(await js("document.querySelector('#project-name').textContent", sessionId), "Billing exports");
  assert.match(await js(`api("update", {...draft, title:"Stale tab update"}).then(() => "unexpected", error => error.message)`, sessionId),
    /changed/);
  assert.deepEqual(JSON.parse(cliAt(otherProject, "assignment", "list")), [{id:indexing.assignment, title:"Verify catalog index"}]);

  await click("#execution-open");
  await wait("!document.querySelector('#execution-preview').disabled");
  await click("#execution-preview");
  await wait("document.querySelector('.execution-office')?.textContent.includes('Open Live Office')");
  assert.equal(await js('new URL(document.querySelector(".execution-office").href).searchParams.get("assignment")'),
    indexing.assignment);
  assert.equal(await js('new URL(document.querySelector(".execution-office").href).searchParams.get("assignment_revision")'), "1");
  await pointerClick(".execution-office");
  await wait(`document.querySelector('#plan-dialog')?.open && document.querySelector('#assignment-select').value === ${literal(indexing.assignment)}`);
  assert.equal(await js("document.querySelector('#plan-result').childElementCount"), 0);
  await key("Escape", 27);
  await wait(`document.querySelector('#run-select')?.value === ${literal(indexing.run)}`);
  assert.equal(await js("document.querySelector('#project-name').textContent"), "Catalog indexing");
  assert.deepEqual(await js("Array.from(document.querySelector('#run-select').options, option => option.value)"), [indexing.run]);

  await js(`(() => {
    const fetchRequest = window.fetch;
    window.fetch = (url, options) => {
      if (url !== "/api/runs-status") return fetchRequest(url, options);
      window.statusPollPending = true;
      return new Promise((_resolve, reject) => options.signal.addEventListener("abort", () => {
        sessionStorage.setItem("project-picker-poll-aborted", "true");
        reject(options.signal.reason);
      }, {once:true}));
    };
  })()`);
  await wait("window.statusPollPending === true");
  await openProject();
  await key("Enter", 13);
  await wait(`document.querySelector('#run-select')?.value === ${literal(billing.run)}`);
  assert.deepEqual(await js("Array.from(document.querySelector('#run-select').options, option => option.value)"), [billing.run]);
  assert.equal(await js("sessionStorage.getItem('project-picker-poll-aborted')"), "true");
  await pointerClick('nav a[href^="/?project="]');
  await wait("document.querySelector('#subtitle')?.textContent === 'Verify saved invoice export'");
  assert.equal(await js("document.querySelector('#tickets').options[0].textContent"), "Review invoice rounding");
  assert.equal(await js("document.querySelector('#tickets').value"), billing.assignment);
  assert.equal(await js("location.hash"), "");

  const largeSpec = path.join(fixture, "large-plan.json");
  await fs.writeFile(largeSpec, JSON.stringify({jobs:Array.from({length:500}, (_, index) => ({
    id:"catalog-check-" + (index + 1), seat:"local-check", kind:"tool", instruction:"Verify the committed rows",
    tool:"csv-rows@1.0.0", input_file:"criteria.json",
  }))}));
  await js(`(async () => {
    accept(await api("create", {title:"Review large plan", profile:"Checks only"}));
    await refreshCatalog();
  })()`);
  await click("#execution-open");
  await wait("!document.querySelector('#execution-add').disabled");
  await click(".execution-import summary");
  const {root:largeDOM} = await send("DOM.getDocument");
  const largeFile = await send("DOM.querySelector", {nodeId:largeDOM.nodeId, selector:"#execution-import"});
  await send("DOM.setFileInputFiles", {nodeId:largeFile.nodeId, files:[largeSpec]});
  await wait('document.querySelector("#execution-message").textContent.includes("Specification imported")');
  assert.equal(await js("document.querySelectorAll('#execution-jobs button').length"), 500);
  assert.equal(await js("document.querySelector('#execution-add').disabled"), true);
  assert.match(await js("document.querySelector('#execution-limit').innerText"), /Remove a task/);
  await setField("Find task", "catalog-check-500");
  assert.equal(await js("document.querySelectorAll('#execution-jobs button').length"), 1);
  await click('[data-job="catalog-check-500"]');
  assert.equal(await js("document.querySelector('[data-job=\"catalog-check-500\"]').getAttribute('aria-pressed')"), "true");
  await click("#execution-save");
  await wait('document.querySelector("#execution-state").textContent === "Plan draft · revision 1"');
  await click("#execution-reload");
  await wait("!document.querySelector('#execution-reload').disabled && document.querySelectorAll('#execution-jobs button').length === 1");
  assert.equal(await js("document.querySelector('[data-job=\"catalog-check-500\"]').getAttribute('aria-pressed')"), "true");
  // Exercise the actual published first-run sample and its fill action.
  const samplePath = "examples/check-only/members.csv";
  await fs.mkdir(path.dirname(path.join(project, samplePath)), {recursive:true});
  await fs.copyFile(path.join(path.dirname(script), samplePath), path.join(project, samplePath));
  git("add", "--", samplePath); git("commit", "-qm", "Commit public first-check sample");
  await pointerClick("#guided-new");
  await js("document.querySelector('#first-title').focus(); document.querySelector('#first-title').select()");
  await send("Input.insertText",{text:"Review the release"});
  await key("Enter",13);
  await wait("!document.querySelector('#guided-goal').hidden && !document.querySelector('#guided-create').disabled");
  assert.equal(await js("document.querySelector('#guided-title').value"),"Review the release");
  await js("document.querySelector('#guided-outcome').focus()");
  await typeInitial("r");
  assert.equal(await js("document.querySelector('#guided-outcome').value"), "patch");
  assert.equal(await js("document.querySelector('#guided-profile').value"), "Graph / Focused solo");
  await pointerClick("#guided-team-label");
  assert.equal(await js("document.querySelector('#guided-team').open"),true);
  assert.deepEqual(await js("(" + layoutIssues.toString() + ")()"), []);
  await selectMode("#guided-mode", "quick");
  // Leave the select between searches so the next key starts a new
  // type-ahead sequence. End does not select the last option on macOS.
  await js("document.querySelector('#guided-profile').focus()");
  assert.equal(await js("document.activeElement.id"), "guided-profile");
  assert.equal(await js("document.querySelector('#guided-profile').value"), "Graph / Focused solo");
  await selectMode("#guided-mode", "custom");
  assert.equal(await js("Array.from(document.querySelector('#guided-profile').options).some(option => option.value === 'Delivery')"), true);
  await pointerClick("#guided-team-label");
  await js(`(() => {
    const set = (id,value) => {
      const field = document.getElementById(id); field.value=value;
      field.dispatchEvent(new Event("change",{bubbles:true}));
    };
    set("guided-mode","quick"); set("guided-outcome","check");
  })()`);
  await wait("!document.querySelector('#guided-check').hidden");
  assert.equal(await js("document.querySelector('#guided-profile').value"), "Checks only");
  await js("document.querySelector('#guided-example').focus()");
  await key("Enter", 13);
  assert.equal(await js("document.querySelector('#guided-path').value"), samplePath);
  assert.equal(await js("document.querySelector('#guided-column').value"), "id");
  assert.equal(await js("document.querySelector('#guided-expected').value"), "m01\nm02\nm03");
  assert.equal(await js("document.querySelector('#guided-title').value"), "Check the member export");
  assert.match(await js("document.querySelector('#guided-profile-summary').textContent"), /Local check.*No agents required/);
  assert.equal(await js("document.querySelector('#guided-team').open"),false);
  await capture("guided-details");
  await send("Emulation.setDeviceMetricsOverride", {width:390,height:844,deviceScaleFactor:1,mobile:false});
  await assertNoDocumentOverflow();
  await capture("guided-details-mobile");
  assert.equal(await js("document.querySelector('#guided-title').getBoundingClientRect().top < innerHeight/2"), true);
  assert.equal(await js("document.querySelector('#guided-team').open"), false);
  assert.equal(await js("document.querySelector('#guided-create').getBoundingClientRect().bottom <= innerHeight"),true);
  await pointerClick("#guided-cancel");
  await pointerClick("#guided-first");
  await wait("document.querySelector('#guided-draft').textContent.includes('restored')");
  assert.equal(await js("document.querySelector('#guided-path').value"), samplePath);
  await send("Emulation.clearDeviceMetricsOverride");
  await pointerClick("#guided-create");
  await wait("document.querySelector('#subtitle')?.textContent === 'Check the member export' && !document.querySelector('#execution-preview').disabled");
  assert.match(await js("document.querySelector('#guided-steps [aria-current=step]').textContent"), /Team & work/);
  const guidedAssignment = await js("document.querySelector('#tickets').value");
  assert.equal(await js("document.querySelector('#execution-fields').getClientRects().length"),0);
  assert.equal(await js("document.querySelector('#canvas').getClientRects().length"),0);
  await capture("guided-plan");
  await send("Emulation.setDeviceMetricsOverride", {width:390,height:844,deviceScaleFactor:1,mobile:false});
  await assertNoDocumentOverflow();
  await capture("guided-plan-mobile");
  // Check unbroken project and file names without changing the underlying draft.
  await send("Emulation.setDeviceMetricsOverride", {width:305,height:844,deviceScaleFactor:1,mobile:false});
  const longLabelIssues = await js(`(() => {
    const targets = ["project-name","subtitle","execution-state"].map(id => document.getElementById(id));
    const labels = targets.map(node => node.textContent);
    targets.forEach(node => node.textContent = "LongIdentifier".repeat(9));
    try {
      const issues = (${layoutIssues.toString()})();
      for (const node of targets) {
        if (!node.clientWidth || node.scrollWidth > node.clientWidth + 1 || node.scrollHeight > node.clientHeight + 1)
          issues.push(node.id + " clips its label");
      }
      return issues;
    } finally { targets.forEach((node, i) => node.textContent = labels[i]); }
  })()`);
  assert.deepEqual(longLabelIssues, []);
  await send("Emulation.clearDeviceMetricsOverride");
  await pointerClick("#plan-options");
  assert.ok(await js("document.querySelector('#execution-fields').getClientRects().length"));
  await pointerClick("#plan-options");
  await pointerClick("#execution-back");
  await pointerClick("#architecture-view");
  await wait("document.querySelector('#canvas').dataset.view === 'architecture'");
  // Reopen without the previous tab's navigation markers, but keep project authority.
  await js(`sessionStorage.removeItem(ApolloProjects.key('builder-assignment')); sessionStorage.removeItem(ApolloProjects.key('guided:'+${literal(guidedAssignment)}));`);
  await reload();
  await wait("!document.querySelector('#guided-resume').hidden && document.querySelector('#tickets').value === "+literal(guidedAssignment));
  await pointerClick("#guided-resume");
  await wait("document.querySelector('#architecture-view').getAttribute('aria-pressed') === 'true'");
  await wait("!document.querySelector('#execution-preview').disabled && !document.querySelector('#guided-steps').hidden");
  await pointerClick("#execution-back");
  await pointerClick("#work-view");
  await wait("document.querySelector('#work-dependencies').textContent.includes('check-1')");
  await pointerClick("#execution-open");
  await pointerClick("#task-label");
  await wait("!document.querySelector('#task-panel').inert && !document.querySelector('#task-actions').hidden");
  await pointerClick("#task-apply");
  await wait("document.querySelector('#task-label').textContent.includes('local-check')");
  const ownerTask = await js("document.querySelector('#task-choices').value");
  assert.match(ownerTask, /^task-[a-f0-9]{32}$/);
  await wait("!document.querySelector('#task-panel').inert && document.querySelector('#agent-picker').options.length > 0");
  // Preserve the selected schedule on refresh, including a failed status request.
  const slot = "a".repeat(64);
  await js(`(() => {
    const original = window.fetch;
    window.stopScheduleFixture = () => { window.fetch = original; };
    window.fetch = (url, options) => {
      if (url === "/api/tasks-list" && window.splitTaskPages) {
        const later = JSON.parse(options.body).after !== 0;
        const task = {id:later ? ${literal(ownerTask)} : "task-" + "b".repeat(32),
          title:later ? "Selected task" : "Newer task", agent:"local-check", state:"active"};
        return Promise.resolve(new Response(JSON.stringify({tasks:[task], next_after:later ? null : 1})));
      }
      if (url === "/api/tasks-status" && window.failTaskRefresh) {
        return Promise.resolve(new Response(JSON.stringify({error:"Task unavailable"}), {status:400}));
      }
      if (url !== "/api/tasks-schedule") return original(url, options);
      const item = {id:${literal(slot)}, local_due:"2026-07-01T14:30", state:"approval-needed"};
      return Promise.resolve(new Response(JSON.stringify({occurrences:window.expireSlot ? [] : [item]})));
    };
  })()`);
  const refreshTask = async () => {
    await pointerClick("#task-refresh");
    await wait("!document.querySelector('#task-panel').inert");
  };
  const selection = "ApolloTasks.selection(" + literal(guidedAssignment) + ")";
  const occurrence = "ApolloTasks.occurrence(" + literal(guidedAssignment) + ")";
  const previewBlocked = () => js(`(() => { try { ${occurrence}; return false; } catch { return true; } })()`);
  await refreshTask();
  await js(`(() => {
    const picker = document.querySelector("#task-occurrence");
    picker.value = ${literal(slot)};
    picker.dispatchEvent(new Event("change"));
  })()`);
  await refreshTask();
  assert.equal(await js(occurrence), slot);
  // A selected task outside the first page is already shown while more results load.
  await js("window.splitTaskPages = true");
  await refreshTask();
  await pointerClick("#task-more");
  await wait("!document.querySelector('#task-panel').inert && document.querySelector('#task-more').hidden");
  assert.equal(await js(`[...document.querySelector("#task-choices").options].filter(o => o.value === ${literal(ownerTask)}).length`), 1);
  assert.equal(await js(selection), ownerTask);
  assert.equal(await js(occurrence), slot);
  await js("window.splitTaskPages = false");
  await js("window.failTaskRefresh = true");
  await refreshTask();
  await wait("document.querySelector('#task-feedback').textContent.includes('Task unavailable')");
  assert.equal(await previewBlocked(), true);
  await js("window.failTaskRefresh = false");
  await refreshTask();
  assert.equal(await js(selection), ownerTask);
  assert.equal(await js(occurrence), slot);
  await js("window.expireSlot = true");
  await refreshTask();
  assert.equal(await previewBlocked(), true);
  await js(`(() => {
    window.stopScheduleFixture();
    const picker = document.querySelector("#task-occurrence");
    picker.value = "";
    picker.dispatchEvent(new Event("change"));
  })()`);
  assert.equal(await js(selection), ownerTask);
  assert.equal(await js(occurrence), null);
  await pointerClick("#agent-panel summary");
  await js("document.querySelector('#agent-alias').value = 'Local reviewer'");
  await pointerClick("#agent-apply");
  await wait("document.querySelector('#agent-picker').textContent.includes('Local reviewer')");
  for (const operation of ["pause","resume"]) {
    await js(`(() => { const picker = document.querySelector("#agent-action");
      picker.value = ` + literal(operation) + `; picker.dispatchEvent(new Event("change")); })()`);
    await pointerClick("#agent-apply");
    await wait("!document.querySelector('#task-panel').inert && document.querySelector('#agent-picker').selectedOptions[0].textContent.endsWith(" +
      literal(operation === "pause" ? "paused" : "active") + ")");
  }
  await pointerClick("#task-label");
  await pointerClick("#execution-preview");
  await wait("document.querySelector('.execution-office')?.textContent.includes('Review plan in Live Office')");
  assert.equal(await js('new URL(document.querySelector(".execution-office").href).searchParams.get("draft_revision")'),"1");
  assert.equal(await js('new URL(document.querySelector(".execution-office").href).searchParams.get("task")'), ownerTask);
  assert.equal(await js("document.querySelector('#execution-fields').getClientRects().length"),0);
  await pointerClick("#guided-edit-tasks");
  await wait("document.querySelector('#team-page').dataset.journey === '2'");
  await pointerClick("#guided-steps button:first-child");
  await wait("document.querySelector('#team-page').dataset.journey === '1'");
  assert.equal(await js("document.querySelector('#execution-editor').getClientRects().length"),0);
  await pointerClick("#guided-steps button:nth-child(2)");
  await wait("document.querySelector('#team-page').dataset.journey === '2'");
  await pointerClick("#execution-preview");
  await wait("document.querySelector('#team-page').dataset.journey === '3'");
  assert.match(await js('document.querySelector(".plan-access").textContent'), /1 listed input file(?!s)/);
  await capture("guided-review");
  await pointerClick(".execution-office");
  await wait("document.querySelector('#plan-dialog')?.open && document.querySelector('#plan-result').textContent.includes('Frozen plan preview')");
  assert.equal(await js("document.querySelector('#assignment-select').value"), guidedAssignment);
  await pointerClick("#plan-result button.primary");
  await wait("document.querySelector('#run-state')?.textContent === 'Approved'");
  await wait("document.querySelector('[data-control=start]')?.getAttribute('aria-disabled') === 'false'");
  await pointerClick('[data-control="start"]');
  await wait("document.querySelector('#inspect-dialog')?.open");
  await pointerClick("#dialog-body button.primary");
  await wait("document.querySelector('#run-state')?.textContent === 'Completed'");
  // Open the actual verified receipt from the current run activity.
  const receiptButton = '#inspector .activity-row button[data-focus-key*="receipt"]';
  await wait(`!!document.querySelector(${literal(receiptButton)})`);
  await pointerClick("#recent-activity > summary");
  await pointerClick(receiptButton);
  await wait("document.querySelector('#dialog-title')?.textContent === 'Tool receipt' && !!document.querySelector('#dialog-body pre')");
  const receipt = JSON.parse(await js("document.querySelector('#dialog-body pre').textContent"));
  assert.deepEqual(receipt.observed, ["m01","m02","m03"]);
  assert.deepEqual(receipt.missing, []);
  assert.deepEqual(receipt.unexpected, []);
  assert.deepEqual(receipt.duplicates, []);
  await capture("guided-check-receipt");
  await key("Escape", 27);
  await wait("!document.querySelector('#inspect-dialog').open");
  await pointerClick("#view-dependencies");
  await wait("document.querySelector('#office-dependencies').textContent.includes('check-1')");
  assert.match(await js("document.querySelector('#office-dependencies').textContent"), /Passed/);
  await capture("guided-check-completed");
  // Independent typed architecture: no implicit root, no-drag channel authoring, exact save/reload.
  await send("Page.navigate", {url});
  await wait("document.querySelector('#editor')?.hidden === false && !document.querySelector('.assignment-bar').inert");
  await openOption("#new");
  await type("#fields input", "Typed graph fixture");
  await js("document.querySelector('#fields select').value='Checks only'");
  await click("#confirm");
  await wait("!document.querySelector('#dialog').open && document.querySelector('#title').value === 'Typed graph fixture'");
  await pointerClick("#architecture-view");
  const graphButton = text => js(`Array.from(document.querySelectorAll('.graph-editor button')).find(b=>b.textContent===${literal(text)}).click()`);
  await graphButton("Enable typed architecture");
  await wait("!!document.querySelector('.graph-editor svg') && !document.querySelector('#editor').inert");
  for (let n=0;n<2;n++) {
    await click("#add-seat summary");
    await click('#palette button[aria-label="Add Worker"]');
  }
  await wait("document.querySelectorAll('.graph-endpoints button').length===2");
  const graphBefore = await js("JSON.stringify(draft.team)");
  const visibleOrder = "Array.from(document.querySelectorAll('.graph-editor svg g[data-endpoint]'), g=>g.dataset.endpoint)";
  const originalOrder = await js(visibleOrder);
  await graphButton("Move later");
  assert.deepEqual(await js(visibleOrder),[...originalOrder].reverse());
  await graphButton("Auto-arrange");
  assert.deepEqual(await js(visibleOrder),originalOrder);
  await js(`(() => {
    const nodes=document.querySelectorAll('.graph-editor svg g[data-endpoint]');
    nodes[1].dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}));
    nodes[0].dispatchEvent(new MouseEvent('click',{bubbles:true}));
  })()`);
  assert.equal(await js("document.querySelector('[data-graph-source]').value"), originalOrder[1]);
  assert.equal(await js("JSON.stringify(draft.team)"),graphBefore);
  await click(".graph-endpoints button");
  await wait("!!document.querySelector('[data-role-jobs]')");
  await js("document.querySelector('[data-role-jobs]').value='2';document.querySelector('[data-role-attempts]').value='1'");
  await graphButton("Set custom role");
  await wait("draft.team.nodes.some(n=>n.custom_role?.max_jobs===2) && !document.querySelector('#editor').inert");
  await js(`(() => {
    const controls=Array.from(document.querySelectorAll('.graph-panel label.field'));
    const control=label=>controls.find(e=>e.firstChild.textContent===label).querySelector('select');
    const source=control('Source'),target=control('Target');
    source.value=source.options[1].value;target.value=target.options[2].value;
    control('Channel type').value='exchange';
  })()`);
  await graphButton("Add connection");
  await wait("document.querySelectorAll('.graph-connections li').length===2 && !document.querySelector('#editor').inert");
  await graphButton("Undo graph edit");
  await wait("document.querySelectorAll('.graph-connections li').length===0 && !document.querySelector('#editor').inert");
  await graphButton("Redo graph edit");
  await wait("document.querySelectorAll('.graph-connections li').length===2 && !document.querySelector('#editor').inert");
  await click("#save");
  await wait("document.querySelector('#status').textContent.includes('revision 2') && !document.querySelector('#editor').inert");
  await openOption("#reload");
  await wait("!document.querySelector('#editor').inert && document.querySelectorAll('.graph-connections li').length===2");
  assert.equal(await js("draft.team.nodes.every(n=>n.parent===null)"),true);
  assert.equal(await js("draft.team.nodes.find(n=>n.custom_role?.max_jobs===2).custom_role.max_attempts_per_job"),1);
  assert.deepEqual(await js("draft.team.architecture.edges.map(e=>e.kind)"),["request","reply"]);
  await capture("typed-architecture");
  const pinned = await js(`(async()=>{
    const name="Two-way review";
    await api("save-profile",{id:draft.id,revision:draft.revision,name});
    return (await api("profile-pin",{name})).id;
  })()`);
  await openOption("#apply-profile");
  await wait("document.querySelector('#profile-dialog').open");
  await click("#configuration-library summary");
  await wait("document.querySelector('[data-compose-profile]') && !document.querySelector('#configuration-content').inert");
  const compositionButton = text => js(`Array.from(document.querySelectorAll('#configuration-content button')).find(b=>b.textContent===${literal(text)}).click()`);
  await js(`(() => {
    const select=document.querySelector('[data-compose-profile]');
    select.closest("details").open=true;
    select.value=${literal(pinned)};select.dispatchEvent(new Event("change"));
  })()`);
  await compositionButton("Add population");
  await compositionButton("Add population");
  assert.equal(await js("document.querySelector('[data-compose-ids]').value"),pinned+"\n"+pinned);
  await compositionButton("Preview population composition");
  await wait("document.querySelector('#configuration-content').textContent.includes('4 seats · 2 independent populations')");
  await js("document.querySelector('[data-compose-ids]').dispatchEvent(new Event('input'))");
  assert.equal(await js("document.querySelector('#configuration-content').textContent.includes('Pin exact composition')"),false);
  await compositionButton("Preview population composition");
  await wait("document.querySelector('#configuration-content').textContent.includes('Pin exact composition')");
  await compositionButton("Pin exact composition");
  await wait("document.querySelector('#version-message').textContent.includes('Pinned independent')");
  await click("#profile-close");
  await wait("!document.querySelector('#profile-dialog').open");
  await js(`document.querySelector('[data-graph-query]').value=draft.team.nodes[0].id`);
  await graphButton("Filter diagram");
  assert.equal(await js("document.querySelectorAll('.graph-endpoints button').length"),1);
  assert.equal(await js("document.querySelectorAll('.graph-connections li').length"),2);
  assert.match(await js("document.querySelector('.graph-editor').textContent"),/2 relationships outside this diagram/);
  await js(`document.querySelector('[data-graph-query]').value=''`);
  await graphButton("Filter diagram");
  // No account or inference: render the exact new inputs, persist and reopen the draft.
  const exchange = await js("draft.team.architecture.edges.find(e=>e.kind==='request')");
  const quorumFile = path.join(fixture, "quorum-plan.json");
  const report = (id, seat, extra={}) => ({id,seat,kind:"harness",instruction:"Fixture "+id,paths:[],...extra});
  await fs.writeFile(quorumFile, JSON.stringify({jobs:[report("requester",exchange.source,{max_requests:1}),
    report("responder",exchange.target,{needs:["requester"],disclose:["requester"],routes:{requester:{kind:"request"}},request_gate:"requester",request_payload:"addressed"}),
    ...["audit1","audit2"].map(id => report(id,exchange.target,{needs:["continuation"],disclose:[],
      adaptive_gate:{kind:"investigate",source:"continuation",events:["attempt-passed"]}})),
    report("continuation",exchange.source,{needs:["requester","responder"],disclose:["responder"],routes:{responder:{kind:"reply",request:"requester"}},quorum:{members:["responder"],minimum:1,timeout_seconds:15,reply_format:"status-v1",selection:"reported-available"}})],
    series:{jobs:["audit2","audit1"],max_activations:1,stop_on_repeat:true,cooldown_stages:1,milestones:["scope","check"]},
    exchange:{requester:"requester",continuation:"continuation",rounds:2,kinds:["clarify"],wait:"all-requested",
      limits:{responder:{question_bytes:70,reply_text_bytes:120}}, selection:"rule-order",rules:[{when:"initial",member:"responder",kind:"clarify",message:"Find the original"},
        {when:"unknown",from_member:"responder",member:"responder",kind:"clarify",message:"Check the source"}]},
    preservation:{jobs:["requester"],max_captures:1,fallback:"settlement",minimum_prompt_bytes:128},
    work_contract:{participation:"minimum",max_native_parallel:1,max_native_activations:7,claim_before:"2099-01-01T00:00:00Z",required_jobs:["requester","continuation"],max_activations:7,max_attempts_per_job:1}}));
  await click("#execution-open");
  await wait("!document.querySelector('#execution-add').disabled");
  await click(".execution-import summary");
  const {root:quorumDOM}=await send("DOM.getDocument");
  const quorumInput=await send("DOM.querySelector",{nodeId:quorumDOM.nodeId,selector:"#execution-import"});
  await send("DOM.setFileInputFiles",{nodeId:quorumInput.nodeId,files:[quorumFile]});
  await wait('document.querySelector("#execution-message").textContent.includes("Specification imported")');
  const planField = label => `Array.from(document.querySelectorAll('label.field')).find(e=>e.firstChild?.textContent===${literal(label)})?.querySelector('input,select')?.value`;
  await click('[data-job="responder"]');
  assert.equal(await js(planField("Request-gated report slot")),"requester");
  await click('[data-job="continuation"]');
  assert.equal(await js(planField("Optional result quorum")),"on");
  assert.equal(await js(planField("Minimum passing reports")),"1");
  const requiredReply = '[data-required-available] input[value="responder"]';
  assert.equal(await js(`document.querySelector(${literal(requiredReply)}).checked`), false);
  await pointerClick(requiredReply);
  assert.equal(await js(`document.querySelector(${literal(requiredReply)}).checked`), true);
  await click("#execution-save");
  await wait('document.querySelector("#execution-state").textContent === "Plan draft · revision 1"');
  await click("#execution-reload");
  await wait("!document.querySelector('#execution-reload').disabled");
  await click('[data-job="responder"]');
  assert.equal(await js(planField("Request-gated report slot")),"requester");
  await click('[data-job="continuation"]');
  assert.equal(await js(planField("Optional result quorum")),"on");
  assert.equal(await js(planField("Minimum passing reports")),"1");
  assert.equal(await js(`document.querySelector(${literal(requiredReply)}).checked`), true);
  await click('[data-job="requester"]');
  assert.equal(await js(planField("Maximum requests this round (optional)")), "1");
  assert.equal(await js("document.querySelector('[data-claim-before]').value"), "2099-01-01T00:00:00Z");
  assert.equal(await js(planField("Typed request rounds")), "2");
  assert.equal(await js("document.querySelector('[data-capture-threshold]').value"), "128");
  assert.equal(await js(planField("Question selection")), "rule-order");
  assert.equal(await js(planField("Question bytes for responder")), "70");
  assert.equal(await js(planField("Reply text bytes for responder")), "120");
  assert.equal(await js(planField("Prior respondent")), "responder");
  assert.equal(await js("document.querySelector('[data-milestones]').value"), "scope\ncheck");
  assert.equal(await js("document.querySelectorAll('[data-exchange] textarea')[1].value"), "Check the source");
  assert.equal(await js(planField("Maximum stages that may start")), "1");
  assert.equal(await js("document.querySelector('[data-series] input[type=checkbox]').checked"), true);
  assert.equal(await js("document.querySelector('[data-series] [aria-live]').textContent"), "audit2 → audit1");
  assert.equal(await js(planField("Concurrent native jobs (optional)")), "1");
  assert.equal(await js("document.querySelector('[data-preservation] input[value=requester]').checked"), true);
  // Research opens against the same explicitly exposed project set. A source
  // registry write is not execution and does not require a native account.
  const labUrl = new URL(url); labUrl.pathname = "/research";
  await send("Page.navigate", {url:labUrl.href});
  await wait('document.querySelector("#lab-status")?.textContent.includes("Registry ready")');
  await capture("research-start");
  await pointerClick("#lab-view-tools");
  await js('document.querySelector("#replay-study").open = true; document.querySelector("#replay-compare").click()');
  await wait('document.querySelector("#replay-outcome").textContent.includes("Both kept")');
  await js('document.querySelector("#replay-study").open = false');
  assert.equal(await js('document.querySelector("#experiment-start").disabled'),true);
  assert.equal(await js('document.querySelector("#optimization-approve").disabled'),true);
  await pointerClick("#strategy-panel > summary");
  await pointerClick("#optimization-controls > summary");
  await pointerClick("#optimization-run");
  await wait('document.querySelector("#optimization-result")?.textContent.includes("static")');
  assert.equal(await js('document.querySelector("#experiment-start").disabled'),true);
  await pointerClick("#lab-view-results");
  // An old inspection response must not replace a newer selected experiment.
  await js(`(() => {
    const select=document.querySelector('#experiment-select');
    select.add(new Option('Old fixture','stale-a'));select.add(new Option('New fixture','stale-b'));
    select.value='stale-a';select.dispatchEvent(new Event('change'));
    window.savedResearchRequest=ApolloProjects.request;
    ApolloProjects.request=(action,args)=>action==='research-inspect' ? new Promise(resolve=>window.finishOldInspection=resolve) : window.savedResearchRequest(action,args);
    document.querySelector('#experiment-inspect').click();
  })()`);
  await wait("typeof window.finishOldInspection==='function'");
  await js(`(() => {
    const select=document.querySelector('#experiment-select');select.value='stale-b';select.dispatchEvent(new Event('change'));
    window.finishOldInspection({ok:true,data:{id:'stale-a'}});
  })()`);
  await wait("!document.querySelector('#lab').hasAttribute('aria-busy')");
  assert.equal(await js("document.querySelector('#experiment-start').disabled"),true);
  assert.equal(await js("document.querySelector('#experiment-select').value"),'stale-b');
  await js(`ApolloProjects.request=window.savedResearchRequest; const select=document.querySelector('#experiment-select');for(const option of [...select.options])if(option.value.startsWith('stale-'))option.remove();select.dispatchEvent(new Event('change'));`);
  for (const width of [375,305]) {
    await send("Emulation.setDeviceMetricsOverride", {width,height:844,deviceScaleFactor:1,mobile:false});
    await assertNoDocumentOverflow();
  }
  await send("Target.closeTarget", {targetId});
  assert.deepEqual(errors, []);
  const closeBrowser = send("Browser.close").catch(error => {
    if (ws.readyState === WebSocket.OPEN) throw error;
  });
  await Promise.all([bounded(closingBrowser, "browser shutdown"), closeBrowser]);
} catch (error) {
  testError = error;
} finally {
  ws?.close();
  const cleanup = await Promise.allSettled([
    Promise.resolve().then(async () => {
      if (!running(chromium)) return;
      await Promise.race([closingBrowser, delay(750)]);
      await stop(chromium, closingBrowser, "browser exit");
    }),
    Promise.resolve().then(() => {
      if (running(server)) return stop(server, once(server, "exit"), "server exit");
    }),
  ]);
  const errors = cleanup.filter(result => result.status === "rejected").map(result => result.reason);
  if (!errors.length) {
    try {
      if (path.dirname(await fs.realpath(fixture)) === temp && path.basename(fixture).startsWith("team-builder-browser-"))
        await fs.rm(fixture, {recursive:true, force:true, maxRetries:8, retryDelay:150});
    } catch (error) {
      errors.push(error);
    }
  }
  if (testError) errors.unshift(testError);
  if (errors.length > 1) throw new AggregateError(errors, "Browser checks and cleanup reported errors");
  if (errors.length) throw errors[0];
}
console.log("PASS setup, provider access, Crew Portrait, seat context, plan drafts, and project switching with two prepared Git projects and isolated tabs");
