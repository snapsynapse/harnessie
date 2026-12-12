import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { acceptCafe } from "./consumer.mjs";

const good = readFileSync(new URL("./valid.json", import.meta.url), "utf8");
const bad = readFileSync(new URL("./invalid.json", import.meta.url), "utf8");
const nonce = "cafe-example-v1";
assert(acceptCafe(good, 0, nonce));
for (const output of [bad, "", "help", good + good, good + "log",
  good.replace('"exit_code":', '"exit_code": 1, "exit_code":')]) {
  assert(!acceptCafe(output, 0, nonce));
}
assert(!acceptCafe(good, 0, "stale"));
assert(!acceptCafe(good, 1, nonce));
for (const mutate of [
  r => r.checks.pop(),
  r => r.checks[1].role = "target",
  r => r.checks[0].base[1].import_in_snapshot = false,
  r => r.request.base = r.request.candidate,
  r => r.request.policy = "0".repeat(64),
  r => r.gate.predicate = "command_exit",
  r => r.invocation_id = [r.invocation_id],
  r => r.finished = "2026-02-31T01:02:03Z",
  r => r.finished = 0,
]) {
  const r = JSON.parse(good);
  mutate(r);
  assert(!acceptCafe(JSON.stringify(r), 0, nonce));
}
console.log("Café consumer accepted the fixed example and refused 17 invalid inputs.");
