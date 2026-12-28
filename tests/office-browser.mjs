// Run with Node 24+, Python and BROWSER_BIN set to a local Chromium browser.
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
const root = fileURLToPath(new URL("../", import.meta.url));
const temp = await fs.realpath(os.tmpdir());
const fixture = await fs.mkdtemp(path.join(temp, "apollo-office-browser-"));
const project = path.join(fixture, "Export studio");
const second = path.join(fixture, "Release studio");
const account = path.join(fixture, "account");
const worker = path.join(fixture, "worker.py");
const codexExecutable = path.join(fixture, "codex-metadata-fixture.exe");
const publicDocument = path.join(fixture, "public-issue.json");
const release = path.join(fixture, "release-check");
const diagnosticRelease = path.join(fixture, "release-diagnostics");
const profile = path.join(fixture, "browser-profile");
const home = path.join(fixture, "home");
const env = fixtureEnvironment(home);
const python = process.env.PYTHON_BIN || "python";
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
const literal = value => JSON.stringify(value);
const captured = process.env.OFFICE_SCREENSHOTS;
let server, chromium, socket, testError;

async function bounded(promise, label, ms = 15000) {
  let timer;
  try {
    return await Promise.race([promise, new Promise((_, reject) => {
      timer = setTimeout(() => reject(Error("Timed out waiting for " + label)), ms);
    })]);
  } finally {
    clearTimeout(timer);
  }
}

async function until(check, label) {
  const deadline = Date.now() + 18000;
  while (Date.now() < deadline) {
    const value = await check();
    if (value) return value;
    await pause(70);
  }
  throw Error("Timed out waiting for " + label);
}

async function stop(child, label) {
  if (!child || child.pid === undefined || child.exitCode !== null || child.signalCode !== null) return;
  const exited = once(child, "exit");
  child.kill();
  await bounded(exited, label + " shutdown", 12000);
}

