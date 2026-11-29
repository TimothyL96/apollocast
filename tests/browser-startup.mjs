import {spawn} from "node:child_process";
import fs from "node:fs/promises";
import path from "node:path";
import {setTimeout as pause} from "node:timers/promises";

const startupTimeout = 30000;
const probeTimeout = 5000;

async function openSocket(url, signal) {
  signal.throwIfAborted();
  const socket = new WebSocket(url);
  const listeners = new AbortController();
  const options = {once: true, signal: listeners.signal};
  try {
    await new Promise((resolve, reject) => {
      socket.addEventListener("open", resolve, options);
      socket.addEventListener("error", () => reject(Error("DevTools WebSocket handshake failed")), options);
      signal.addEventListener("abort", () => reject(signal.reason), options);
    });
    return socket;
  } catch (error) {
    socket.close();
    throw error;
  } finally {
    listeners.abort();
  }
}

async function waitForPage(profile, startupPage, stopped) {
  const deadline = AbortSignal.any([AbortSignal.timeout(startupTimeout), stopped]);
  const portFile = path.join(profile, "DevToolsActivePort");
  let stage = "DevToolsActivePort", lastError;
  while (!deadline.aborted) {
    const signal = AbortSignal.any([deadline, AbortSignal.timeout(probeTimeout)]);
    try {
      stage = "DevToolsActivePort";
      const raw = await fs.readFile(portFile, {encoding: "utf8", signal});
      const [portLine, browserPath] = raw.trim().split(/\r?\n/);
      const port = Number(portLine);
      if (!/^\d+$/.test(portLine) || port < 1 || port > 65535 || !browserPath?.startsWith("/devtools/browser/")) {
        throw Error("DevToolsActivePort does not contain a complete endpoint");
      }

      stage = "DevTools /json/list";
      const response = await fetch(`http://127.0.0.1:${port}/json/list`, {signal, redirect: "error"});
      if (!response.ok) {
        await response.body?.cancel();
        throw Error(`DevTools /json/list returned HTTP ${response.status}`);
      }
      const targets = await response.json();
      if (!Array.isArray(targets)) throw Error("DevTools /json/list did not return a target list");

      stage = "the test page target";
      const page = targets.find(target => target?.type === "page" && target.url === startupPage);
      if (!page) throw Error("DevTools has not listed the fixture's startup page");
      if (!page.webSocketDebuggerUrl) throw Error("The test page target has no DevTools endpoint yet");
      const socketUrl = new URL(page.webSocketDebuggerUrl);
      if (socketUrl.protocol !== "ws:" || socketUrl.hostname !== "127.0.0.1" ||
          Number(socketUrl.port || 80) !== port || !socketUrl.pathname.startsWith("/devtools/page/")) {
        throw Error("The test page target did not advertise a local DevTools endpoint");
      }

      stage = "the test page WebSocket";
      return await openSocket(socketUrl, signal);
    } catch (error) {
      lastError = error;
    }
    await pause(100, undefined, {signal: deadline}).catch(() => {});
  }
  const detail = stopped.aborted ? stopped.reason.message : `timed out after ${startupTimeout / 1000}s`;
  throw Error(`Chromium startup ${detail} while waiting for ${stage}`, {cause: lastError});
}

export function startBrowser(binary, profile, fixtureUrl, windowSize) {
  // Edge can replace about:blank with its new tab. Open a static fixture asset first
  // so both suites can identify the tab and install listeners before the app loads.
  const startupPage = new URL("/builder.css", fixtureUrl).href;
  const child = spawn(binary, ["--headless=new", "--disable-background-networking", "--disable-extensions",
    "--no-first-run", "--remote-debugging-port=0", "--window-size=" + windowSize,
    "--user-data-dir=" + profile, startupPage], {stdio: "ignore", windowsHide: true});
  const stopped = new AbortController();
  child.on("error", error => stopped.abort(Error(`failed to launch (${error.code ?? error.name})`)));
  child.once("exit", (code, signal) => stopped.abort(Error(`exited (${signal ?? `code ${code}`})`)));
  const closed = new Promise(resolve => child.once("close", (code, signal) => resolve([code, signal])));
  return {child, closed, ready: waitForPage(profile, startupPage, stopped.signal)};
}
