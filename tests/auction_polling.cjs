// Run the shipped watcher on the running document; feed it two passive HTTP responses.
const assert = require("node:assert/strict");
const input = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const location = {pathname: "/sessions/current"};
let timer;
const window = {addEventListener() {}, setTimeout(fn) { timer = fn; }};
const refresh = {};

function parse(data) {
  const language = {elements: Object.fromEntries(
    Object.entries(data.fields).map(([name, value]) => [name, {value}]))};
  const output = {
    dataset: {auctionOutput: data.attempt}, childNodes: [data.html],
    querySelector() { return this.childNodes[0].includes("data-auction-working"); },
    isEqualNode(other) { return this.childNodes[0] === other.childNodes[0]; },
    contains(node) { return node === refresh; },
    replaceChildren(...children) { this.childNodes = children; },
  };
  const panel = {
    dataset: {source: data.source}, focus(options) {
      assert.deepEqual(options, {preventScroll: true});
      document.activeElement = panel;
    },
    querySelector(selector) {
      return selector === "[data-auction-output]" ? output : {addEventListener() {}};
    },
  };
  return {documentElement: {lang: "en"}, getElementById: () => panel,
    querySelector: () => language, activeElement: refresh};
}

const document = parse(input.running);
const panel = document.getElementById("auction-help");
const output = panel.querySelector("[data-auction-output]");
const responses = [input.repeat, input.finished];
const fetch = async (path, options) => {
  assert.equal(path, location.pathname);
  assert.equal(options.method, undefined);
  return {ok: true, text: async () => responses.shift()};
};
const DOMParser = class { parseFromString(data) { return parse(data); } };

async function run() {
  const runningNodes = output.childNodes;
  eval(input.watcher);
  await new Promise(setImmediate);
  assert.equal(output.childNodes, runningNodes);
  assert.equal(document.activeElement, refresh);
  timer();
  await new Promise(setImmediate);
  assert.equal(document.activeElement, panel);
  const fields = Object.fromEntries(Object.entries(document.querySelector("form.language-selector")
    .elements).map(([name, field]) => [name, field.value]));
  process.stdout.write(JSON.stringify({html: output.childNodes[0], fields}));
}
run().catch(error => { console.error(error); process.exitCode = 1; });