try {
  await fs.mkdir(project);
  await fs.mkdir(second);
  await fs.mkdir(home);
  await fs.writeFile(codexExecutable, "Synthetic compatibility fixture");
  if (captured) await fs.mkdir(captured, {recursive: true});
  const exec = (binary, args) => execFileSync(binary, args,
    {cwd: project, env, encoding: "utf8", timeout: 10000, windowsHide: true}).trim();
  const cli = (...args) => execFileSync(python, fixtureCliArgs(root, account, args),
    {cwd: project, env, timeout: 15000, windowsHide: true});
  const appendTraceRecords = (run, kind, count = 1) => exec(python, ["-I", "-B", "-c", `
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from run_engine import journal
root, run, kind, count = sys.argv[2:]
with journal.connection(journal.location(Path(root)), write=True) as db:
    for _ in range(int(count)):
        journal.event(db, run, kind, action="start")
`, root, project, run, kind, String(count)]);
  const git = (...args) => exec("git", ["-c", "user.name=Apollo Test", "-c", "core.autocrlf=false",
    "-c", "user.email=test@example.invalid", ...args]);
  cli("prepare", "--select", "workspace", "--apply");
  cli("prepare", "--project", second, "--select", "workspace", "--apply");
  git("init", "-q", "--template=");
  const expected = Array.from({length: 33}, (_, index) => "m" + String(index + 1).padStart(2, "0"));
  const csv = "id,name\n" + expected.map(id => id + ",member " + id).join("\n") + "\n";
  const exportPath = "exports/filtered.csv";
  await fs.mkdir(path.join(project, "exports"));
  await fs.writeFile(path.join(project, exportPath), csv.split("\n").slice(0, 26).join("\n") + "\n");
  await fs.writeFile(path.join(project, "delivery-check.py"),
    "from pathlib import Path\nimport json, sys\n" +
    "ids = [line.split(',')[0] for line in (Path(sys.argv[1]) / 'exports/filtered.csv').read_text().splitlines()[1:]]\n" +
    "assert ids == [f'm{i:02}' for i in range(1, 34)]\nprint(json.dumps({'count': len(ids)}))\n");
  await fs.writeFile(path.join(project, "members.csv"), csv);
  await fs.writeFile(path.join(project, "check-input.json"), JSON.stringify({before: ["--export"], after: ["--export"]}));
  await fs.writeFile(path.join(project, "candidate.txt"),
    "Export verification\n33 committed member IDs.\n<span data-untrusted>Display as text.</span>\n");
  const scopePaths = ["app/(portal)/members.csv", "app/(portal)/teams.csv"];
  await fs.mkdir(path.join(project, "app", "(portal)"), {recursive: true});
  for (const name of scopePaths) await fs.writeFile(path.join(project, name), csv);
  git("add", "members.csv", "check-input.json", "candidate.txt", exportPath, "delivery-check.py", ...scopePaths);
  git("commit", "-qm", "Disposable browser fixture");
  const head = git("rev-parse", "HEAD");

  const profileFixture = `from run_engine import claude, integration
from tests.codex_fixture import fixture_overrides
codex_fixture = fixture_overrides(Path(${literal(codexExecutable)}).resolve())
# Bind the synthetic POSIX Claude route to stable fixture metadata during
# preview, approval and the worker. Match the in-memory invocation below.
# There is no executable on this route, so its revision is empty.
original_profile = integration.native_profile
def fixture_profile(kind):
    if kind == "claude" and sys.platform != "win32":
        return dict(profile="fixture", version=claude.VERSION, provider="anthropic", executable_revision="")
    return original_profile(kind)
integration.native_profile = fixture_profile`;
  const bootstrap = `import sys
from pathlib import Path
sys.path.insert(0, ${literal(root)})
from run_engine import adapters, process, registration
${profileFixture}
from issue_intake import sources
from team_builder import app, run_launch
registration.account_state_dir = lambda: Path(${literal(account)})
adapters.probe_adapter = lambda kind, **options: adapters._readiness(kind, reason="Native preflight is disabled in this fixture")
process.available = lambda: True
run_launch.WORKER = Path(${literal(worker)})
def public_fixture(repository, number):
    assert (repository, number) == ("example/public-fixture", "27")
    return sources.github_issue(sources.read_file(Path(${literal(publicDocument)})))
sources.public_github = public_fixture
app.serve(Path(${literal(project)}), 0, False, included=(Path(${literal(second)}),))`;
  await fs.writeFile(worker, `import json, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, ${literal(root)})
from run_engine import adapters, process, registration, scheduler
${profileFixture}
from team_builder.run_launch import work
registration.account_state_dir = lambda: Path(${literal(account)})
real_tool = scheduler.run_tool
def wait_at_check(project, plan, run, job, attempt, **options):
    end = time.monotonic() + 30
    while job["id"] == "validate-export" and not Path(${literal(release)}).exists() and time.monotonic() < end:
        time.sleep(.03)
    return real_tool(project, plan, run, job, attempt, **options)
scheduler.run_tool = wait_at_check
adapters.probe_adapter = lambda kind, **options: adapters._readiness(kind, reason="Native preflight is disabled in this fixture")
real_probe = adapters.probe_seat
claude_costs = {"claude-sonnet-4-6": b"0.01", "claude-zero-fixture-1": b"0", "claude-small-fixture-1": b"1.25e-10"}
fixture_models = {"gpt-apollo-diagnostics", "gpt-apollo-delivery", "gpt-apollo-preflight"} | set(claude_costs)
def probe_fixture(seat, **options):
    requested = adapters._requested_settings(seat)
    if requested["model"] in fixture_models:
        return dict(ready=True, harness=requested["harness"])
    return real_probe(seat, **options)
def prepare_fixture(seat, *, cwd, prompt, **options):
    requested = adapters._requested_settings(seat)
    if requested["model"] not in fixture_models:
        raise adapters.AdapterUnavailable("Native execution is disabled outside the declared fixture models")
    if requested["model"] == "gpt-apollo-preflight":
        raise adapters.AdapterUnavailable("Fixture permission profile is unavailable")
    kind = requested["harness"]
    operation = "edit" if options.get("job_kind") == "edit" else "report"
    compatibility = (adapters.codex_expected_profile(operation, adapters.codex_executable_revision())
                     if kind == "codex" else None)
    return adapters.AdapterInvocation(kind, [], cwd, {claude.CREDENTIAL: "office-trace-canary"}, kind == "claude",
                                      prompt, requested, {"harness": kind},
                                      claude.VERSION if kind == "claude" else adapters.CODEX_VERSION, "fixture",
                                      compatibility=compatibility)
def execute_fixture(invocation, *, started, stdout, **options):
    if invocation.requested.get("model") not in fixture_models:
        raise AssertionError("Unexpected native execution in Office fixture")
    assert started()
    if invocation.requested["model"] == "gpt-apollo-delivery":
        options["output"].write_text(json.dumps({"changes": [
            {"path": ${literal(exportPath)}, "content": ${literal(csv.replace("member m33", "membre café m33"))}}
        ]}), encoding="utf-8")
        return "passed", None
    end = time.monotonic() + 30
    while not Path(${literal(diagnosticRelease)}).exists() and time.monotonic() < end:
        time.sleep(.03)
    if invocation.kind == "claude":
        stream = Path(${literal(path.join(root, "tests", "fixtures", "claude-report.jsonl"))}).read_bytes()
        model = invocation.requested["model"]
        stdout(stream.replace(b"fixture-session", b"office-trace-canary").replace(b"claude-sonnet-4-6", model.encode())
               .replace(b'"total_cost_usd":0.01', b'"total_cost_usd":' + claude_costs[model]))
        return "passed", None
    for event in ({"type": "thread.started", "thread_id": "office-trace-canary"}, {"type": "turn.started"},
                  {"type": "turn.failed", "error": {"message": "unexpected status 429 Too Many Requests: office-trace-canary"}}):
        stdout((json.dumps(event) + "\\n").encode())
    return "failed", "Harness exited with code 1"
# The synthetic 429 is followed by a simulated provider reset. Keep the
# failed attempt and handoff, and explicitly clear its exact recorded hold.
from run_engine import usage_limits
finish_usage = usage_limits.finish_native
def settle_fixture(db, run, attempt, state, result):
    finish_usage(db, run, attempt, state, result)
    if state == "failed":
        hold = usage_limits._holds(db, int(time.time())).get("native/codex")
        if hold and hold["reason"] == "rate-limit":
            usage_limits.release_hold(db, "native/codex", hold["version"])
usage_limits.finish_native = settle_fixture
process.available = lambda: True
def observe_fixture(argv, *, cwd, env, timeout, started, **options):
    assert started()
    result = subprocess.run(argv, cwd=cwd, env=env, timeout=timeout, capture_output=True, stdin=subprocess.DEVNULL)
    return dict(state="exit", exit_status=result.returncode, output_bytes=len(result.stdout) + len(result.stderr),
                stdout=result.stdout.decode("utf-8"), stderr=result.stderr.decode("utf-8"))
process.observe = observe_fixture
adapters.probe_seat, adapters.prepare_adapter, process.execute = probe_fixture, prepare_fixture, execute_fixture
# The worker only handles the synthetic models above. Exercise the POSIX
# policy check without modifying the host, native settings or credentials.
integration.claude_posix_opt_in = lambda: True
project, run, revision = sys.argv[1:]
sys.exit(work(Path(project), run, revision))
`);
  server = spawn(python, ["-I", "-B", "-X", "utf8", "-c", bootstrap], {cwd: project, env, windowsHide: true, stdio: ["ignore", "pipe", "inherit"]});
  const address = await waitForFixtureUrl(server);
  const url = new URL(address);
  const office = url.origin + "/office" + url.search + url.hash;
  async function response(action, body = {}, projectId = url.searchParams.get("project")) {
    try {
      const timeout = ["runs-plan", "runs-approve", "runs-prepare-job"].includes(action) ? 120000 : 12000;
      const reply = await fetch(url.origin + "/api/" + action, {method: "POST",
        headers: {"Content-Type": "application/json", "X-Builder-Token": url.hash.slice(1),
          "X-Builder-Project": projectId},
        body: JSON.stringify(body), signal: AbortSignal.timeout(timeout)});
      return [reply.status, await reply.json()];
    } catch (error) {
      throw Error("Fixture API " + action + " failed", {cause: error});
    }
  }
  async function api(action, body = {}, projectId) {
    const [status, result] = await response(action, body, projectId);
    assert.equal(status, 200, result.error);
    return result;
  }
  const runApi = (action, body) => api("runs-" + action, body);
  const launched = startBrowser(browser, profile, url, "1460,1040");
  chromium = launched.child;
  socket = await launched.ready;
  const pending = new Map();
  const errors = [];
  const requests = [];
  let next = 1;
  socket.addEventListener("message", event => {
    const message = JSON.parse(event.data);
    if (message.id && pending.has(message.id)) {
      const {resolve, reject} = pending.get(message.id);
      pending.delete(message.id);
      if (message.error) reject(Error(message.error.message));
      else resolve(message.result);
    }
    if (message.method === "Runtime.exceptionThrown") errors.push(message.params.exceptionDetails.exception?.description);
    if (message.method === "Log.entryAdded" && message.params.entry.source === "security") errors.push(message.params.entry.text);
    if (message.method === "Network.requestWillBeSent") requests.push(message.params.request.url);
  });
  socket.addEventListener("close", () => {
    for (const {reject} of pending.values()) reject(Error("Edge debugging connection closed"));
    pending.clear();
  });
  const send = (method, params = {}) => bounded(new Promise((resolve, reject) => {
    const id = next++;
    pending.set(id, {resolve, reject});
    socket.send(JSON.stringify({id, method, params}));
  }), method);
  async function js(expression) {
    const response = await send("Runtime.evaluate", {expression, returnByValue: true});
    if (response.exceptionDetails) throw Error(response.exceptionDetails.exception?.description || expression);
    return response.result.value;
  }
  const find = selector => "document.querySelector(" + literal(selector) + ")";
  const text = selector => find(selector) + "?.textContent";
  const wait = (expression, label = expression) => until(() => js(expression), label);
  const click = selector => js(find(selector) + ".click()");
  async function reveal(selector) {
    await wait(find(selector) + "?.getClientRects().length > 0");
    if (!await js(find(selector) + ".open")) await click(selector + " > summary");
    await wait(find(selector) + ".open");
  }
  async function noControlOverflow(selector) {
    assert.deepEqual(await js(`(() => {
      const panel = ${find(selector)}, bounds = panel.getBoundingClientRect();
      return [...panel.querySelectorAll('button,select,textarea,input,summary')].filter(control => {
        if (!control.getClientRects().length) return false;
        const rect = control.getBoundingClientRect();
        return rect.left < bounds.left - 1 || rect.right > bounds.right + 1 ||
          control.scrollWidth > control.clientWidth + 2 && !['SELECT','TEXTAREA','INPUT'].includes(control.tagName);
      }).map(control => control.id || control.textContent);
    })()`), [], selector + " controls fit");
  }
  const focus = selector => js(find(selector) + ".focus()");
  const value = (selector, item) => js(`(() => {
    const el = ${find(selector)};
    el.value = ${literal(item)};
    el.dispatchEvent(new Event("input", {bubbles:true}));
  })()`);
  async function key(key, code) {
    await send("Input.dispatchKeyEvent", {type: "keyDown", key, code: key,
      text: key === "Enter" ? "\r" : "", windowsVirtualKeyCode: code});
    await send("Input.dispatchKeyEvent", {type: "keyUp", key, code: key, windowsVirtualKeyCode: code});
  }
  async function closeReview() {
    // Native focus restoration can precede the Office close handler. Wait
    // for both before moving focus to the next control.
    await js(`(() => {
      const dialog = document.querySelector("#inspect-dialog[open]");
      window.reviewClosed = false;
      dialog.addEventListener("close", () => { window.reviewClosed = true; }, {once:true});
    })()`);
    await key("Escape", 27);
    await wait("window.reviewClosed && document.activeElement.dataset.focusKey === 'review'");
    await js("delete window.reviewClosed");
  }
  const navigate = destination => send("Page.navigate", {url: destination});
  function setupPlanLink(id, revision) {
    const linked = new URL("/office" + url.search, url);
    linked.searchParams.set("assignment", id);
    linked.searchParams.set("assignment_revision", revision);
    return linked.href;
  }
  async function capture(name) {
    if (!captured) return;
    if (/^(guided-goal|guided-review|project-check-preview|plan-preview|team-builder|apollo-cast-office-|office-review)/.test(name)) {
      const issues = await js("(" + layoutIssues.toString() + ")()");
      assert.deepEqual(issues, [], "Check layout at " + name + ": " + issues.join(", "));
    }
    const {data} = await send("Page.captureScreenshot", {format: "png", captureBeyondViewport: false});
    await fs.writeFile(path.join(captured, name + ".png"), Buffer.from(data, "base64"));
  }
  async function control(action) {
    await click(action);
    await wait("document.querySelector('#inspect-dialog').open");
    await click("#dialog-body button.primary");
    await wait("!document.querySelector('#inspect-dialog').open");
  }
  async function holdReply(action, nextPageOf = null, group = "runs") {
    await js(`(() => {
      const original = window.fetch;
      const reply = window.officeTestReply = {};
      const gate = new Promise(resolve => { reply.release = resolve; });
      window.fetch = async (...args) => {
        if (args[0] !== ${literal("/api/" + group + "-" + action)}) return original(...args);
        if (${literal(nextPageOf)} !== null) {
          const {id, after} = JSON.parse(args[1].body);
          if (id !== ${literal(nextPageOf)} || !after) return original(...args);
        }
        window.fetch = original;
        reply.signal = args[1].signal;
        const response = await original(...args);
        const value = await response.json();
        response.json = async () => {
          reply.consumed = true;
          return value;
        };
        reply.paused = true;
        await gate;
        return response;
      };
    })()`);
  }
  const replyPaused = () => wait("window.officeTestReply.paused");
  async function releaseReply() {
    await js("window.officeTestReply.release()");
    await wait("window.officeTestReply.consumed");
  }
  const detailText = name => js(`Array.from(document.querySelectorAll('#dialog-body dt')).find(dt =>
    dt.textContent === ${literal(name)})?.nextElementSibling.textContent`);
  const traceMetric = name => js(`Array.from(document.querySelectorAll('#run-trace dt')).find(dt =>
    dt.textContent === ${literal(name)})?.nextElementSibling.firstChild?.textContent`);
  const traceCoverage = name => js(`Array.from(document.querySelectorAll('#run-trace dt')).find(dt =>
    dt.textContent === ${literal(name)})?.nextElementSibling.querySelector('small')?.textContent`);

  await Promise.all(["Page.enable", "Runtime.enable", "Network.enable", "Log.enable"].map(method => send(method)));
  await send("Emulation.setDeviceMetricsOverride", {width: 1440, height: 1080, deviceScaleFactor: 1, mobile: false});
  await navigate(office);
  await wait(text("#empty-title") + " === 'Set up your first assignment.'");
  await capture("apollo-cast-office-empty");
  await click("#delegation-open");
  await wait(text("#dialog-title") + " === 'Delegation inbox'");
  await wait("document.querySelector('#dialog-body').textContent.includes('No grants on this page.')");
  await click("#inspect-dialog .dialog-close");
  await wait("!document.querySelector('#inspect-dialog').open && document.activeElement.id === 'delegation-open'");
  const scopeTicket = await api("create", {title: "Verify the source scope", profile: "Delivery"});
  scopeTicket.team.nodes.find(seat => seat.id === "worker-2").tools = ["csv-rows@1.0.0"];
  const scopeReviewer = scopeTicket.team.nodes.find(seat => seat.role === "reviewer");
  const extraReview = "Cite the observed count and any verification gaps.";
  scopeReviewer.context_override = {mode: "replace", inputs: []};
  scopeReviewer.instructions_override = {mode: "add", text: extraReview};
  const savedScope = await api("update", scopeTicket);
  await click("#empty-refresh");
  await wait(text("#empty-title") + " === 'The office is ready to plan.'");
  await click("#empty-plan");
  const scopeJob = {id: "scope", seat: "coordinator-1", kind: "tool",
    instruction: "Verify the committed member manifest scope.", tool: "change-scope@1.0.0",
    input: {base: head, head, allowed: scopePaths}};
  const unusualPath = "app/(portal)/separator\nreports\t2026.csv";
  const escapedScope = [...scopePaths, "app/(portal)/separator\\nreports\\t2026.csv"].join("\n");
  await reveal("#plan-custom");
  await value("#plan-spec", JSON.stringify({jobs: [{...scopeJob, input: {...scopeJob.input,
    allowed: [...scopePaths, unusualPath]}}]}));
  await click("#plan-preview");
  await wait(text(".readiness-state") + " === 'Held'");
  assert.equal(await js(text(".readiness-job dd.readiness-paths")), escapedScope);
  await click(".readiness-job > button");
  await wait(text(".readiness-preview h5") + " === 'Grant preview'");
  assert.equal(await js(text(".readiness-preview dd.readiness-paths")), escapedScope);
  await reveal("#plan-custom");
  await value("#plan-spec", JSON.stringify({jobs: [
    scopeJob,
    {id: "check-members", seat: "worker-2", kind: "tool", instruction: "Check committed member IDs.",
      needs: ["scope"], tool: "csv-rows@1.0.0", input: {commit: head, path: "members.csv", column: "id", expected}},
  ]}));
  await click("#plan-preview");
  await wait(text(".readiness-state") + " === 'Held'");
  assert.equal(await js(find("#plan-result button.primary") + ".disabled"), true);
  const readinessScope = await js(text('[data-job="scope"] .readiness-facts'));
  assert.ok(scopePaths.every(name => readinessScope.includes(name)));
  const prerequisite = text('[data-job="check-members"] .readiness-dependencies');
  assert.ok((await js(prerequisite)).includes("scope · blocked"));
  await click(".readiness-job > button");
  await wait(text(".readiness-preview h5") + " === 'Grant preview'");
  const grant = await js(text(".readiness-preview"));
  assert.ok(scopePaths.every(name => grant.includes(name)) && grant.includes("change-scope@1.0.0") && grant.includes(head));
  assert.equal((await runApi("list")).runs.length, 0);
  await js(find(".readiness-job") + ".scrollIntoView({block:'start'})");
  await capture("apollo-cast-job-grant-preview");
  await click(".readiness-preview button");
  await wait(text(".readiness-notice") + "?.startsWith('Grant applied.')");
  await wait(text(".readiness-state") + " === 'Ready at preview'");
  assert.equal(await js(find("#plan-result button.primary") + ".disabled"), false);
  assert.ok((await js(prerequisite)).includes("scope · awaiting receipt"));
  await click(".readiness-job > button");
  await wait(text(".readiness-notice") + "?.startsWith('No changes needed.')");
  await js(find(".plan-readiness") + ".scrollIntoView({block:'start'})");
  await capture("apollo-cast-job-grant-ready");
  await reveal("#plan-custom");
  await value("#plan-spec", JSON.stringify({jobs: [{id: "review-scope", seat: scopeReviewer.id, kind: "harness",
    instruction: "Evaluate the member manifest.", paths: ["members.csv"]}]}));
  await click("#plan-preview");
  await wait(text("#plan-result") + "?.includes('review-scope')");
  const approvalFacts = await js(`Object.fromEntries([...document.querySelectorAll("#plan-result .candidate-item > strong")].flatMap(
    heading => [...heading.nextElementSibling.querySelectorAll("dt")].map(term =>
      [term.textContent, term.nextElementSibling.textContent])))`);
  assert.equal(approvalFacts["Task instruction"], "Evaluate the member manifest.");
  assert.equal(approvalFacts["Effective seat instructions"], scopeReviewer.instructions_default + "\n\n" + extraReview);
  assert.equal(approvalFacts["Selected optional groups"], "None");
  assert.doesNotMatch(approvalFacts["Effective task inputs"], /Committed job files/);
  await click("#plan-dialog .dialog-close");
  const draft = await api("create", {title: "Validate the member export", criteria: "All 33 expected IDs are present", profile: "Delivery"});
  const names = ["Mira", "Atlas", "Rook", "Vega"];
  const scopes = ["Own the assignment", "Read the committed member manifest",
    "Check that the export retains all 33 IDs", "Review the complete export"];
  draft.team.nodes.forEach((seat, index) => {
    Object.assign(seat, {name_mode: "custom", name: names[index], scope: scopes[index]});
    if (index) seat.tools = ["csv-rows@1.0.0"];
  });
  const assignment = await api("update", draft);
  await click("#empty-plan");
  await wait(find("#assignment-select") + ".options.length === 2");
  assert.equal(await js(find("#plan-spec") + ".value"), "");
  await reveal("#plan-custom");
  await value("#plan-spec", JSON.stringify({jobs: [scopeJob]}));
  await js(`(() => {
    const picker = document.querySelector("#assignment-select");
    picker.selectedIndex = 1 - picker.selectedIndex;
    picker.dispatchEvent(new Event("change", {bubbles: true}));
  })()`);
  assert.equal(await js(find("#plan-spec") + ".value"), "");
  await click("#plan-dialog .dialog-close");
  const job = (id, seat, instruction, needs = [], ids = expected) => ({
    id, seat, kind: "tool", instruction, needs, tool: "csv-rows@1.0.0",
    input: {commit: head, path: "members.csv", column: "id", expected: ids},
  });
  const verify = job("verify-manifest", "worker-2", "Read the committed member IDs.");
  const validate = job("validate-export", "worker-3", "Check all 33 IDs in the committed CSV.", ["verify-manifest"]);
  const inspect = job("review-export", "reviewer-4", "Independently check the exported IDs.", ["validate-export"]);
  const spec = {jobs: [verify, validate, inspect], review: {authors: [verify.id, validate.id], reviewer: "reviewer-4",
    criteria: [{id: "member-ids", requested: "All 33 member IDs are retained", evidence: [inspect.id]}],
    candidates: ["candidate.txt"]}};
  // Open through Setup's normal same-origin link after the first token bootstrap.
  await navigate(url.origin + "/" + url.search);
  await wait(find("#editor") + "?.hidden === false");
  await wait("document.readyState === 'complete' && !document.querySelector('#editor').inert");
  await click('nav a[href^="/office?project="]');
  await wait("location.pathname === '/office'");
  try {
    await wait(text("#empty-title") + " === 'The office is ready to plan.'");
  } catch (error) {
    const state = await js(`({heading:document.querySelector("#empty-title")?.textContent,
      notice:document.querySelector("#notice")?.textContent, session:Boolean(sessionStorage.getItem("builder-token"))})`);
    throw Error("Office navigation " + JSON.stringify(state) + " errors=" + errors.length, {cause:error});
  }
  await navigate(setupPlanLink(savedScope.id, scopeTicket.revision));
  await wait(text("#notice") + "?.includes('saved assignment changed')");
  assert.equal(await js(find("#plan-dialog") + ".open"), false);
  await navigate(setupPlanLink("t-000000000000", 1));
  await wait(text("#notice") + "?.includes('Return to Setup')");
  assert.equal(await js(find("#plan-dialog") + ".open"), false);
  const planClicks = requests.length;
  await navigate(setupPlanLink(assignment.id, assignment.revision));
  await wait(find("#plan-dialog") + "?.open");
  assert.equal(await js(find("#assignment-select") + ".value"), assignment.id);
  assert.equal(await js(text("#plan-result")), "");
  assert.ok(!requests.slice(planClicks).some(item => /\/api\/runs-(?:plan|approve)$/.test(item)));
  await reveal("#plan-custom");
  await value("#plan-spec", JSON.stringify(spec));
  await click("#plan-preview");
  await wait(text("#plan-result") + "?.includes('Ready at preview')");
  assert.match(await js(text("#plan-result")), /Maximum concurrent attempts2Slot limitsrun 2 · project 2 · workspace 2/);
  assert.ok((await js(text("#plan-result"))).includes("All 33 member IDs are retained"));
  assert.ok((await js(text("#plan-result"))).includes("candidate.txt"));
  assert.equal((await runApi("list")).runs.length, 0);
  await click("#plan-result button.primary");
  await wait(text("#run-state") + " === 'Approved'");
  assert.equal(await js(find("#stage-mode") + ".hidden"), true);
  await reveal("#office-details");
  assert.equal(await js(text("#capacity-effective")), "0 / 2 occupied");
  const id = await js(find("#run-select") + ".value");
  let live = await runApi("status", {id});
  assert.equal(live.events.length, 1);
  assert.equal(live.jobs[verify.id].attempts.length, 0);
  await control('[data-control="pause"]');
  await wait(text("#run-state") + " === 'Paused'");
  await control('[data-control="resume"]');
  await wait(text("#inspector h2") + " === 'Vega is waiting.'");
  assert.match(await js(text("#inspector .overview")), /Waiting for Rook \(validate-export\)/);
  await wait(find('[data-seat="worker-3"]') + "?.dataset.state === 'running'");
  assert.equal(await js(text("#stage-mode")), "Live journal");
  assert.equal(await js(text("#capacity-effective")), "1 / 2 occupied");
  assert.equal(await js(find('[data-seat="reviewer-4"]') + '.getAttribute("aria-label")'), "Vega · Waiting");
  await click("#view-team");
  assert.match(await js(text('#hierarchy [data-focus-key="reviewer-4"]')), /review-export.*Waiting for Rook/);
  await click("#view-dependencies");
  assert.match(await js(text("#office-dependencies")), /validate-export/);
  assert.match(await js(text("#office-dependencies")), /review-export/);
  assert.match(await js(text("#office-dependencies")), /Waiting for Rook/);
  await click("#view-room");
  await wait(text("#inspector") + "?.includes('Receipt from verify-manifest')");
  live = await runApi("status", {id});
  assert.equal(live.jobs[validate.id].state, "running");
  assert.equal(live.jobs[inspect.id].queue.reason, "dependencies");
  assert.equal(live.jobs[verify.id].state, "passed");

  if (captured) {
    const asOf = await js(find("#stage-time") + ".dateTime");
    await wait(find("#stage-time") + ".dateTime !== " + literal(asOf));
  }
  // Frame the team and current work together, with saved sessions and capacity closed.
  await click("#office-details > summary");
  assert.equal(await js(find("#office-details") + ".open"), false);
  assert.equal(await js(find("#office-switcher") + ".open"), false);
  if (captured) await js(find("#run") + ".scrollIntoView({block:'start',behavior:'instant'})");
  const sessionOffset = await js(`(() => {
    const a=document.querySelector('#project-attention > summary').getBoundingClientRect();
    const b=document.querySelector('#office-switcher > summary').getBoundingClientRect();
    return Math.max(Math.abs(a.top-b.top),Math.abs(a.height-b.height));
  })()`);
  assert.ok(sessionOffset <= 1, "Session and attention controls align");
  await capture("apollo-cast-office-durable");
  await focus('[data-seat="worker-3"]');
  await key("Enter", 13);
  assert.equal(await js("document.activeElement.textContent"), "Rook");
  await capture("apollo-cast-office-seat");
  await focus('#inspector [data-focus-key="attempts-validate-export"]');
  const observed = await js(find("#stage-time") + ".dateTime");
  await wait(find("#stage-time") + ".dateTime !== " + literal(observed));
  assert.equal(await js("document.activeElement.dataset.focusKey"), "attempts-validate-export");
  await click("#inspector .focus-header button");
  assert.equal(await js("document.activeElement.dataset.seat"), "worker-3");
  await focus("#view-trace");
  await key("Enter", 13);
  assert.equal(await js("document.activeElement.id"), "trace-title");
  await wait(text("#trace-state") + "?.includes('Vega · review-export')");
  assert.match(await js(text("#trace-day")), /Today in this run.*Selected run only/);
  assert.match(await js(text("#trace-state")), /Waiting for prerequisites.*validate-export/);
  assert.equal(await traceMetric("Observed model generations"), "0");
  assert.ok(Number(await traceMetric("Observed tool calls")) >= 1);
  assert.match(await js(text('#trace-events [data-kind="control-accepted"]')), /Run operator → Scheduler/);
  assert.match(await js(text('#trace-events [data-kind="dependency-handoff"]')), /Prerequisite inputs prepared.*Scheduler → Rook/);
  await focus('#trace-events [data-kind="dependency-handoff"] button');
  await key("Enter", 13);
  await wait(text("#dialog-body pre") + "?.includes('33')");
  await key("Escape", 27);
  await wait("document.activeElement.textContent === 'Open original receipt ↗'");
  await click("#view-room");

  await control('[data-control="pause"]');
  await wait(text("#run-state") + " === 'Pausing'");
  await fs.writeFile(release, "");
  await wait(text("#run-state") + " === 'Paused'");
  await control('[data-control="resume"]');
  await wait(text("#run-state") + " === 'Completed'");

  await click("#replay-toggle");
  assert.equal(await js(text("#stage-mode")), "Recorded replay");
  assert.equal(await js(text("#capacity-effective")), "Up to 2 at once");
  assert.match(await js("document.querySelector('#run-select').selectedOptions[0].text"), /Completed/);
  assert.equal(await js(text("#run-state")), "Approved");
  assert.equal(await js("document.querySelectorAll('#run-controls button').length"), 0);
  const beforeReplay = await runApi("status", {id});
  const changesAt = requests.length;
  const handoffStep = beforeReplay.events.findIndex(item => item.kind === "dependency-handoff");
  assert.ok(handoffStep > 0);
  await value("#replay-frame", handoffStep - 1);
  await focus("#replay-next");
  await key("Enter", 13);
  await wait(text("#replay-caption") + "?.includes('Prepared inputs for validate-export')");
  await reveal("#recent-activity");
  await focus('#inspector .activity-row button');
  await key("Enter", 13);
  await wait(text("#dialog-body pre") + "?.includes('33')");
  await key("Escape", 27);
  await wait("document.activeElement.textContent.trim() === 'Receipt from verify-manifest ↗'");
  await capture("apollo-cast-office-replay");
  await value("#replay-frame", handoffStep - 1);
  await holdReply("trace");
  await click("#view-trace");
  await replyPaused();
  await value("#replay-frame", handoffStep);
  assert.equal(await js("window.officeTestReply.signal.aborted"), true);
  await wait(find('#trace-events [data-kind="dependency-handoff"]'));
  await releaseReply();
  assert.match(await js(text("#trace-day")), /Day at this replay frame/);
  assert.equal(await js("Math.max(...Array.from(document.querySelectorAll('.trace-event'), el => Number(el.dataset.cursor)))"),
    beforeReplay.events[handoffStep].cursor);
  assert.doesNotMatch(await js(text("#trace-state")), /Completed|Paused/);
  assert.equal(await js(text("#run-state")), "Running");
  assert.match(await js(find("#run-select") + ".selectedOptions[0].textContent"), /Completed/);
  assert.equal(await js(find("#notice") + ".hidden"), true);
  await value("#replay-frame", handoffStep - 1);
  await wait(find("#trace-content") + ".hidden === false");
  assert.equal(await js("Boolean(" + find('#trace-events [data-kind="dependency-handoff"]') + ")"), false);
  await click("#view-room");
  assert.equal((await runApi("status", {id})).revision, beforeReplay.revision);
  assert.ok(!requests.slice(changesAt).some(item => /\/api\/runs-(?:approve|control|verdict)$/.test(item)));
  await click("#replay-toggle");

  assert.equal(await js(text("#inspector h2")), "Ready for review.");
  assert.match(await js(text("#inspector .overview-person")), /Vega.*Review evidence seat/);
  await capture("office-review-ready");
  await click('#inspector [data-focus-key="review"]');
  await wait(text("#dialog-body") + "?.includes('Committed candidate files')");
  await capture("office-review-evidence");
  await send("Emulation.setDeviceMetricsOverride", {width:305, height:844, deviceScaleFactor:1, mobile:true});
  await noControlOverflow("#dialog-body");
  assert.equal(await js(text(".review-overview")), "1 passed with receipts");
  await send("Emulation.setDeviceMetricsOverride", {width:1440, height:1080, deviceScaleFactor:1, mobile:false});
  assert.equal(await js(find("#review-evidence") + ".open"), false);
  const reviewName = '#dialog-body input:not([type])';
  assert.equal(await js(find(reviewName) + ".getClientRects().length > 0"), true);
  await focus(reviewName);
  assert.equal(await js("document.activeElement === " + find(reviewName)), true);
  await reveal("#review-evidence");
  await js("Array.from(document.querySelectorAll('#dialog-body button')).find(b => b.textContent.includes('Open file')).click()");
  await wait(text("#dialog-body pre") + "?.includes('<span data-untrusted>')");
  assert.equal(await js("document.querySelector('[data-untrusted]') === null"), true);
  await click("#dialog-body > button");
  await wait(text("#dialog-title") + " === 'Review handoff'");
  await value("#dialog-body input:not([type])", "Quinn");
  await value("#dialog-body textarea", "Regenerate both returned observations for the exact candidate.");
  await reveal("#review-return-jobs");
  await click('#dialog-body input[value="verify-manifest"]');
  await click('#dialog-body input[value="validate-export"]');
  await js("Array.from(document.querySelectorAll('#dialog-body button')).find(b => b.textContent === 'Request changes').click()");
  await wait(text("#dialog-body") + "?.includes('Changes requested')");
  await closeReview();
  await wait(text("#inspector h2") + " === 'Changes requested.'");
  assert.match(await js(text("#inspector .overview")), /Returned to Atlas, Rook.*verify-manifest, validate-export/);
  assert.equal(await js(find('[data-seat="worker-3"]') + '.getAttribute("aria-label")'), "Rook · Passed · Returned for changes");
  assert.equal(await js("getComputedStyle(" + find('[data-seat="worker-3"]') + ", '::before').rotate"), "45deg");
  assert.match(await js(text("#run-decision")), /Changes requested.*2 jobs returned/);
  await capture("office-changes-requested");
  // The verdict can render before the Office finishes refreshing controls.
  const readyRetry = job => `#inspector [data-focus-key="retry-${job}"][aria-disabled="false"]`;
  const retryManifest = readyRetry("verify-manifest");
  await wait(find(retryManifest));
  await focus(retryManifest);
  await wait("document.activeElement === " + find(retryManifest));
  await key("Enter", 13);
  await wait(find("#inspect-dialog[open] #dialog-body dt"));
  assert.equal(await detailText("Selected job"), "verify-manifest");
  assert.equal(await detailText("Other returned jobs"), "validate-export");
  await key("Escape", 27);
  await wait("document.activeElement.dataset.focusKey === 'retry-verify-manifest'");
  await click('[data-seat="worker-3"]');
  const retry = readyRetry("validate-export");
  await wait(find(retry));
  await click(retry);
  assert.equal(await detailText("Selected job"), "validate-export");
  assert.equal(await detailText("Other returned jobs"), "verify-manifest");
  assert.equal(await detailText("Dependent jobs"), "review-export");
  await click("#dialog-body button.primary");
  await wait("!document.querySelector('#inspect-dialog').open");
  await wait("document.querySelector('#notice').textContent.includes('Retry accepted')");
  await wait(text("#run-state") + " === 'Completed'");
  const retried = await until(async () => {
    const result = await runApi("status", {id});
    return result.state === "completed" && result.jobs["review-export"].attempts.length === 2 && result;
  }, "all requeued jobs to complete a second time");
  assert.deepEqual(spec.jobs.map(item => retried.jobs[item.id].attempts.length), [2, 2, 2]);
  await click("#inspector .focus-header button");
  // The previous handoff remains readable until the office observes the new review.
  await wait(text('#inspector [data-focus-key="review"]') + "?.includes('Open review handoff')");
  await click('#inspector [data-focus-key="review"]');
  await wait(find("#inspect-dialog") + ".open && " + text("#dialog-title") + " === 'Review handoff'");
  await wait("!" + text("#dialog-body") + "?.includes('Verifying the frozen candidate')");
  assert.match(await js(text("#dialog-body") + ".slice(0, 500)"), /Record a human decision/);
  await value("#dialog-body input:not([type])", "Quinn");
  await value("#dialog-body textarea", "Verified the committed export and the new review receipt.");
  await click("#dialog-body button.primary");
  await wait(text("#dialog-body") + "?.includes('Candidate accepted')");
  const accepted = await runApi("review", {id});
  assert.equal(accepted.verdict.handoff, accepted.handoff_id);
  assert.match(await js(text(".issue-exports")), /Download handoff summary/);
  assert.equal(await js(find(".issue-exports") + ".querySelectorAll('button').length"), 1);
  await key("Escape", 27);
  await wait(text("#inspector h2") + " === 'Acceptance recorded.'");

  async function approve(sideSpec, ticket = assignment) {
    const args = {assignment: ticket.id, revision: ticket.revision, spec: sideSpec};
    const plan = await runApi("plan", args);
    return runApi("approve", {...args, digest: plan.id});
  }
  async function choose(run) {
    await reveal("#office-switcher");
    await click("#run-refresh");
    await wait("Array.from(document.querySelector('#run-select').options).some(o => o.value === " + literal(run.id) + ")");
    await js(`(() => {
      const picker = ${find("#run-select")};
      picker.value = ${literal(run.id)};
      picker.dispatchEvent(new Event("change"));
    })()`);
    await wait(text("#run-details") + "?.includes(" + literal(run.id) + ")");
  }
  const failed = await approve({jobs: [
    job("missing-member", "worker-2", "Compare the fixture against a missing member.", [], ["m00"]),
    job("held-validation", "worker-3", "Wait for a verified prerequisite.", ["missing-member"]),
  ]});
  await choose(failed);
  await control('[data-control="start"]');
  await wait(text("#run-state") + " === 'Failed'");
  await wait(text("#inspector h2") + " === 'Atlas’s job failed.'");
  assert.match(await js(text("#inspector .overview")), /Tool returned fail.*Rook \(held-validation\)/);
  await capture("office-check-failed");
  await focus('#inspector [data-focus-key="failure-receipt"]');
  await key("Enter", 13);
  await wait(text("#dialog-body pre") + "?.includes('m00')");
  await key("Escape", 27);
  await wait("document.activeElement.dataset.focusKey === 'failure-receipt'");
  await click('[data-seat="worker-3"]');
  await wait(text("#inspector") + "?.includes('Blocked')");
  await capture("apollo-cast-office-failed");
  await click("#view-trace");
  await wait(text("#trace-state") + "?.includes('Tool returned fail')");
  assert.match(await js(text("#trace-state")), /Atlas · missing-member.*Next action.*Rook · held-validation/);
  assert.equal(await traceMetric("Blocked"), "1");
  await click("#view-room");
  const cancel = await approve({jobs: [job("cancel-check", "worker-2", "Check the already committed member IDs.")]});
  await choose(cancel);
  await click('[data-control="cancel"]');
  await wait("document.querySelector('#inspect-dialog').open");
  const latest = await runApi("status", {id: cancel.id});
  assert.equal((await runApi("control", {id: cancel.id, revision: latest.revision, action: "pause"})).control.outcome, "accepted");
  await click("#dialog-body button.primary");
  await wait(text("#dialog-body") + "?.includes('Stale run revision')");
  assert.equal((await runApi("status", {id: cancel.id})).state, "paused");
  await key("Escape", 27);
  await wait(text("#run-state") + " === 'Paused'");
  await holdReply("control");
  await click('[data-control="cancel"]');
  await click("#dialog-body button.primary");
  await replyPaused();
  await key("Escape", 27);
  await choose({id});
  await click('[data-seat="worker-2"]');
  await reveal("#recent-activity");
  await click('#inspector .activity-row button');
  await wait(text("#dialog-body pre") + "?.includes('33')");
  await releaseReply();
  assert.equal(await js(text("#run-state")), "Completed");
  assert.equal(await js("document.querySelector('#inspect-dialog').open"), true);
  assert.equal(await js(text("#dialog-title")), "Tool receipt");
  await key("Escape", 27);
  const cancelled = await runApi("status", {id: cancel.id});
  assert.equal(cancelled.state, "cancelled");
  assert.equal(cancelled.jobs["cancel-check"].attempts.length, 0);

  const lateSpec = {jobs: [job("late-approval", "worker-2", "Check the committed IDs.")]};
  await click("#plan-open");
  await reveal("#plan-custom");
  await value("#plan-spec", JSON.stringify(lateSpec));
  await click("#plan-preview");
  await wait(text("#plan-result") + "?.includes('late-approval')");
  await holdReply("approve");
  await click("#plan-result button.primary");
  await replyPaused();
  await key("Escape", 27);
  await click("#plan-open");
  const revisedSpec = JSON.stringify({jobs: [job("edited-locally", "worker-2", "Preserve this draft.")]});
  await reveal("#plan-custom");
  await value("#plan-spec", revisedSpec);
  await click("#plan-preview");
  await wait(text("#plan-result") + "?.includes('edited-locally')");
  const lateRun = (await runApi("list")).runs.find(run => ![id, failed.id, cancel.id].includes(run.id));
  assert.ok(lateRun);
  await releaseReply();
  await wait(`Array.from(document.querySelector('#run-select').options).some(o => o.value === ${literal(lateRun.id)})`);
  assert.equal(await js(find("#run-select") + ".value"), id);
  assert.equal(await js(find("#plan-dialog") + ".open"), true);
  assert.equal(await js(find("#plan-spec") + ".value"), revisedSpec);
  assert.ok((await js(text("#plan-result"))).includes("edited-locally"));
  await key("Escape", 27);

  const proposal = await api("tools-prepare", {instruction: "list removed CLI options"});
  const registered = await api("tools-approve", {digest: proposal.digest});
  const satisfiedDraft = await api("create", {title: "Check legacy export option", criteria: "The --export option still exists",
    profile: "Delivery"});
  satisfiedDraft.team.nodes[0].tools = [registered.registered];
  satisfiedDraft.team.nodes[1].settings = {harness: "codex"};
  const satisfiedTicket = await api("update", satisfiedDraft);
  const satisfied = await approve({jobs: [
    {id: "check-option", seat: "coordinator-1", kind: "tool", tool: registered.registered,
      instruction: "Verify that --export remains available.", input_file: "check-input.json"},
    {id: "propose-fix", seat: "worker-2", kind: "harness", instruction: "Suggest a fix if the option was removed.",
      paths: ["candidate.txt"]},
  ], satisfaction: ["check-option"], review: {authors: ["check-option"],
    criteria: [{id: "export-option", requested: "The export option still exists.", evidence: ["check-option"]}],
  }}, satisfiedTicket);
  await choose(satisfied);
  await control('[data-control="start"]');
  await wait(text("#run-state") + " === 'Criteria already met'");
  const early = await runApi("status", {id: satisfied.id});
  assert.equal(early.jobs["propose-fix"].state, "skipped");
  assert.equal(early.jobs["propose-fix"].attempts.length, 0);
  assert.ok(!early.events.some(event => event.kind === "attempt-dispatched"));
  const gateHandoff = await runApi("review", {id: satisfied.id});
  await runApi("verdict", {id: satisfied.id, handoff: gateHandoff.handoff_id, by: "Quinn",
    note: "Repeat the initial deterministic check.", verdict: "changes-requested", jobs: ["check-option"]});
  await click('[data-seat="coordinator-1"]');
  await wait(find(readyRetry("check-option")));
  await click(readyRetry("check-option"));
  assert.equal(await detailText("Previously skipped jobs"), "propose-fix");
  await key("Escape", 27);

  const diagnosticDraft = await api("create", {title: "Adapter diagnostics fixture", criteria: "Record bounded harness progress",
    profile: "Delivery"});
  diagnosticDraft.team.nodes.forEach((seat, index) => {
    Object.assign(seat, {name_mode: "custom", name: names[index]});
  });
  diagnosticDraft.team.nodes[1].settings = {harness: "claude", provider: "anthropic", model: "claude-sonnet-4-6"};
  diagnosticDraft.team.nodes[2].settings = {harness: "codex", model: "gpt-apollo-diagnostics"};
  const diagnosticTicket = await api("update", diagnosticDraft);
  const diagnosticRun = await approve({preservation:{jobs:["claude-report"],max_captures:1,fallback:"settlement"},work_contract: {max_native_parallel:2,max_native_activations:3,claim_before: "2099-01-01T00:00:00Z"}, jobs: [
    {id: "claude-report", seat: "worker-2", kind: "harness", instruction: "Return the fixture report.", paths: ["candidate.txt"]},
    {id: "codex-report", seat: "worker-3", kind: "harness", instruction: "Exercise a fixture provider failure.", paths: ["candidate.txt"]},
    {id: "report-followup", seat: "worker-3", kind: "harness", instruction: "Inspect the approved report.",
      paths: ["candidate.txt"], needs: ["claude-report"]},
  ]}, diagnosticTicket);
  await choose(diagnosticRun);
  await control('[data-control="start"]');
  await click("#view-trace");
  await wait("document.querySelectorAll('#trace-events [data-kind=attempt-dispatched]').length === 2");
  const overlap = await js("Array.from(document.querySelectorAll('#trace-events [data-kind=attempt-dispatched]'), row => row.textContent)");
  assert.ok(overlap.every(row=>row.includes("Parent e-") && row.includes("Policy ")));
  assert.ok(overlap.some(event => /Scheduler → Atlas · claude-report.*Attempt a-/.test(event)), overlap.join("\n"));
  assert.ok(overlap.some(event => /Scheduler → Rook · codex-report.*Attempt a-/.test(event)), overlap.join("\n"));
  assert.equal(await traceMetric("Observed model generations"), "Unknown");
  assert.equal(await traceMetric("Reported tokens"), "Unknown");
  assert.equal(await traceMetric("Observed tool calls"), "Unknown");
  await fs.writeFile(diagnosticRelease, "");
  await click("#view-room");
  await wait(text("#run-state") + " === 'Failed'");
  await reveal("#run-tools");
  await click('[data-focus-key="resource-envelope"]');
  await wait(find("#dialog-body details select"));
  await click("#dialog-body details summary");
  assert.equal(await detailText("New attempts before"), "2099-01-01T00:00:00Z");
  assert.equal(await detailText("Claim replay"), "pass");
  assert.equal(await detailText("Plans"), "1");
  assert.match(await detailText("Harness tasks (ms)"), /^\d+$/);
  assert.equal(await detailText("Outstanding attempts"), "0");
  assert.equal(await detailText("Seat"), "worker-2");
  assert.match(await detailText("Reported session reference"), /^[0-9a-f]{64}$/);
  assert.match(await detailText("Attempt"), /^a-/);
  await click(".identity-digests summary");
  assert.match(await detailText("Agent version"), /^[0-9a-f]{64}$/);
  assert.match(await detailText("Settings from"), /harness \(seat\)/);
  const logicalTask = await detailText("Logical task");
  const teamSnapshot = await detailText("Team snapshot");
  assert.match(logicalTask, /^[0-9a-f]{64}$/);
  assert.match(teamSnapshot, /^[0-9a-f]{64}$/);
  await js("document.querySelector('#dialog-body details select').value = 'codex-report'");
  await js("document.querySelector('#dialog-body details select').dispatchEvent(new Event('change'))");
  assert.equal(await detailText("Seat"), "worker-3");
  assert.notEqual(await detailText("Logical task"), logicalTask);
  assert.equal(await detailText("Team snapshot"), teamSnapshot);
  await capture("apollo-cast-task-identity");
  await key("Escape", 27);
  const scope = {id: diagnosticRun.id, job: "claude-report"};
  const concurrentCheckpoint = await runApi("preservation-status", scope);
  assert.equal(concurrentCheckpoint.used, 1, JSON.stringify(concurrentCheckpoint));
  const inspected = await runApi("memory", scope);
  const cited = await runApi("memory-save", {...scope, approval: inspected.id, claims: [
    {kind: "unresolved", evidence: [{artifact: inspected.view.archive[0].id, line: 3}], opposes: []}
  ]});
  await reveal("#run-tools");
  if (await js(find("#run-topology") + " !== null")) await reveal("#run-topology");
  await click('[data-focus-key="execution-graph"]');
  await wait("document.querySelector('#dialog-body input[type=search]')");
  assert.match(await js(text("#dialog-body")), /Reported sessions .*journal coverage/);
  assert.match(await js(text("#dialog-body")), /distinct references .*unknown .*with reuse/);
  await click("#dialog-body li details summary");
  assert.equal(await js("document.querySelectorAll('#dialog-body label select option').length >= 17"), true);
  await js(`(() => {
    const layer = document.querySelector('#dialog-body label select');
    layer.value = "Recorded-dispatch";
    layer.dispatchEvent(new Event("change"));
  })()`);
  assert.match(await js(text("#dialog-body")), /dispatched\) · Event [0-9]+/);
  await value("#dialog-body input[type=search]", "data-untrusted");
  await click("#dialog-body form button");
  await wait(text("#dialog-body") + ".includes('Display as text.')");
  await click('#dialog-body [data-focus-key="saved-citations"]');
  await wait(find('#dialog-body [data-focus-key="citation-view"]'));
  await click('#dialog-body [data-focus-key="citation-view"]');
  await wait(text("#dialog-body") + ".includes(" + JSON.stringify(cited.id) + ")");
  assert.match(await js(text("#dialog-body")), /unresolved from candidate.txt, line 3/);
  assert.match(await js(text("#dialog-body")), /Display as text/);
  assert.equal(await js("document.querySelector('#dialog-body [data-untrusted]')"), null);
  assert.doesNotMatch(await js(text("#dialog-body")), /office-trace-canary/);
  await key("Escape", 27);
  await click('[data-seat="worker-2"]');
  await click('[data-focus-key="attempts-claude-report"]');
  assert.equal(await detailText("CLI cost estimate"), "0.01 USD");
  assert.equal(await detailText("Billed cost"), "Unknown");
  assert.match(await detailText("Reported tokens"), /cache read input tokens 1/);
  assert.match(await js(text("#dialog-body")), /Model turn completed/);
  assert.doesNotMatch(await js(text("#dialog-body")), /office-trace-canary|Keep --format/);
  await capture("apollo-cast-office-claude-diagnostics");
  await key("Escape", 27);
  const diagnosticEvents = await runApi("status", {id: diagnosticRun.id});
  assert.doesNotMatch(JSON.stringify(diagnosticEvents), /office-trace-canary/);
  assert.ok(diagnosticEvents.events.some(item => item.kind === "attempt-progress" && item.details.usage?.reported_cost_usd === 0.01));
  await click("#replay-toggle");
  const codexTurn = diagnosticEvents.events.findIndex(item => item.job === "codex-report" && item.details.stage === "turn-started");
  await value("#replay-frame", codexTurn);
  await click('[data-seat="worker-3"]');
  await click('[data-focus-key="attempts-codex-report"]');
  assert.equal(await js(text("#dialog-body .state-badge")), "Running");
  assert.doesNotMatch(await js(text("#dialog-body")), /Provider reported a failure/);
  await key("Escape", 27);
  const failure = diagnosticEvents.events.findIndex(item => item.kind === "attempt-failed" && item.job === "codex-report");
  await value("#replay-frame", failure);
  await click('[data-seat="worker-3"]');
  await click('[data-focus-key="attempts-codex-report"]');
  assert.equal(await detailText("Reported tokens"), "Unknown");
  assert.match(await detailText("Reason"), /Check provider usage limits/);
  assert.match(await js(text("#dialog-body")), /Provider reported a failure/);
  await capture("apollo-cast-office-codex-diagnostics-replay");
  await key("Escape", 27);
  const afterClaude = diagnosticEvents.events.findIndex(item => item.kind === "attempt-passed" && item.job === "claude-report");
  await value("#replay-frame", afterClaude);
  await click('[data-seat="worker-2"]');
  await click('[data-focus-key="attempts-claude-report"]');
  assert.equal(await detailText("CLI cost estimate"), "0.01 USD");
  await key("Escape", 27);
  const dispatchedReport = diagnosticEvents.events.findIndex(item =>
    item.kind === "attempt-dispatched" && item.job === "report-followup");
  assert.ok(dispatchedReport > afterClaude);
  await value("#replay-frame", dispatchedReport);
  await click("#view-trace");
  await wait(text("#trace-events") + "?.includes('Candidate report · Authorized for dispatch')");
  assert.match(await js(text("#trace-events .trace-handoffs")), /Atlas · claude-report → Rook · report-followup.*bytes/);
  assert.doesNotMatch(await js(text("#trace-events")), /office-trace-canary|Keep --format/);
  assert.match(await traceMetric("Reported tokens"), /18 input.*8 output/);
  assert.match(await traceMetric("Reported cost estimate"), /0\.01/);
  const progress = await js("Array.from(document.querySelectorAll('#trace-events [data-kind=attempt-progress]'), row => row.textContent)");
  assert.ok(progress.every(event => !event.includes("report-followup")));
  await focus("#trace-routes summary");
  await key("Enter", 13);
  assert.match(await js(text("#trace-routes")), /Atlas → Rook · 1 authorized handoff item/);
  await focus('#trace-events [data-kind="attempt-dispatched"] .trace-reference');
  await key("Enter", 13);
  await wait(text("#dialog-body pre") + "?.includes('Keep --format')");
  await key("Escape", 27);
  await wait("document.activeElement.textContent === 'Open original report ↗'");
  if (captured) {
    await send("Emulation.setDeviceMetricsOverride", {width: 1440, height: 1300, deviceScaleFactor: 1, mobile: false});
    await js("document.activeElement.blur(); window.scrollTo(0, 0)");
    await send("Runtime.evaluate", {expression: "new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))",
      awaitPromise: true});
    await capture("apollo-cast-run-trace");
    await send("Emulation.setDeviceMetricsOverride", {width: 1440, height: 1080, deviceScaleFactor: 1, mobile: false});
  }
  await click("#view-room");
  await click("#replay-toggle");

  const preflightDraft = await api("create", {title: "Changed permission profile", criteria: "Inspect the stopped attempt",
    profile: "Delivery"});
  Object.assign(preflightDraft.team.nodes[1], {name_mode: "custom", name: "Atlas"});
  preflightDraft.team.nodes[1].settings = {harness: "codex", model: "gpt-apollo-preflight"};
  const preflightTicket = await api("update", preflightDraft);
  const preflightRun = await approve({jobs: [
    {id: "prepare-report", seat: "worker-2", kind: "harness", instruction: "Prepare a report.", paths: ["candidate.txt"]},
  ]}, preflightTicket);
  appendTraceRecords(preflightRun.id, "control-stale", 51);
  await choose(preflightRun);
  await click("#view-trace");
  await wait(find("#trace-more") + ".hidden === false");
  assert.match(await js(text("#trace-state")), /Start the approved run/);
  const preflightSnapshot = await js(find("#trace-as-of time") + ".dateTime");
  await control('[data-control="start"]');
  await wait(text("#run-state") + " === 'Blocked'");
  await wait(text("#trace-state") + "?.includes('preflight')");
  assert.match(await js(text("#trace-state")), /Atlas · prepare-report.*Next action/);
  assert.equal(await js(find("#trace-as-of time") + ".dateTime"), preflightSnapshot);
  assert.equal(await js(find("#trace-events") + ".childElementCount"), 50);
  assert.equal((await runApi("status", {id: preflightRun.id})).events.some(event => event.kind === "attempt-dispatched"), false);
  assert.equal(await traceMetric("Observed model generations"), "0");
  assert.equal(await traceMetric("Observed tool calls"), "0");
  assert.equal(await traceMetric("Reported cost estimate"), "Unknown");
  await click("#view-room");

  const savedRun = await approve({
    preservation:{jobs:["checkpoint"],max_captures:1,fallback:"settlement"},
    jobs:[{id:"checkpoint",seat:"worker-2",kind:"harness",instruction:"Return a report.",paths:["candidate.txt"]}]
  }, diagnosticTicket);
  await choose(savedRun);
  await control('[data-control="start"]');
  await wait(text("#run-state") + " === 'Completed'");
  await reveal("#run-tools");
  if (await js(find("#run-topology") + " !== null")) await reveal("#run-topology");
  await click('[data-focus-key="execution-graph"]');
  await wait(find("#dialog-body li details summary"));
  await click("#dialog-body li details summary");
  await click('[data-focus-key="checkpoint-status"]');
  await wait(find('[data-focus-key="verify-checkpoint"]'));
  assert.equal(await detailText("Checkpoints used across plans"), "1");
  await click('[data-focus-key="verify-checkpoint"]');
  await wait("document.querySelector('#dialog-body').textContent.includes('References verified')");
  await key("Escape",27);

  const costDraft = await api("create", {title: "Reported cost precision", profile: "Delivery"});
  costDraft.team.nodes[1].settings = {harness: "claude", provider: "anthropic", model: "claude-zero-fixture-1"};
  costDraft.team.nodes[2].settings = {harness: "claude", provider: "anthropic", model: "claude-small-fixture-1"};
  const costTicket = await api("update", costDraft);
  const costRun = await approve({jobs: [
    {id: "zero-estimate", seat: "worker-2", kind: "harness", instruction: "Return a report.", paths: ["candidate.txt"]},
    {id: "small-estimate", seat: "worker-3", kind: "harness", instruction: "Check the report.",
      paths: ["candidate.txt"], needs: ["zero-estimate"]},
  ]}, costTicket);
  appendTraceRecords(costRun.id, "control-stale", 51);
  await choose(costRun);
  await click("#view-trace");
  await wait(find("#trace-more") + ".hidden === false");
  await wait(text("#trace-state") + "?.includes('Start the approved run')");
  const costSnapshot = await js(find("#trace-as-of time") + ".dateTime");
  await control('[data-control="start"]');
  await wait(text("#trace-state") + "?.includes('Completed')");
  const costs = await runApi("status", {id: costRun.id});
  const zeroStep = costs.events.findIndex(event => event.kind === "attempt-passed" && event.job === "zero-estimate");
  assert.ok(zeroStep > 0);
  assert.equal(await js(find("#trace-as-of time") + ".dateTime"), costSnapshot);
  assert.equal(await js(find("#trace-events") + ".childElementCount"), 50);
  assert.match(await js(text("#trace-state")), /Overview updated/);
  const expectedCost = amount => js(`new Intl.NumberFormat(undefined, {
    style: "currency", currency: "USD", currencyDisplay: "code", maximumFractionDigits: 8,
  }).format(${amount})`);
  assert.equal(await traceMetric("Reported cost estimate"), "Less than " + await expectedCost(0.00000001));
  assert.equal(await traceCoverage("Reported cost estimate"), "2 attempts reported · 0 unknown");
  await click("#replay-toggle");
  await value("#replay-frame", zeroStep);
  await wait(find("#trace-content") + ".hidden === false");
  assert.equal(await traceMetric("Reported cost estimate"), await expectedCost(0));
  await click("#replay-toggle");
  appendTraceRecords(costRun.id, "old-unrecognized-event");
  await wait(text("#trace-usage") + "?.includes('Subtotal · partial coverage')");
  for (const metric of ["Reported tokens", "Reported cost estimate"]) {
    assert.equal(await traceCoverage(metric), "Subtotal · partial coverage · 2 attempts reported · 0 unknown");
  }
  await click("#view-room");

  // Import through the scoped Setup page, then review and download its exact delivery in Live Office.
  const owner = url.searchParams.get("project");
  const other = (await api("projects")).projects.find(item => item.id !== owner).id;
  const setup = url.origin + "/" + url.search;
  const exportFile = path.join(fixture, "filtered-export-issue.json");
  const ticketSource = {id: 431002, number: 12, html_url: "https://github.com/example/roster/issues/12",
    title: "Export every selected member", state: "open", updated_at: "2026-01-01T12:00:00Z",
    body: "The CSV currently includes only the visible page. Include all 33 filtered members in the export and preserve their IDs and order."};
  await fs.writeFile(exportFile, "\ufeff" + JSON.stringify(ticketSource));
  const intakeCli = (...args) => JSON.parse(cli("intake", ...args));
  const issueFileCli = () => intakeCli("--source", "github", "--file", exportFile);
  const cliPreview = issueFileCli();
  const issueFacts = () => js(`Object.fromEntries([...document.querySelectorAll("#issue-snapshot dt")].map(item =>
    [item.textContent, item.nextElementSibling.textContent]))`);
  const setupStart = requests.length;
  await navigate(setup);
  await wait(find("#tickets") + "?.options.length > 0 && !" + find(".assignment-bar") + ".inert");
  await focus("#issue-import");
  await key("Enter", 13);
  assert.equal(await js("document.activeElement.id"), "issue-origin");
  const {root: dom} = await send("DOM.getDocument");
  const {nodeId} = await send("DOM.querySelector", {nodeId: dom.nodeId, selector: "#issue-file"});
  await send("DOM.setFileInputFiles", {nodeId, files: [exportFile]});
  await wait(text("#issue-status") + "?.startsWith('Loaded filtered-export-issue.json')");
  assert.ok(!requests.slice(setupStart).some(item => /\/api\/issue-(?:preview|apply)$/.test(item)));
  await click("#issue-preview");
  await wait(text("#issue-result-heading") + " === 'Create a local assignment'");
  assert.equal(await js("document.activeElement.id"), "issue-result-heading");
  assert.equal((await issueFacts())["Preview SHA-256"], cliPreview.preview_digest);
  assert.equal((await issueFacts())["Description SHA-256"], cliPreview.source.description_sha256);
  assert.equal(await js(text(".issue-description")), cliPreview.source.description);
  assert.equal((await issueFacts())["Source URL"], cliPreview.source.url);
  assert.equal((await api("list")).tickets.some(item => item.title === ticketSource.title), false);
  const [wrongProject, mismatch] = await response("issue-apply", {
    provider: "github", document: JSON.stringify(ticketSource), digest: cliPreview.preview_digest,
  }, other);
  assert.equal(wrongProject, 409);
  assert.match(mismatch.error, /changed since the preview/);
  assert.deepEqual((await api("list", {}, other)).tickets, []);
  await capture("apollo-cast-issue-preview");
  await send("Emulation.setDeviceMetricsOverride", {width: 390, height: 844, deviceScaleFactor: 1, mobile: true});
  assert.equal(await js(find("#issue-dialog") + ".scrollWidth === " + find("#issue-dialog") + ".clientWidth"), true);
  await capture("apollo-cast-issue-preview-mobile");
  await send("Emulation.setDeviceMetricsOverride", {width: 1440, height: 1080, deviceScaleFactor: 1, mobile: false});
  await fs.unlink(exportFile);
  await click("#issue-apply");
  await wait(text("#issue-result-heading") + " === 'Assignment created' && !" + find("#issue-open-assignment") + ".disabled");
  const issueAssignment = (await issueFacts())["ID / revision"].split(" · ")[0];
  await click("#issue-open-assignment");
  await wait(text("#subtitle") + " === " + literal(ticketSource.title));
  await wait("document.activeElement.id === 'subtitle'");
  const storedSource = intakeCli("--assignment", issueAssignment);
  assert.deepEqual(storedSource.source, cliPreview.source);
  assert.equal((await response("issue-saved", {assignment: issueAssignment}, other))[0], 404);
  await click("#issue-source");
  await wait(text("#issue-result-heading") + " === 'Saved source snapshot'");
  assert.equal((await issueFacts())["Saved source SHA-256"], storedSource.source_sha256);
  await key("Escape", 27);
  await wait("document.activeElement.id === 'issue-source'");

  // The public read is a fixture. It changes before apply and requires a new explicit preview.
  const publicIssue = {...ticketSource, id: 431003, number: 27, title: "Check public issue preview",
    html_url: "https://github.com/example/public-fixture/issues/27"};
  await fs.writeFile(publicDocument, JSON.stringify(publicIssue));
  await click("#issue-import");
  await js(find("#issue-origin") + ".value = 'public'; " +
    find("#issue-origin") + ".dispatchEvent(new Event('change'))");
  await value("#issue-repository", "example/public-fixture");
  await value("#issue-number", "27");
  await click("#issue-preview");
  await wait(text("#issue-result-heading") + " === 'Create a local assignment'");
  assert.equal((await issueFacts())["Obtained from"], "Public GitHub API");
  assert.equal(await js(find("#issue-apply-hint") + ".hidden"), false);
  await fs.writeFile(publicDocument, JSON.stringify({...publicIssue, title: "Public issue changed before approval"}));
  await click("#issue-apply");
  await wait(text("#issue-status") + "?.includes('changed since the preview')");
  assert.equal(await js(find("#issue-result") + ".hidden"), true);
  assert.equal((await api("list")).tickets.some(item => item.title.startsWith("Public issue")), false);
  await key("Escape", 27);

  const revisedIssue = {...ticketSource, title: "Keep order when exporting filtered members",
    updated_at: "2026-01-02T12:00:00Z"};
  await fs.writeFile(exportFile, JSON.stringify(revisedIssue));
  const draftForDelivery = await api("get", {id: issueAssignment});
  assert.deepEqual(draftForDelivery.team.nodes.map(seat => seat.id), ["specialist"]);
  draftForDelivery.team = JSON.parse(cli("profile", "export", "Delivery")).team;
  draftForDelivery.criteria = "The CSV contains all 33 filtered member IDs in order.";
  const modelSeat = draftForDelivery.team.nodes.find(seat => seat.id === "worker-2");
  modelSeat.settings = {harness: "codex", provider: "chatgpt", model: "gpt-apollo-delivery"};
  const projectCheck = "verify-export@1.0.0";
  draftForDelivery.team.nodes.find(seat => seat.id === "reviewer-4").tools = [projectCheck];
  const imported = await api("update", draftForDelivery);
  const refreshPreview = issueFileCli();
  await click("#issue-import");
  await value("#issue-document", JSON.stringify(revisedIssue));
  await click("#issue-preview");
  await wait(text("#issue-result-heading") + " === 'Refresh the linked issue'");
  assert.equal((await issueFacts())["Preview SHA-256"], refreshPreview.preview_digest);
  assert.equal((await issueFacts())["Previous snapshot SHA-256"], storedSource.source_sha256);
  await click("#issue-apply");
  await wait(text("#issue-result-heading") + " === 'Saved source refreshed' && !" + find("#issue-close") + ".disabled");
  assert.deepEqual(await api("get", {id: issueAssignment}), imported);
  assert.deepEqual(intakeCli("--assignment", issueAssignment).source, refreshPreview.source);
  await key("Escape", 27);

  const definition = path.join(fixture, "delivery-check.json");
  await fs.writeFile(definition, JSON.stringify({ref: projectCheck, description: "Verify all filtered member IDs",
    commit: head, script: "delivery-check.py", paths: [exportPath],
    limits: {timeout_seconds: 5, output_bytes: 4096, work_bytes: 65536, work_entries: 16}}));
  const check = JSON.parse(cli("tool", "prepare-project", "--definition", definition));
  cli("tool", "approve", check.digest);
  const deliveryDraft = {jobs: [
    {id: "edit-export", seat: "worker-2", kind: "edit", paths: [exportPath], write_paths: [exportPath],
      instruction: "Make the CSV contain every filtered member."},
    {id: "verify-delivery", seat: "reviewer-4", kind: "tool", candidate: true, tool: projectCheck,
      input: {}, needs: ["edit-export"], instruction: "Verify that the combined CSV has each member in order."},
  ], review: {authors: ["edit-export"], reviewer: "reviewer-4", criteria: [
    {id: "member-ids", requested: imported.criteria, evidence: ["verify-delivery"]},
  ]}};
  const deliveryRun = await approve(deliveryDraft, imported);
  await click('a[href^="/office?project="]');
  await wait(find("#run-refresh") + " && !" + find("#run-picker") + ".hidden");
  await choose(deliveryRun);
  await control('[data-control="start"]');
  const deliveryStatus = await until(async () => {
    const result = await runApi("status", {id: deliveryRun.id});
    return ["completed", "failed", "blocked", "interrupted"].includes(result.state) && result;
  }, "delivery fixture to close");
  assert.equal(deliveryStatus.state, "completed", JSON.stringify(deliveryStatus.jobs));
  await wait(text("#run-state") + " === 'Completed'");
  await reveal("#run-tools");
  await click('[data-focus-key="compare-candidate"]');
  await wait(find("[data-decision-method]"));
  await value("[data-decision-method]", "ranked");
  await js("document.querySelector('[data-decision-method]').dispatchEvent(new Event('change'))");
  await value("[data-ballot-mode]", "reports");
  await js("document.querySelector('[data-ballot-mode]').dispatchEvent(new Event('change'))");
  await wait("document.querySelector('[data-margin]').offsetWidth > 0");
  await js("Array.from(document.querySelectorAll('#dialog-body label')).find(el=>el.textContent.includes('reverse order')).querySelector('input').click()");
  await wait("Array.from(document.querySelectorAll('#dialog-body button')).some(el=>el.textContent==='Prepare reversed ballot input' && !el.hidden)");
  await key("Escape",27);
  await click('#inspector [data-focus-key="review"]');
  await wait(text("#dialog-body") + "?.includes('Combined candidate')");
  assert.equal(await js("Boolean(" + find(".issue-exports") + ")"), false);
  const ready = await runApi("review", {id: deliveryRun.id});
  const proof = await runApi("progress-receipt", {id: deliveryRun.id});
  assert.equal(proof.candidate_tree, ready.handoff.delivery.target);
  await reveal("#review-evidence");
  await click('#dialog-body [data-focus-key="recheck-evidence"]');
  await wait(text("#dialog-body") + "?.includes(" + JSON.stringify(proof.id) + ")");
  const exportArgs = {id: deliveryRun.id, handoff: ready.handoff_id};
  assert.equal((await response("runs-export-handoff", exportArgs))[0], 400);
  assert.equal((await response("runs-export-patch", exportArgs))[0], 400);
  await value("#dialog-body input:not([type])", "Quinn");
  await value("#dialog-body textarea", "Verified the complete CSV and its unchanged member order.");
  await click("#dialog-body button.primary");
  await wait(find(".issue-exports"));
  assert.equal(await js(text(".issue-paths code")), exportPath);
  assert.equal((await response("runs-export-handoff", {...exportArgs, handoff: "0".repeat(64)}))[0], 400);
  assert.equal((await response("runs-export-handoff", exportArgs, other))[0], 400);
  assert.equal((await response("runs-export-patch", exportArgs, other))[0], 400);
  await capture("apollo-cast-approved-exports");

  const downloads = path.join(fixture, "downloads");
  await fs.mkdir(downloads);
  await send("Browser.setDownloadBehavior", {behavior: "allow", downloadPath: downloads});
  const artifact = async name => until(async () => {
    try { return await fs.readFile(path.join(downloads, name)); }
    catch (error) { if (error.code !== "ENOENT") throw error; }
  }, "download " + name);
  const [summaryButton, patchButton] = [".issue-exports button:first-child", ".issue-exports button:nth-child(2)"];
  await focus(summaryButton);
  await key("Enter", 13);
  const summary = await artifact("apollo-handoff-" + ready.handoff_id.slice(0, 12) + ".md");
  assert.deepEqual(summary, cli("review", deliveryRun.id, "--export-handoff", ready.handoff_id));
  assert.match(summary.toString(), /Verified criteria/);
  assert.ok(!summary.includes(exportPath));
  await click(patchButton);
  const patchName = "apollo-" + ready.handoff.delivery.id.slice(0, 12) + ".patch";
  const patch = await artifact(patchName);
  assert.deepEqual(patch, cli("review", deliveryRun.id, "--export-patch", ready.handoff_id));
  assert.ok(patch.includes("membre café") && patch.includes(exportPath));
  assert.equal(JSON.parse(cli("patch-check", path.join(downloads, patchName))).target, ready.handoff.delivery.target);

  // A browser left on the approved screen still has to reverify current project inputs at download.
  const updated = await api("update", {...imported, criteria: imported.criteria + " Preserve the CSV header."});
  await click(summaryButton);
  await wait(text(".issue-exports [role=status]") + "?.includes('requires a current approved')");
  await click(patchButton);
  await wait(text(".issue-exports [role=status]") + "?.includes('requires a current approved')");
  assert.equal((await fs.readdir(downloads)).length, 2);
  await key("Escape", 27);
  await click('#inspector [data-focus-key="review"]');
  await wait(text("#dialog-body") + "?.includes('stale assignment revision')");
  assert.equal(await js(text(".review-overview > h3")), "Changed files");
  assert.equal(await js(text(".review-overview > p:first-of-type")), exportPath);
  assert.equal(await js(text(".review-overview > p:last-of-type")), "1 passed with receipts");
  assert.match(await js(text(".handoff-status")), /Review blocked.*stale assignment revision/);
  assert.equal(await js(find("#dialog-body button.primary") + " === null"), true);
  await js("Array.from(document.querySelectorAll('#dialog-body button')).find(button => " +
    "button.textContent === 'Amend reviewed candidate').click()");
  const amendment = structuredClone(deliveryDraft);
  amendment.jobs[0].paths.push("members.csv");
  amendment.jobs[0].instruction = "Read the committed member list and export every filtered member.";
  await value("#dialog-body textarea", JSON.stringify(amendment));
  await click("#dialog-body button.primary");
  await wait(text("#dialog-title") + " === 'Amendment preview'");
  const changes = '[data-amendment-job="edit-export"] details:first-of-type';
  await click(changes + " summary");
  assert.match(await js(text(changes)), /Make the CSV contain every filtered member/);
  assert.match(await js(text(changes)), /Read the committed member list and export every filtered member/);
  assert.match(await js(text(changes)), /members\.csv/);
  assert.doesNotMatch(await js(text(changes)), /membre café/);
  assert.equal(await detailText("Previous Git commit"), head);
  assert.equal(await detailText("New Git commit"), head);
  assert.equal(await detailText("Previous assignment revision"), String(imported.revision));
  assert.equal(await detailText("New assignment revision"), String(updated.revision));
  await capture("apollo-cast-csv-amendment-inputs");
  await focus(".handoff-status button");
  await key("Enter", 13);
  assert.equal(await js("document.activeElement.textContent"), "Approve the successor");
  await click("#dialog-body button.primary");
  await wait(text("#notice") + "?.includes('Approved the successor')");
  const successor = await js(find("#run-select") + ".value");
  assert.equal((await runApi("status", {id: successor})).parent, deliveryRun.id);
  await choose(deliveryRun);
  await wait(text("#inspector h2") + " === 'A successor run was approved.'");
  const original = '#inspector [data-focus-key="review"]';
  assert.match(await js(text(original)), /View original review handoff/);
  await focus(original);
  await key("Enter", 13);
  await wait(text("#dialog-body") + "?.includes('This historical handoff has a successor')");
  assert.equal(await detailText("Decision note"), "Verified the complete CSV and its unchanged member order.");
  assert.match(await js(text(".handoff-status")), /Candidate accepted/);
  assert.match(await js(text(".review-overview")), /1 passed with receipts/);
  assert.doesNotMatch(await js(text("#dialog-body")), /Record a human decision|Amend reviewed candidate|Approved exports/);
  await reveal("#review-evidence");
  assert.match(await js(text("#review-evidence")), /Criterion evidence.*Receipt for verify-delivery/s);
  await reveal("#review-evidence > details:last-child");
  assert.equal(await detailText("Digest"), ready.handoff_id);
  await closeReview();
  const originalEvents = await runApi("status", {id: deliveryRun.id});
  await click("#replay-toggle");
  await value("#replay-frame", originalEvents.events.findIndex(item => item.kind === "run-superseded"));
  assert.equal(await js(text("#inspector h2")), "A successor run was approved.");
  assert.equal(await js(find(original) + " === null"), true);
  await click("#replay-toggle");
  await reveal("#office-details");
  const nextRun = '#run-details [data-focus-key="successor"]';
  await focus(nextRun);
  assert.equal(await js("document.activeElement.matches(" + literal(nextRun) + ")"), true, "focus the successor before polling");
  const observedDetails = await js(text("#run-details"));
  await wait(text("#run-details") + " !== " + literal(observedDetails));
  assert.equal(await js("document.activeElement.matches(" + literal(nextRun) + ")"), true, "retain successor focus through polling");
  await key("Enter", 13);
  await wait(find("#run-select") + ".value === " + literal(successor));
  await wait("document.activeElement.id === 'work-title'");
  await control('[data-control="start"]');
  await wait(text("#inspector h2") + " === 'Ready for review.'");
  await click("#project-picker");
  await click('#project-choices button[data-project="' + other + '"]');
  await wait(text("#project-name") + " === 'Release studio'");
  await wait(text("#empty-title") + " === 'Set up your first assignment.'");
  assert.equal(await js(find("#run-picker") + ".hidden"), true);
  await click("#project-picker");
  await click('#project-choices button[data-project="' + owner + '"]');
  await wait(text("#project-name") + " === 'Export studio'");

  const expanded = await api("create", {title: "Verify coverage across five desks", profile: "Delivery"});
  const extra = expanded.team.nodes.find(seat => seat.role === "worker");
  expanded.team.nodes.push({...extra, id: "local-check", name_mode: "custom", name: "Piper", tools: ["csv-rows@1.0.0"]});
  expanded.team.architecture = {version:1,groups:[
    {id:"outer-room",label:"Fixture room",parent:null,members:[extra.id]},
    {id:"inner-room",label:"Nested room",parent:"outer-room",members:["local-check"]}],edges:[]};
  const castRun = await approve({jobs: [job("check-coverage", "local-check", "Inspect the member identifiers.")]},
    await api("update", expanded));
  await choose(castRun);
  await click("#view-room");
  await wait('Boolean(document.querySelector(\'#markers [data-seat="local-check"]\'))');
  await click("#room-next");
  assert.match(await js(text("#room-hint")), /Seats 5–5 of 5/);
  await click("#room-follow");
  assert.match(await js(text("#room-hint")), /Following activity/);
  for (const replay of [false, true]) {
    if (replay) await click("#replay-toggle");
    await focus("#view-team");
    await key("Enter", 13);
    const piper = '#hierarchy [data-focus-key="local-check"]';
    assert.match(await js(text(piper)), /Worker · local-check/);
    await focus(piper);
    await key("Enter", 13);
    assert.equal(await js("document.activeElement.textContent"), "Piper");
    assert.match(await js(text("#inspector .focus-person small")), /Worker · local-check/);
    await focus("#view-room");
    await key("Enter", 13);
    const laterDesk = '#markers [data-seat="local-check"]';
    assert.match(await js(text("#room-hint")), /Seats 5–5 of 5/);
    assert.equal(await js(find(laterDesk) + '.getAttribute("aria-pressed")'), "true");
    await focus("#inspector .focus-header button");
    await key("Enter", 13);
    assert.equal(await js("document.activeElement.dataset.seat"), "local-check");
    assert.equal(await js(find(laterDesk) + '.getAttribute("aria-pressed")'), "false");
  }

  await click("#replay-toggle");
  await reveal("#roster-filters");
  await js(`(() => {const picker=document.querySelector('#room-group');picker.value='inner-room';picker.dispatchEvent(new Event('change'));})()`);
  await wait("document.querySelectorAll('#markers [data-seat]').length === 1 && !!document.querySelector('#markers [data-seat=local-check]')");
  assert.match(await js(text("#room-hint")), /Nested room.*Display filter only/);
  assert.equal(await js(text("#run-state")), "Approved");
  await click("#view-team");
  assert.equal(await js("document.querySelectorAll('#hierarchy button:not([hidden])').length"),1);
  await js(`(() => {const picker=document.querySelector('#room-group');picker.value='outer-room';picker.dispatchEvent(new Event('change'));})()`);
  assert.equal(await js("document.querySelectorAll('#hierarchy button:not([hidden])').length"),2);
  await js(`(() => {const picker=document.querySelector('#room-group');picker.value='';picker.dispatchEvent(new Event('change'));})()`);
  assert.equal(await js("document.querySelectorAll('#hierarchy button:not([hidden])').length"),5);
  await reveal("#office-switcher");
  await js(`(() => {const picker=document.querySelector('#office-filter');picker.value='active';picker.dispatchEvent(new Event('change'));})()`);
  assert.match(await js(text("#office-filter-summary")), /sessions · last listed states/);
  assert.equal(await js(`Boolean(document.querySelector('#office-cards [data-run="${castRun.id}"]'))`),true);
  await js(`(() => {const picker=document.querySelector('#office-filter');picker.value='all';picker.dispatchEvent(new Event('change'));})()`);
  assert.match(await js(text("#office-cards")), /tasks passed/);
  for (const size of [100, 500]) {
    const large = await api("create", {title: `${size}-seat verification roster`, profile: "Delivery"});
    const worker = large.team.nodes.find(seat => seat.role === "worker");
    for (let index = 5; index <= size; index++) {
      large.team.nodes.push({...worker, id: `worker-${index}`, name_mode: "custom",
        name: `Verification ${String(index).padStart(3, "0")}`});
    }
    large.team.slots = size;
    large.team.next_id = size + 1;
    for (const seat of large.team.nodes) seat.tools = [registered.registered];
    const saved = await api("update", large);
    const rosterRun = await approve({jobs: saved.team.nodes.map(seat => ({
      id: `check-${seat.id}`, seat: seat.id, kind: "tool", tool: registered.registered,
      instruction: "Verify the export option remains available.", input: {before: ["--export"], after: ["--export"]},
    }))}, saved);
    if (size === 500) {
      appendTraceRecords(rosterRun.id, "control-stale", 515);
      await holdReply("status", rosterRun.id);
    }
    await choose(rosterRun);
    if (size === 500) {
      await replyPaused();
      assert.equal(await js(find("#stage-mode") + ".hidden"), true);
      assert.equal(await js(text("#connection")), "Reading recorded history…");
      assert.equal(await js(find("#replay-toggle") + '.getAttribute("aria-disabled")'), "true");
      assert.equal(await js(find('[data-control="start"]') + '.getAttribute("aria-disabled")'), "false");
      await releaseReply();
      await wait(text("#connection") + " === ''");
      await click("#replay-toggle");
      assert.equal(await js(find("#replay-frame") + ".max"), "515");
      await click("#replay-toggle");
    }
    await reveal("#office-details");
    assert.equal(await js(text("#capacity-roster")), `${size} seats · ${size} planned jobs`);
    assert.equal(await js(text("#capacity-run")), `0 / ${size} occupied`);
    assert.equal(await js(text("#capacity-effective")), "0 / 2 occupied");
    await click('[data-control="start"]');
    assert.equal(await detailText("Maximum concurrent attempts"), "2");
    await key("Escape", 27);
    await wait("document.activeElement.dataset.control === 'start' && !document.querySelector('#inspect-dialog').open");
    await click("#view-room");
    assert.equal(await js("document.querySelector('#markers').children.length"), 4);
    await reveal("#roster-filters");
    await focus("#seat-search");
    await value("#seat-search", `worker-${size}`);
    assert.equal(await js(text("#seat-matches")), `1 of ${size} team members match`);
    assert.equal(await js("document.querySelectorAll('#hierarchy button:not([hidden])').length"), 1);
    assert.equal(await js("document.querySelectorAll('#hierarchy button').length"), size);
    const last = `#hierarchy [data-focus-key="worker-${size}"]`;
    await js(`window.seatBeforePoll = ${find(last)}; window.seatClock = ${find("#stage-time")}.dateTime`);
    await wait(find("#stage-time") + ".dateTime !== window.seatClock");
    assert.equal(await js(`${find(last)} === window.seatBeforePoll`), true, "reuse the filtered hierarchy nodes");
    assert.equal(await js("document.activeElement.id"), "seat-search", "preserve search input focus through polling");
    await key("Enter", 13);
    assert.equal(await js("document.activeElement.textContent"), `Verification ${size}`);
    assert.match(await js(text("#inspector")), new RegExp(`check-worker-${size}`));
    await click("#view-room");
    assert.equal(await js("document.querySelector('#markers').children.length"), 4);
    assert.equal(await js(find(`[data-seat="worker-${size}"]`) + '.getAttribute("aria-pressed")'), "true");
    await value("#seat-search", "no such seat");
    assert.equal(await js(text("#seat-matches")), `0 of ${size} team members match`);
    await value("#seat-search", "");
    assert.equal(await js("document.querySelectorAll('#hierarchy button:not([hidden])').length"), size);
    if (size === 500) {
      await value("#seat-search", "verification 49");
      await click('#hierarchy [data-focus-key="worker-499"]');
      await capture("apollo-cast-office-500-seats");
      await js(`window.officeOnlineFetch = window.fetch;
        window.fetch = (url, ...args) => url === '/api/runs-status' ? Promise.reject(Error('Disconnected')) :
          window.officeOnlineFetch(url, ...args)`);
      await reveal("#office-switcher");
      await click("#run-refresh");
      await wait(text("#stage-mode") + " === 'Last observed state'");
      assert.equal(await js(text("#connection")), "Connection lost. Refresh runs to reconnect.");
      assert.equal(await js(find('[data-control="start"]') + '.getAttribute("aria-disabled")'), "true");
      assert.equal(await js(find('[data-control="start"]') + '.getAttribute("aria-describedby")'), "connection");
      await js("window.fetch = window.officeOnlineFetch");
      await reveal("#office-switcher");
      await click("#run-refresh");
      await wait(find("#stage-mode") + "?.hidden");
      assert.equal(await js(text("#connection")), "");
    }
  }

  await choose({id});
  await click("#view-room");
  await send("Emulation.setDeviceMetricsOverride", {width: 390, height: 844, deviceScaleFactor: 1, mobile: true});
  await send("Emulation.setEmulatedMedia", {features: [{name: "prefers-reduced-motion", value: "reduce"}]});
  assert.equal(await js("matchMedia('(prefers-reduced-motion: reduce)').matches"), true);
  await click("#replay-toggle");
  await value("#replay-frame", handoffStep - 1);
  const rook = find('[data-seat="worker-3"]');
  const desk = await js(rook + ".style.cssText");
  await click("#replay-next");
  assert.equal(await js(rook + ".style.cssText"), desk);
  assert.match(await js(text("#replay-caption")), /Prepared inputs for validate-export/);
  await focus("#view-trace");
  await key("Enter", 13);
  await wait(find("#trace-content") + ".hidden === false");
  assert.equal(await js("document.activeElement.id"), "trace-title");
  assert.equal(await js("document.documentElement.scrollWidth === window.innerWidth"), true);
  await focus('#trace-events [data-kind="dependency-handoff"] button');
  await key("Enter", 13);
  await wait(text("#dialog-body pre") + "?.includes('33')");
  await key("Escape", 27);
  await wait("document.activeElement.textContent === 'Open original receipt ↗'");
  await click("#view-room");
  await click("#replay-toggle");
  await focus("#view-team");
  await key("Enter", 13);
  assert.equal(await js(find("#hierarchy") + ".hidden"), false);
  await focus('#hierarchy [data-focus-key="worker-3"]');
  await key("Enter", 13);
  assert.equal(await js("document.activeElement.textContent"), "Rook");
  assert.equal(await js("document.documentElement.scrollWidth === window.innerWidth"), true);
  await capture("apollo-cast-office-mobile");
  await click("#inspector .focus-header button");
  assert.equal(await js("document.activeElement.dataset.focusKey"), "worker-3");
  await send("Page.reload");
  await wait(text("#run-state") + " === 'Completed' && " + find("#view-team") + '?.getAttribute("aria-pressed") === "true"');
  assert.equal(await js(find("#view-team") + '.getAttribute("aria-pressed")'), "true");
  await click("#view-room");
  assert.equal(await js("localStorage.getItem('office-view')"), "room");
  await send("Page.addScriptToEvaluateOnNewDocument", {source: `
    const getContext = HTMLCanvasElement.prototype.getContext;
    HTMLCanvasElement.prototype.getContext = function(kind, ...options) {
      return kind === "2d" ? null : getContext.call(this, kind, ...options);
    };
  `});
  await send("Page.reload");
  await wait(text("#run-state") + " === 'Completed' && " + find("#view-room") + "?.disabled");
  assert.equal(await js(find("#room-surface") + ".hidden"), true);
  assert.equal(await js(find("#view-room") + ".disabled"), true);
  assert.equal(await js("localStorage.getItem('office-view')"), "room");
  await focus('#hierarchy [data-focus-key="worker-3"]');
  await key("Enter", 13);
  assert.equal(await js("document.activeElement.textContent"), "Rook");
  await reveal("#recent-activity");
  await click('#inspector .activity-row button');
  await wait(text("#dialog-body pre") + "?.includes('33')");
  await key("Escape", 27);
  await choose(lateRun);
  assert.equal(await js(find('[data-control="start"]') + '.getAttribute("aria-disabled")'), "false");

  // Seed only the rare interruption events into independent disposable runs.
  for (const cancelling of [false, true]) {
    const jobId = cancelling ? "replay-cancellation" : "replay-interruption";
    const projected = await approve({jobs: [job(jobId, "worker-2", "Check the fixture IDs.")]});
    const seed = `import sys
from pathlib import Path
sys.path.insert(0, ${literal(root)})
from run_engine import journal
run, job = sys.argv[1:]
with journal.connection(Path(${literal(project)}), write=True) as db:
    journal.event(db, run, "run-started")
    attempt = journal.unique_id("a")
    journal.event(db, run, "attempt-started", job=job, attempt=attempt, seat="worker-2")
${cancelling ? '    journal.event(db, run, "control-accepted", action="cancel")\n' : ""}
    journal.event(db, run, "control-unknown", action="recover", attempts=[attempt],
                  reason="Process-tree exit could not be verified for the listed attempts")
`;
    exec(python, ["-I", "-B", "-c", seed, projected.id, jobId]);
    await choose(projected);
    await click("#replay-toggle");
    const eventLog = await runApi("status", {id: projected.id});
    await value("#replay-frame", eventLog.events.length - 1);
    assert.equal(await js(text("#run-state")), cancelling ? "Cancelling" : "Interrupted");
    assert.ok((await js(text("#inspector"))).includes("Process-tree exit could not be verified"));
  }
  await holdReply("status");
  await reveal("#office-switcher");
  await click("#run-refresh");
  await replyPaused();
  await choose(lateRun);
  assert.equal(await js("window.officeTestReply.signal.aborted"), true);
  await releaseReply();
  assert.equal(await js(find("#run-select") + ".value"), lateRun.id);

  await holdReply("status");
  await reveal("#office-switcher");
  await click("#run-refresh");
  await replyPaused();
  await js(`window.addEventListener("pagehide", () => {
    sessionStorage.setItem("office-test-pagehide", String(window.officeTestReply.signal.aborted));
  }, {once: true})`);
  await send("Page.reload");
  await wait("sessionStorage.getItem('office-test-pagehide') === 'true' && " +
    text("#run-details") + "?.includes(" + literal(lateRun.id) + ")");
  assert.equal(await js(text("#run-state")), "Approved");
  await reveal("#live-inbox");
  await reveal("#inbox-history");
  const taskRun = await runApi("status", {id:lateRun.id});
  const target = taskRun.plan.assignment.seats.find(seat => seat.id === taskRun.task.current.agent);
  const recipient = target.display_name || target.name;
  assert.equal(await js(text("#inbox-heading")), "Message " + recipient);
  assert.equal(await js(find("#inbox-draft") + '.getAttribute("aria-label")'), "Message to " + recipient);
  assert.equal(await js(text("#inbox-boundary")), "");
  await wait(text("#inbox-state") + " === 'No messages waiting'");
  assert.equal(await js(find("#inbox-send") + ".disabled"),true);
  await value("#inbox-draft","界".repeat(3000));
  await wait(text("#inbox-boundary") + "?.includes('8,192 UTF-8 bytes')");
  assert.equal(await js(find("#inbox-other") + ".disabled"),true);
  await value("#inbox-draft","Check the older reader too.");
  assert.equal(await js(text("#inbox-boundary")), "");
  assert.equal(await js(find("#inbox-other") + ".disabled"),false);
  await click("#inbox-other");
  await wait(text("#inbox-messages") + "?.includes('Check the older reader too.')");
  assert.equal(await js(text("#run-state")), "Approved");
  await value("#inbox-draft","Keep the original flag.");
  await click("#inbox-send");
  await wait(text("#inbox-state") + " === '2 waiting'");
  await value("#inbox-draft","An unsent follow-up");
  await send("Page.reload");
  await wait(find("#inbox-draft") + "?.value === 'An unsent follow-up'");
  await reveal("#live-inbox");
  await reveal("#inbox-history");
  await wait(text("#inbox-state") + " === '2 waiting'");
  await click("#inbox-view");
  await wait(text("#inbox-state") + " === 'Saved messages in arrival order'");
  assert.match(await js(text("#inbox-messages")), /older reader.*original flag/s);
  await click("#inbox-work summary");
  await wait(text("#inbox-requirements") + "?.includes('Keep the original flag.')");
  await click("#inbox-memory summary");
  await wait(text("#inbox-memory-status") + "?.includes('selected for preview')");
  await value("#inbox-note", "Retain existing exports for older readers.\n<script>alert(1)</script>");
  await click("#inbox-save");
  await wait(text("#inbox-notes") + "?.includes('Retain existing')");
  await click("#inbox-notes input");
  await click("#inbox-preview");
  await wait(text("#inbox-preview-text") + "?.includes('Retain existing')");
  await click("#inbox-compact");
  await wait(text("#inbox-memory-status") + "?.includes('Context saved')");
  await click("#inbox-view");
  await wait(text("#inbox-state") + " === '2 waiting'");
  for (const [index, message] of ["Inspect parser fixture.", "Inspect parser fixture for CSV.", "Inspect parser fixture again."].entries()) {
    await value("#inbox-draft", message);
    await click("#inbox-other");
    await wait(text("#inbox-state") + " === '" + (3+index) + " waiting'");
  }
  await wait(text("#inbox-groups") + "?.includes('Review 2 related follow-ups')");
  // Opening a group during an automatic refresh keeps the review and its focus.
  await holdReply("inbox", null, "tasks");
  await replyPaused();
  await focus("#inbox-groups summary");
  await click("#inbox-groups summary");
  await releaseReply();
  assert.equal(await js(find("#inbox-groups details") + ".open"), true);
  assert.equal(await js("document.activeElement === " + find("#inbox-groups summary")), true);
  assert.doesNotMatch(await js(text("#inbox-groups")), /again/i);
  await js(find("#inbox-groups") + ".scrollIntoView({block:'center',behavior:'instant'})");
  await capture("apollo-cast-office-follow-ups");
  await send("Emulation.setDeviceMetricsOverride", {width:305, height:844, deviceScaleFactor:1, mobile:true});
  await noControlOverflow("#live-inbox");
  assert.equal(await js(find("#inbox-mode") + '.getAttribute("aria-label")'), "Send mode");
  assert.equal(await js(text("#inbox-controls label span")), "Mode");
  await send("Emulation.setDeviceMetricsOverride", {width:390, height:844, deviceScaleFactor:1, mobile:true});
  await click("#inbox-groups button");
  await wait(text("#inbox-receipt") + "?.includes('Moved to Steer')");
  await reveal("#office-details");
  await reveal("#task-continuity");
  await wait(text("#task-continuity") + "?.includes('Configure recurrence')");
  const taskId = (await runApi("status", {id: lateRun.id})).task.current.id;
  const beforeImport = await api("tasks-context", {id: taskId});
  await click("#note-exchange summary");
  await wait(find("#note-exchange fieldset input") + " !== null");
  assert.equal(await js(find("#note-export") + ".disabled"), true);
  await click("#note-exchange fieldset input");
  await click("#note-export");
  await wait(find("#note-exported") + "?.hidden === false");
  const markdown = await js(find("#note-exported") + ".value");
  assert.match(markdown, /\[Note 1\]\(#note-1\)/);
  assert.match(markdown, /\n {4}<script>alert\(1\)<\/script>/);
  await value("#note-import-markdown", markdown);
  await click("#note-import");
  await wait(text("#note-import-preview") + "?.includes('Save import proposal')");
  await click("#note-import-preview summary");
  assert.match(await js(text("#note-import-preview pre")), /<script>alert\(1\)<\/script>/);
  assert.equal(await js(find("#note-import-preview script") + " === null"), true);
  assert.deepEqual((await api("tasks-note-exchange", {id: taskId})).proposals, []);
  await click("#note-import-preview button");
  await wait(text("#task-continuity [role=status]") + "?.includes('Note import proposal saved')");
  assert.match(await js(text("#note-exchange")), /Recent import proposals/);
  assert.deepEqual(await api("tasks-context", {id: taskId}), beforeImport);
  await click("#project-attention summary");
  await wait(text("#attention-status") + "?.includes('Project snapshot')");
  await wait(text("#attention-items") + "?.includes('Open messages')");
  await js(find("#project-attention") + ".scrollIntoView({block:'start',behavior:'instant'})");
  await capture("apollo-cast-office-attention");
  await value("#attention-filter", "inbox");
  await wait(find("#attention-items .attention-row:not([hidden])[data-kind=inbox]") + " !== null");
  assert.equal(await js(find("#attention-items .attention-row:not([hidden]):not([data-kind=inbox])") + " === null"), true);
  await click("#attention-refresh");
  await wait(text("#attention-status") + "?.includes('Project snapshot')");
  assert.equal(await js(find("#attention-filter") + ".value"), "inbox");
  await value("#attention-filter", "all");
  await click("#project-attention summary");
  await js(`(() => {
    const input = document.querySelector('#inbox-draft'), mode = document.querySelector('#inbox-mode');
    mode.value = 'collect';
    mode.dispatchEvent(new Event('change'));
    for (const fragment of ['Keep compatibility with', 'the previous client.']) {
      input.value = fragment;
      input.dispatchEvent(new Event('input'));
      document.querySelector('#inbox-send').click();
    }
    document.querySelector('#inbox-finish').click();
  })()`);
  await wait(text("#inbox-groups") + "?.includes('collected together')");
  assert.match(await js(text("#inbox-groups")), /compatibility.*previous client/s);
  await value("#inbox-mode", "steer");
  await value("#inbox-draft", "Tell me why first, then add the fixture note.");
  await click("#inbox-send");
  await wait(text("#inbox-requirements") + "?.includes('An answer is due before this task can make changes.')");
  assert.deepEqual((await api("tasks-requirements", {id:taskId})).answers, []);
  const recordOperatorReply = () => js(`[...${find("#inbox-requirements")}.querySelectorAll("button")]
    .find(button => button.textContent === "Record an operator reply").click()`);
  await recordOperatorReply();
  const operatorReply = "The fixture keeps the original parser flag for older callers.";
  await value("#inbox-reply-editor textarea", operatorReply);
  await holdReply("requirements", null, "tasks");
  await click("#inbox-reply-editor button");
  await replyPaused();
  await recordOperatorReply();
  assert.equal(await js(find("#inbox-reply-editor textarea") + ".readOnly"), true);
  assert.equal(await js(find("#inbox-reply-editor button") + ".disabled"), true);
  await releaseReply();
  await wait(text("#inbox-receipt") + "?.includes('Operator reply published locally.')");
  await wait(text("#inbox-requirements") + "?.includes(" + literal("Answer · " + operatorReply) + ")");
  const [savedReply] = (await api("tasks-requirements", {id:taskId})).answers;
  assert.equal(savedReply.state, "published-locally");
  assert.equal(savedReply.text, operatorReply);
  assert.equal(savedReply.partial, true);

  await wait(text("#inbox-scoped-summary") + " === 'Memory'");
  assert.equal(await js(find("#inbox-scoped-memory") + ".open"), false);
  await value("#inbox-draft", "Remember this detail and change the parser.");
  assert.equal(await js(find("#inbox-remember") + ".hidden"), true);
  const chatMemory = "Older readers still use the original flag.";
  const rememberDraft = "Remember that " + chatMemory;
  await value("#inbox-draft", rememberDraft);
  await wait(find("#inbox-remember-save") + "?.disabled === false");
  await focus("#inbox-remember-save");
  await key("Enter", 13);
  await wait(text("#inbox-scoped-status") + " === 'Memory updated · This chat'");
  assert.equal(await js(find("#inbox-draft") + ".value"), "");
  assert.equal(await js(find("#inbox-send") + ".disabled"), true);
  assert.equal(await js(find("#inbox-scoped-memory") + ".open"), false);
  const auto = () => api("tasks-context", {id:taskId, scope:"auto"});
  const chatStored = await auto();
  assert.equal(chatStored.total, 1);
  assert.equal(chatStored.notes[0].scope, "session");
  assert.equal(chatStored.notes[0].body, chatMemory);
  await js(find("#inbox-draft") + ".scrollIntoView({block:'center',behavior:'instant'})");
  await capture("apollo-cast-office-memory-mobile");

  await value("#inbox-draft", rememberDraft);
  await wait(find("#inbox-remember-save") + "?.disabled === false");
  await holdReply("note", null, "tasks");
  await click("#inbox-remember-save");
  await replyPaused();
  assert.equal(await js(text("#inbox-scoped-status")), "");
  await value("#inbox-draft", "Keep typing while the save finishes.");
  await releaseReply();
  await wait(text("#inbox-scoped-status") + " === 'Memory already saved · This chat'");
  assert.equal(await js(find("#inbox-draft") + ".value"), "Keep typing while the save finishes.");
  assert.equal((await auto()).total, 1);
  await wait(find("#inbox-remember-scope") + "?.disabled === false");

  const projectMemory = "The compatibility test checks the exact reader behavior.";
  await value("#inbox-draft", "Remember this: " + projectMemory);
  await click("#inbox-remember-scope");
  assert.equal(await js(find("#inbox-scoped-scope") + ".value"), "session");
  assert.equal(await js(find("#inbox-scoped-text") + ".value"), projectMemory);
  await value("#inbox-scoped-scope", "folder");
  assert.equal(await js(find("#inbox-scoped-folder-field") + ".hidden"), false);
  await value("#inbox-scoped-scope", "general");
  assert.equal(await js(find("#inbox-scoped-general") + ".hidden"), false);
  await send("Emulation.setDeviceMetricsOverride", {width:305, height:844, deviceScaleFactor:1, mobile:true});
  await noControlOverflow("#inbox-scoped-memory");
  await send("Emulation.setDeviceMetricsOverride", {width:390, height:844, deviceScaleFactor:1, mobile:true});
  await value("#inbox-scoped-scope", "project");
  await click("#inbox-scoped-save");
  await wait(text("#inbox-scoped-status") + " === 'Memory updated · This project'");
  assert.equal(await js(find("#inbox-draft") + ".value"), "");
  await wait(text("#inbox-scoped-summary") + " === 'Memory · 2'");
  const projectStored = (await auto()).notes.find(item => item.scope === "project");
  assert.equal(projectStored.body, projectMemory);
  const projectMemoryRow = "#inbox-scoped-list details:has(summary)";
  const memoryAction = (prefix, label) => js(`(() => {
    const row = [...document.querySelectorAll(${literal(projectMemoryRow)})]
      .find(item => item.querySelector("summary").textContent.startsWith(${literal(prefix)}));
    const target = label => [...row.querySelectorAll("button")].find(button => button.textContent === label);
    if (!row.open) row.querySelector("summary").click();
    target(${literal(label)}).click();
  })()`);
  await memoryAction("This project", "Edit");
  assert.equal(await js(find("#inbox-scoped-scope") + ".disabled"), true);
  const updatedMemory = "The independent compatibility check covers old readers.";
  await value("#inbox-scoped-text", updatedMemory);
  assert.equal(await js(text("#inbox-scoped-status")), "");
  await click("#inbox-scoped-save");
  await wait(text("#inbox-scoped-status") + " === 'Memory updated · This project'");
  assert.equal((await auto()).notes.find(item => item.id === projectStored.id).body, updatedMemory);

  // Continue a chat directly from its memory without picking a task or copying note IDs.
  const linkedAssignment = taskRun.plan.assignment;
  const originalDraft = await api("plan-draft", {assignment:linkedAssignment.id});
  await api("plan-draft-save", {assignment:linkedAssignment.id, revision:linkedAssignment.revision,
    draft_revision:originalDraft.draft?.revision || 0, spec:{jobs:[{id:"check-chat", kind:"harness",
      seat:taskRun.task.current.agent, instruction:"Review compatibility notes.", paths:[]}]}});
  await click("#inbox-scoped-plan");
  await wait(text("#plan-result") + "?.includes(" + literal(taskId) + ")");
  await reveal("#preview-memory");
  assert.match(await js(text("#preview-memory")), new RegExp(chatMemory));
  assert.match(await js(text("#preview-memory")), new RegExp(updatedMemory));
  await click("#plan-dialog .dialog-close");
  assert.equal((await runApi("status", {id:lateRun.id})).task.active_run,lateRun.id);

  const memoryDraft = await api("create", {title:"Explain compatibility evidence", profile:"Delivery"});
  const memoryWorker = memoryDraft.team.nodes.find(seat => seat.role === "worker");
  memoryWorker.context_override = {mode:"replace", inputs:["assignment_note"]};
  const memoryAssignment = await api("update",memoryDraft);
  const memorySpec = {jobs:[{id:"explain-compatibility",seat:memoryWorker.id,kind:"harness",
    instruction:"Summarize the approved compatibility evidence.",paths:[]}]};
  const frozenMemory = await runApi("plan", {assignment:memoryAssignment.id, revision:memoryAssignment.revision, spec:memorySpec});
  assert.equal(frozenMemory.plan.task, undefined);
  assert.equal(frozenMemory.plan.task_memory.owner, memoryWorker.id);
  assert.ok(frozenMemory.plan.memory_notes.some(item => item.body === updatedMemory && item.scope === "project"));
  await click("#plan-open");
  await wait(`[...${find("#assignment-select")}.options].some(item => item.value === ${literal(memoryAssignment.id)})`);
  await js(`(() => {
    const picker = ${find("#assignment-select")};
    picker.value = ${literal(memoryAssignment.id)};
    picker.dispatchEvent(new Event("change", {bubbles:true}));
  })()`);
  await reveal("#plan-custom");
  await value("#plan-spec", JSON.stringify(memorySpec));
  await click("#plan-preview");
  await reveal("#preview-memory");
  await reveal("#preview-memory > details");
  assert.match(await js(text("#preview-memory")), /This project.*Jobs · explain-compatibility/s);
  assert.match(await js(text("#preview-memory")), new RegExp(updatedMemory));
  assert.doesNotMatch(await js(text("#preview-memory")), new RegExp(chatMemory));
  await click("#plan-dialog .dialog-close");

  const outside = "Confirm fixture records against the prior run.";
  const memoryBeforeRefresh = await auto();
  const queuedMemory = await api("tasks-note", {id:taskId, scope:"project", revision:memoryBeforeRefresh.revision, text:outside});
  await click("#inbox-scoped-refresh");
  await wait(text("#inbox-scoped-list") + "?.includes(" + literal(outside) + ")");
  await memoryAction("This project · " + outside, "Forget");
  await memoryAction("This project · " + outside, "Confirm forget");
  await wait(text("#inbox-scoped-status") + " === 'Memory forgotten · This project'");
  assert.ok((await auto()).notes.every(item => item.id !== queuedMemory.id));
  await memoryAction("This project · " + updatedMemory, "Forget");
  await memoryAction("This project · " + updatedMemory, "Confirm forget");
  await wait(text("#inbox-scoped-summary") + " === 'Memory · 1'");

  // Lose a reply after the server has accepted the message, then reload the tab.
  const sendRequests = () => requests.filter(address => address === url.origin + "/api/tasks-send").length;
  const inboxMessages = async () => (await api("tasks-inbox", {id:taskId})).messages;
  const retrySend = "#inbox-retry-send", recover = "#inbox-recover";
  const retryReady = `${find(retrySend)}?.matches('button:not([hidden]):enabled')`;
  const unconfirmed = "Keep the first saved compatibility receipt.";
  const freshDraft = "Review the second compatibility example.";
  await value("#inbox-mode", "steer");
  await holdReply("send", null, "tasks");
  await value("#inbox-draft", unconfirmed);
  await click("#inbox-other");
  await replyPaused();
  const previousReceipt = (await inboxMessages()).find(item => item.text === unconfirmed);
  assert.ok(previousReceipt?.client_request);
  const beforeReload = sendRequests();
  const previousDocument = await js("performance.timeOrigin");
  await send("Page.reload");
  await wait(`performance.timeOrigin !== ${previousDocument} && document.readyState === "complete" && ${retryReady} && ${find(retrySend)}.getClientRects().length > 0`);
  await focus(retrySend);
  assert.equal(await js("document.activeElement === " + find(retrySend)), true, "Retry receives focus in the reloaded document");
  await value("#inbox-draft", freshDraft);
  assert.equal(await js("document.activeElement === " + find(retrySend)), true, "Draft changes retain Retry focus");
  assert.equal(await js(find("#inbox-send") + ".disabled && " + find("#inbox-other") + ".disabled"), true);
  await js(find("#inbox-draft") + `.dispatchEvent(new KeyboardEvent("keydown", {key:"Enter", ctrlKey:true}))`);
  assert.equal(await js(find("#inbox-draft") + ".value"), freshDraft);
  assert.match(await js(text("#inbox-boundary")), /resolve earlier sends/);
  assert.equal(sendRequests(), beforeReload);
  await click(retrySend);
  await wait(text("#inbox-receipt") + "?.startsWith('Saved locally')");
  assert.equal(sendRequests(), beforeReload + 1);
  assert.deepEqual((await inboxMessages()).filter(item => item.text === unconfirmed), [previousReceipt]);
  assert.equal(await js(find("#inbox-draft") + ".value"), freshDraft);
  await value("#inbox-mode", "steer");
  await click("#inbox-other");
  await wait(text("#inbox-receipt") + "?.startsWith('Saved locally')");
  assert.equal((await inboxMessages()).filter(item => item.text === freshDraft).length, 1);

  // Leave and return while the first of two serialized messages is still in flight.
  const firstPending = "Read the third compatibility example.";
  const secondPending = "Check the fourth example with its original settings.";
  await holdReply("send", null, "tasks");
  for (const message of [firstPending,secondPending]) {
    await value("#inbox-draft", message);
    await click("#inbox-other");
  }
  await replyPaused();
  const beforeSwitch = sendRequests();
  await choose(failed);
  await choose(lateRun);
  await releaseReply();
  await wait(retryReady);
  assert.equal(await js(text(retrySend)), "Retry in order (1)");
  assert.match(await js(text("#inbox-retry")), /fourth example/);
  assert.equal(sendRequests(), beforeSwitch);
  assert.equal(await js(find("#inbox-stop") + ".disabled"), false);
  await click("#inbox-stop");
  await wait(text("#inbox-receipt") + "?.includes('Stop saved')");
  assert.equal(sendRequests(), beforeSwitch);
  await js(`(() => {
    const confirm = window.confirm;
    window.confirm = () => true;
    try { ${find(recover)}.click(); }
    finally { window.confirm = confirm; }
  })()`);
  assert.equal(await js(find("#inbox-draft") + ".value"), secondPending);
  assert.equal(await js("document.activeElement === " + find("#inbox-draft")), true);
  assert.equal(await js(find(retrySend) + ".hidden"), true);
  const finalMessages = await inboxMessages();
  assert.equal(finalMessages.filter(item => item.text === firstPending).length, 1);
  assert.equal(finalMessages.some(item => item.text === secondPending), false);
  assert.deepEqual(errors, []);
  const edgeExit = bounded(launched.closed, "Edge to exit");
  const closeEdge = send("Browser.close").catch(error => {
    if (socket.readyState === WebSocket.OPEN) throw error;
  });
  const [[code]] = await Promise.all([edgeExit, closeEdge]);
  assert.equal(code, 0, "Edge shut down cleanly");
} catch (error) {
  testError = error;
} finally {
  socket?.close();
  const released = await Promise.allSettled([fs.writeFile(release, ""), fs.writeFile(diagnosticRelease, "")]);
  const stopped = await Promise.allSettled([stop(chromium, "browser"), stop(server, "fixture server")]);
  const errors = [...released, ...stopped].filter(result => result.status === "rejected").map(result => result.reason);
  if (stopped.every(result => result.status === "fulfilled")) {
    try {
      const absolute = await fs.realpath(fixture);
      if (path.dirname(absolute) === temp && path.basename(absolute).startsWith("apollo-office-browser-"))
        await fs.rm(absolute, {recursive: true, force: true, maxRetries: 8, retryDelay: 150});
    } catch (error) {
      errors.push(error);
    }
  }
  if (testError) errors.unshift(testError);
  if (errors.length > 1) throw new AggregateError(errors, "Browser checks and cleanup reported errors");
  if (errors.length) throw errors[0];
}
console.log("PASS scoped grants, durable office flows, 100- and 500-seat rosters, trace, replay, issue intake and approved exports");
