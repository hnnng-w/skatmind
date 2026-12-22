"""Drive the packaged polling client through bounded, deterministic GET sequences."""

import json
import shutil
import subprocess
from importlib.resources import files

import pytest

NODE = shutil.which("node")

HARNESS = r"""
const {script, scenario} = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
const assert = require("node:assert/strict"), events = [], timers = [];
const a = "a".repeat(64), b = "b".repeat(64), url = "/bound/watch/"+a;
const watch = {dataset:{batchWatch:url, unavailable:"unavailable"}}, fallback = {hidden:false};
const results = {dataset:{}, contains:()=>focused, querySelector:()=>null,
  addEventListener:(s,fn)=>{assert.equal(s,"focusout");window.leave=fn},
  replaceChildren(){this.innerHTML=""}};
let focused=scenario==="focus";
if(["settled","current","unchanged","focus","during","exit","mismatch"].includes(scenario)){
  results.dataset.revision=scenario==="current"?b:a;
  results.innerHTML="unavailable";
}
const counts = {textContent:"initial"};
const nodes = {"[data-batch-counts]":counts, "[data-batch-watch]":watch,
  "[data-batch-results]":results, "[data-batch-native]":fallback};
const document = {querySelector:s=>nodes[s],querySelectorAll:()=>[]};
if(scenario==="blocked") nodes["[data-batch-resume]"]={hidden:true};
if(scenario==="newBlock") nodes["[data-batch-resume]"]={hidden:false};
function languageLandmarks(){return []}
if(scenario==="native") delete nodes["[data-batch-results]"];
const window = {addEventListener:(s,fn)=>{if(s==="pagehide") window.exit=fn},
  setTimeout:(fn,ms)=>{assert(ms>=100); timers.push(fn)}};
let projections=0, polls=0;
async function fetch(path, init) {
  assert(!init.method || init.method==="GET"); assert(!init.signal.aborted);
  assert.equal(init.cache, "no-store"); events.push(path);
  if(path===url+"/status"){
    polls++;
    if(scenario==="foreign" && polls>1) return {ok:false,status:409};
    const initial=polls===1 && ["replace","later","abort","empty"].includes(scenario) ||
      scenario==="unchanged" && polls<=3;
    return {ok:true,json:async()=>({processed:["settled","empty"].includes(scenario)?0:1,
      phase:initial?"working":["blocked","newBlock"].includes(scenario)?"paused":"finished",
      can_resume:!["blocked","newBlock"].includes(scenario),
      label:initial?"working":"finished",revision:initial?a:b,
      ...(scenario==="replace"?{counts:initial?"first":"updated"}:{})})};
  }
  assert.equal(path,url+"/results"); projections++;
  if(scenario==="persistent" || scenario==="foreign" || scenario==="recover" && projections===1)
    return {ok:false,status:409};
  const rev=["replace","abort"].includes(scenario) && projections===1 || scenario==="mismatch"?a:b;
  return {ok:true,headers:{get:()=>rev},text:async()=>{
    if(scenario==="during" && projections===1) focused=true;
    if(scenario==="exit") window.exit();
    return rev===a?"timeout":"complete";
  }};
}
async function run(){
  eval(script.slice(script.indexOf('const watch = document.querySelector("[data-batch-watch]")'),
    script.indexOf("// Product operations, legality,")));
  await new Promise(setImmediate);
  if(scenario==="abort") window.exit();
  if(scenario==="replace") assert.equal(results.innerHTML,"timeout");
  if(scenario==="later") assert.equal(results.innerHTML,undefined);
  if(scenario==="empty") assert.equal(projections,0);
  if(focused) {
    assert.equal(results.innerHTML,"unavailable");
    assert.equal(projections,scenario==="during"?1:0);
    focused=false;
    assert.equal(timers.length,0);
    window.leave();
    await new Promise(setImmediate);
  }
  while(timers.length){assert(polls<=5); await timers.shift()()}
  assert.equal(counts.textContent,scenario==="replace"?"updated":"initial");
  if(["blocked","newBlock"].includes(scenario)) assert(nodes["[data-batch-resume]"].hidden);
  console.log(JSON.stringify({polls,projections,html:results.innerHTML??null,fallback:fallback.hidden}));
}
run().catch(e=>{console.error(e);process.exitCode=1});
"""


@pytest.mark.skipif(NODE is None, reason="Optional Node script runner unavailable")
@pytest.mark.parametrize(("scenario", "polls", "reads", "html", "native"), (
    ("replace", 2, 2, "complete", False),  # One processed timeout becomes one complete original.
    ("later", 2, 2, "complete", False),  # Do not publish a newer projection under old counts.
    ("recover", 2, 2, "complete", False),
    ("persistent", 4, 4, "", True),
    ("foreign", 2, 1, "", True),
    ("abort", 1, 1, "timeout", False),
    ("native", 0, 0, None, True),
    ("settled", 1, 1, "complete", False),  # First status is terminal, zero acknowledged.
    ("current", 1, 0, "unavailable", False),
    ("blocked", 1, 1, "complete", False),
    ("newBlock", 1, 1, "complete", False),
    ("empty", 2, 1, "complete", False),
    ("unchanged", 4, 1, "complete", False),
    ("focus", 2, 1, "complete", False),
    ("during", 2, 2, "complete", False),
    ("exit", 1, 1, "unavailable", True),
    ("mismatch", 4, 4, "", True),
))
def test_pinned_client(scenario, polls, reads, html, native):
    script = files("skatmind.app_web").joinpath("assets/workflow.js").read_text(encoding="utf-8")
    run = subprocess.run([NODE, "-e", HARNESS], input=json.dumps(dict(
        script=script, scenario=scenario)), capture_output=True, text=True, timeout=15)
    assert run.returncode == 0, run.stderr
    assert json.loads(run.stdout) == dict(polls=polls, projections=reads, html=html,
                                          fallback=not native)
