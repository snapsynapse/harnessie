// Run with Node alone. This request was reviewed separately from the incoming bytes.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { interpretComparison } from "./interpret.mjs";

const expected = {
  producer: "1.5.1", nonce: "cafe-example-v1",
  request: {
    base: "8185a93ae5960af23beff1025a2f0eb620310d0fcc4ea76fe9db921251d9aaa1",
    candidate: "a4ef72ce1cf15797bcfd6bc5036136962a4eac555d77bcff90c8593f5ef56a41",
    tests: "8c656c51538c7a96c435c50892c13bdcaf2351e42b3d32a1b2ab108e9c728f99",
    policy: "fca663447dcb46018f509c868abbdbe0b0adec142accbd351d8f8e9f744233e5",
    dirty: true, test_sources: ["candidate", "candidate"],
  },
  checks: [{ id: "check-1", role: "target" }, { id: "check-2", role: "guard" }],
};
const good = readFileSync(new URL("./valid.json", import.meta.url), "utf8");
const result = (r, exit) => interpretComparison(JSON.stringify(r), exit, expected);
const pass = JSON.parse(good);
const reject = structuredClone(pass);
const [target, guard] = reject.checks;
guard.candidate = structuredClone(target.base);
guard.reason = "regression";
reject.exit_code = 1;
reject.gate.status = "rejected";
reject.next_action = "inspect_failure";

function unavailable(r) {
  const check = r.checks[0];
  check.candidate = [{
    outcome: "unknown", reason: "wrong_import", phase: "call", native_exit: 0,
    signal: null, assertion: null, import_in_snapshot: false,
  }];
  check.base.pop();
  check.reason = "incomplete";
  r.operational = { status: "failed", errors: ["wrong_import"] };
  r.next_action = "check_import_path";
  return r;
}
const mixed = unavailable(structuredClone(reject));
const blocked = unavailable(structuredClone(pass));
blocked.checks[1].base.pop();
blocked.checks[1].candidate.pop();
blocked.gate.status = "inconclusive";
blocked.exit_code = 2;
const unchanged = structuredClone(pass);
unchanged.checks[0].base = structuredClone(unchanged.checks[0].candidate);
unchanged.checks[0].reason = "already_passed";
for (const c of unchanged.checks) {
  c.base.pop();
  c.candidate.pop();
}
unchanged.gate.status = "inconclusive";
unchanged.exit_code = 2;
unchanged.next_action = "choose_reproducer";

function lost(record, exit) {
  return { ...record, receipt_persisted: false, exit_code: exit,
    operational: { status: "failed", errors: ["publication_failed"] },
    next_action: "choose_new_destination" };
}
const examples = [
  [pass, 0, true, 1], [reject, 1, false, 0], [blocked, 2, false, null],
  [mixed, 1, false, null], [unchanged, 2, false, null],
  [lost(pass, 2), 2, false, null], [lost(reject, 1), 1, false, null],
];
for (const [r, exit, allow, score] of examples) {
  assert.deepEqual(result(r, exit), {
    valid: true, allow, score, decision: r.gate.status,
    operational: r.operational.status, persisted: r.receipt_persisted,
  });
}

let count = 0;
function refuse(stdout, exit = 0, request = expected) {
  const r = interpretComparison(stdout, exit, request);
  assert.deepEqual(r, { valid: false, allow: false, score: null }, String(stdout).slice(0, 60));
  count++;
}
for (const stdout of ["", "usage: harnessie compare", good + good, "log\n" + good, good + "log",
  good.replace('"exit_code":', '"exit_code": 1, "exit_code":'),
  good.replace('"role":', '"r\\u006fle": "guard", "role":'),
  readFileSync(new URL("./invalid.json", import.meta.url), "utf8")]) refuse(stdout);
refuse(good, 1);
refuse(good, 2);
refuse(good, null);
refuse(good, 0, { ...expected, nonce: "stale" });
refuse(good, 0, { ...expected, nonce: null });
refuse(good, 0, { ...expected, checks: expected.checks.slice(0, 1) });
for (const mutate of [
  r => r.schema = "newer", r => r.command = "help", r => r.producer = "other",
  r => r.gate.predicate = "command_exit", r => r.gate.generalization = "proven",
  r => r.gate.status = "rejected", r => r.receipt_persisted = false,
  r => r.next_action = "inspect_failure",
  r => r.request.dirty = false, r => r.request.test_sources.reverse().pop(),
  ...["candidate", "base", "tests", "policy"].map(k => r => r.request[k] = "0".repeat(64)),
  r => r.checks.pop(), r => r.checks[1].role = "target", r => r.checks[1].id = "check-1",
  r => r.checks[0].base.pop(), r => r.checks[1].candidate.pop(),
  r => r.checks[0].candidate[0].native_exit = 1, r => r.checks[1].candidate[0].signal = 9,
  r => r.checks[0].base[0].assertion = "f".repeat(64),
  r => r.checks[1].candidate[0].phase = "setup", r => r.checks[0].reason = "already_passed",
  r => r.checks[1].base[1].import_in_snapshot = false,
  r => r.checks[0].candidate[1].import_in_snapshot = null,
  r => r.operational.errors.push("cleanup_failed"), r => r.operational.status = "failed",
  r => r.invocation_id = null, r => r.finished = "yesterday", r => r.extra = "unexpected",
  r => r.finished = "2026-02-31T01:02:03Z", r => r.finished = "2026-01-01T24:00:00Z",
]) {
  const copy = structuredClone(pass);
  mutate(copy);
  refuse(JSON.stringify(copy));
}
refuse(JSON.stringify({ ...mixed, operational: pass.operational }), 1);
refuse(JSON.stringify({ ...mixed, checks: blocked.checks }), 1);
refuse(JSON.stringify({ ...reject, exit_code: 0 }), 0);
refuse(JSON.stringify({ ...reject, receipt_persisted: false }), 1);
refuse(JSON.stringify({ ...lost(pass, 2), receipt_persisted: true }), 2);
refuse(JSON.stringify({ ...lost(pass, 2), next_action: "review_example" }), 2);
refuse(JSON.stringify({ ...mixed, next_action: "choose_new_destination" }), 1);
refuse(JSON.stringify({ ...reject, next_action: "check_setup" }), 1);
unchanged.checks[1].candidate.push(pass.checks[1].candidate[1]);
refuse(JSON.stringify(unchanged), 2);
console.log(`Interpreted ${examples.length} result combinations and refused ${count} invalid inputs.`);
