// Check the local recorded example and its sequence, without starting a browser.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";

const read = name => readFileSync(new URL("../" + name, import.meta.url), "utf8");
const html = read("docs/try.html");
const result = JSON.parse(read("examples/compare-pytest/valid.json"));
assert(html.includes(result.invocation_id));
assert.equal(result.exit_code, 0);
assert.equal(result.operational.status, "complete");
assert.equal(result.receipt_persisted, true);
assert.deepEqual(result.checks.map(check => [check.id, check.role, check.reason]), [
  ["check-1", "target", "transition"], ["check-2", "guard", "guard_preserved"],
]);
assert.deepEqual(result.request.test_sources, ["candidate", "candidate"]);
for (const check of result.checks) {
  const original = check.role === "target" ? "assertion" : "passed";
  assert.deepEqual(check.base.map(a => a.outcome), [original, original]);
  assert.deepEqual(check.candidate.map(a => a.outcome), ["passed", "passed"]);
}
assert(html.includes("Format Black Coffee</th><td>Passed twice</td><td>Passed twice</td>"));

const ids = new Map([...html.matchAll(/ id="([^"]+)"/g)].map(match => [match[1], {}]));
const get = id => ids.get(id);
const script = html.match(/<script>([\s\S]+?)<\/script>/)[1];
runInNewContext(script, { document: { getElementById: get } }, { timeout: 1000 });
function step(n, before, after) {
  assert.equal(get("step").textContent, "STEP " + n + " / 3");
  assert.equal(get("before").textContent, before);
  assert.equal(get("after").textContent, after);
}
step(1, "Hidden", "Hidden");
get("next").onclick();
step(2, "Failed twice", "Hidden");
get("next").onclick();
step(3, "Failed twice", "Passed twice");
assert.match(get("note").textContent, /Exit 0/);
get("next").onclick();
step(1, "Hidden", "Hidden");
get("next").onclick();
get("reset").onclick();
step(1, "Hidden", "Hidden");
console.log("Recorded Café comparison, three steps, wrap and reset OK (simulated DOM).");
