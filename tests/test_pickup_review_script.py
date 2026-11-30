"""Drive the standalone comparison watcher with deliberately out-of-order responses."""

import shutil
import subprocess
from importlib.resources import files

import pytest

NODE = shutil.which("node")
HARNESS = r"""
const assert = require("node:assert/strict");
const script = require("node:fs").readFileSync(0, "utf8");
const route = "/sessions/compare-pickup", path = route + "/" + "a".repeat(32);
const requests = [], shown = [], handlers = {};
let pendingTimer, current, disabled;
const output = {
  contains: () => false,
  querySelector: () => current,
  replaceChildren(next) { current = next; shown.push(next.dataset.state); },
};
const start = {
  setAttribute(_, value) { disabled = value; },
  getAttribute() { return disabled; },
  removeAttribute() { disabled = undefined; },
};
const area = {
  dataset: {starting: "starting", unavailable: "unavailable"},
  querySelector(selector) {
    if (selector === "[data-pickup-output]") return output;
    if (selector === "button[type=submit]") return start;
    return null;
  },
  addEventListener(type, fn) { handlers[type] = fn; },
};
const document = {querySelectorAll: () => [area]};
const window = {
  addEventListener(type, fn) { handlers[type] = fn; },
  setTimeout(fn) { pendingTimer = fn; },
  clearTimeout() { pendingTimer = undefined; },
};
const FormData = class extends URLSearchParams {
  constructor(form) { super(form.elements); }
};
const DOMParser = class {
  parseFromString(state) {
    const next = {dataset: {state, pickupOperation: path}, querySelector: () => null};
    return {querySelector: () => next};
  }
};
function fetch(url, options) {
  return new Promise(resolve => requests.push({url, options, resolve}));
}
async function deliver(request, state) {
  request.resolve({ok: true, url: "http://localhost" + path, text: async () => state});
  await new Promise(setImmediate);
}
async function run() {
  eval(script);
  assert.equal(requests.length, 0);
  function submit(elements) {
    handlers.submit({target: {action: route, elements}, preventDefault() {}});
  }
  submit({analysis_effort: "quick"});
  assert.equal(requests[0].options.method, "POST");
  await deliver(requests[0], "running");
  pendingTimer();
  const late = requests[1];
  assert.equal(late.url, path);
  assert.equal(late.options.method, undefined);
  submit({cancel_pickup: "a".repeat(32)});
  assert.equal(requests[2].options.body.get("cancel_pickup"), "a".repeat(32));
  await deliver(requests[2], "stopped");
  await deliver(late, "ready");
  assert.deepEqual(shown, ["running", "stopped"]);
  assert.equal(pendingTimer, undefined);

  handlers.pagehide();
  assert.equal(late.options.signal.aborted, true);
  handlers.pageshow({persisted: true});
  assert.equal(requests.length, 4);
  assert.equal(requests[3].url, path);
  assert.equal(requests[3].options.method, undefined);
  assert.equal(requests[3].options.signal.aborted, false);
  await deliver(requests[3], "stopped");
  assert.deepEqual(shown, ["running", "stopped"]);
}
run().catch(error => { console.error(error); process.exitCode = 1; });
"""


@pytest.mark.skipif(NODE is None, reason="Optional Node script runner unavailable")
def test_late_status_cannot_replace_stop_and_history_return_is_read_only():
    source = files("skatmind.app_web").joinpath("assets/workflow.js").read_text("utf-8")
    start = 'for (const area of document.querySelectorAll("[data-pickup-review]"))'
    watcher = source[source.index(start):
                     source.index("// Reveal only an invalid recorded-review technical field")]
    subprocess.run([NODE, "-e", HARNESS], input=watcher, text=True, capture_output=True,
                   timeout=10, check=True)
