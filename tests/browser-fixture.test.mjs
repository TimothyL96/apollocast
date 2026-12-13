import assert from "node:assert/strict";
import {EventEmitter} from "node:events";
import {PassThrough} from "node:stream";
import path from "node:path";
import test from "node:test";
import {fixtureEnvironment, fixtureCliArgs, parseFixtureUrl, waitForFixtureUrl} from "./browser-fixture.mjs";

const valid = "http://127.0.0.1:43210/?project=fixture#bearer-canary";
function child() {
  return Object.assign(new EventEmitter(), {stdout: new PassThrough(), exitCode: null, signalCode: null});
}

test("fixture environment omits credentials, native settings and inherited Git control", () => {
  const inherited = {Path: "safe-path", SystemRoot: "system", HOME: "private", USERPROFILE: "private",
    ANTHROPIC_API_KEY: "secret", CODEX_HOME: "private", APOLLO_CODEX_EXECUTABLE: "vendor",
    GIT_DIR: "private", GIT_CONFIG_COUNT: "9", GIT_CONFIG_GLOBAL: "private", NODE_OPTIONS: "unsafe"};
  const env = fixtureEnvironment("isolated", inherited, "win32");
  assert.deepEqual(env, {Path: "safe-path", SystemRoot: "system", HOME: "isolated", USERPROFILE: "isolated",
    APPDATA: "isolated", LOCALAPPDATA: "isolated", XDG_CONFIG_HOME: "isolated", GIT_CONFIG_NOSYSTEM: "1",
    GIT_CONFIG_GLOBAL: "NUL", GIT_TERMINAL_PROMPT: "0", GIT_ALLOW_PROTOCOL: "", GIT_NO_LAZY_FETCH: "1"});
  assert.equal(inherited.HOME, "private");
  assert.equal(fixtureEnvironment("isolated", {}, "linux").GIT_CONFIG_GLOBAL, "/dev/null");
});

test("CLI bootstrap takes explicit checkout and registry paths and preserves arguments", () => {
  const args = ["review", "run-id", "--export-handoff", "handoff-id"];
  const cli = fixtureCliArgs("checkout with spaces", "isolated account", args);
  assert.deepEqual(cli.slice(0, 5), ["-I", "-B", "-X", "utf8", "-c"]);
  assert.match(cli[5], /registration\.account_state_dir = lambda: Path\(account\)/);
  assert.match(cli[5], /sys\.exit\(main\(\)\)/);
  assert.deepEqual(cli.slice(6), [path.resolve("checkout with spaces"), path.resolve("isolated account"), ...args]);
});

test("only a local fixture URL with a project and bearer is accepted, without leaking invalid input", () => {
  assert.equal(parseFixtureUrl(valid), valid);
  for (const bad of ["https://127.0.0.1:443/?project=p#bearer-canary", "http://example.invalid:80/?project=p#bearer-canary",
    "http://127.0.0.1:43210/?project=p", "http://127.0.0.1:43210/#bearer-canary", "bearer-canary"]) {
    assert.throws(() => parseFixtureUrl(bad), error => /valid loopback URL/.test(error.message) && !error.message.includes("bearer-canary"));
  }
});

test("ready fixture URL survives split stdout chunks and later output", async () => {
  const process = child();
  const ready = waitForFixtureUrl(process, 500);
  process.stdout.write(valid.slice(0, 15));
  process.stdout.write(valid.slice(15) + "\n");
  assert.equal(await ready, valid);
  process.stdout.end("later output\n");
});

test("server launch and exit failures reject promptly", async () => {
  for (const kind of ["error", "exit", "close"]) {
    const process = child();
    const ready = waitForFixtureUrl(process, 500);
    if (kind === "error") process.emit("error", Object.assign(Error("secret"), {code:"ENOENT"}));
    else if (kind === "exit") process.emit("exit", 2, null);
    else process.stdout.end();
    await assert.rejects(ready, error => /Fixture server/.test(error.message) && !error.message.includes("secret"));
    process.stdout.end();
  }
});

test("server readiness timeout and malformed announcement are failures", async () => {
  const silent = child();
  await assert.rejects(waitForFixtureUrl(silent, 10), /Timed out waiting/);
  silent.stdout.end();
  const invalid = child();
  const ready = waitForFixtureUrl(invalid, 500);
  invalid.stdout.end("bad bearer-canary\n");
  await assert.rejects(ready, error => !error.message.includes("bearer-canary"));
});
