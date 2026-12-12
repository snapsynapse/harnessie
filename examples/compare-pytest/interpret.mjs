// Independent consumer of the experimental pytest result. Node built-ins only.
import { readFileSync } from "node:fs";
import { isDeepStrictEqual as equal } from "node:util";

const schema = JSON.parse(readFileSync(new URL("./result.schema.json", import.meta.url), "utf8"));
const { properties: fields, $defs: defs } = schema;
const id = /^[a-z_]+$/;
const hash = /^[a-f0-9]{64}$/;
const refuses = new Set(["existing_failure", "regression", "candidate_failure"]);

function requireEvidence(condition) {
  if (!condition) throw new Error("Invalid comparison evidence");
}

function exactKeys(value, shape) {
  requireEvidence(value && typeof value === "object" && !Array.isArray(value) &&
    equal(Object.keys(value).sort(), [...shape.required].sort()));
}

// JSON.parse accepts repeated names, even when spelled using different escapes.
// Parsing can only lose object members here. Count separators outside strings
// before and after reserialization so even duplicate identical values fail.
function members(text) {
  return text.replace(/"(?:[^"\\]|\\.)*"/gu, "").split(":").length - 1;
}

export function parseTerminal(stdout) {
  requireEvidence(typeof stdout === "string" && stdout.length > 0);
  const record = JSON.parse(stdout);
  requireEvidence(members(stdout) === members(JSON.stringify(record)));
  return record;
}

export function validRunIdentity(r) {
  if (typeof r?.invocation_id !== "string" || !/^[a-f0-9]{32}$/.test(r.invocation_id) ||
      typeof r.finished !== "string" ||
      !/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|\+00:00)$/.test(r.finished)) return false;
  // Date.parse normalizes some impossible calendar dates into another day.
  const time = Date.parse(r.finished);
  return Number.isFinite(time) && new Date(time).toISOString().slice(0, 19) === r.finished.slice(0, 19);
}

function verifyIdentity(r, exit, expected) {
  exactKeys(r, schema);
  exactKeys(r.gate, fields.gate);
  exactKeys(r.request, fields.request);
  exactKeys(r.operational, fields.operational);
  requireEvidence(r.schema === fields.schema.const && r.command === "compare" &&
    typeof r.producer === "string" && r.producer.length > 0 && r.producer === expected.producer &&
    validRunIdentity(r));
  requireEvidence(typeof expected.nonce === "string" && /^[A-Za-z0-9_-]{1,96}$/.test(expected.nonce) &&
    r.nonce === expected.nonce && equal(r.request, expected.request));
  for (const key of ["base", "candidate", "tests", "policy"]) {
    requireEvidence(typeof r.request[key] === "string" && hash.test(r.request[key]));
  }
  requireEvidence(typeof r.request.dirty === "boolean" && Array.isArray(r.checks) &&
    r.checks.length > 0 && Array.isArray(r.request.test_sources) &&
    r.request.test_sources.length === r.checks.length &&
    r.request.test_sources.every(s => s === "candidate" || s === "shared") &&
    equal(r.checks.map(({ id, role }) => ({ id, role })), expected.checks));
  requireEvidence(fields.exit_code.enum.includes(exit) && r.exit_code === exit &&
    r.gate.predicate === "pytest_assertion_transition" && r.gate.scope === "selected_examples" &&
    r.gate.generalization === "unassessed" && fields.next_action.enum.includes(r.next_action));
}

function verifyAttempt(a, errors) {
  exactKeys(a, defs.attempts.items);
  const native = a.native_exit;
  requireEvidence((native === null || (Number.isSafeInteger(native) && native >= 0)) &&
    (a.signal === null || (native === null && Number.isSafeInteger(a.signal) && a.signal > 0)) &&
    [true, false, null].includes(a.import_in_snapshot) &&
    defs.attempts.items.properties.phase.enum.includes(a.phase) &&
    typeof a.reason === "string" && id.test(a.reason));
  if (a.outcome === "unknown") {
    // An invalidated process can retain its original diagnostic fingerprint.
    requireEvidence(errors.size > 0 && (errors.has(a.reason) || a.reason === "invalidated") &&
      a.reason !== "passed" && a.reason !== "assertion" &&
      (a.assertion === null || (a.reason === "invalidated" &&
        typeof a.assertion === "string" && hash.test(a.assertion))));
    return;
  }
  requireEvidence(a.phase === "call" && a.import_in_snapshot === true && a.signal === null &&
    a.reason === a.outcome);
  if (a.outcome === "passed") {
    requireEvidence(native === 0 && a.assertion === null);
  } else {
    requireEvidence(a.outcome === "assertion" && native === 1 &&
      typeof a.assertion === "string" && hash.test(a.assertion));
  }
}

function classify(row, index, errors) {
  exactKeys(row, defs.check);
  requireEvidence(row.id === `check-${index + 1}` && row.role === (index ? "guard" : "target"));
  const sides = [row.base, row.candidate];
  for (const side of sides) {
    requireEvidence(Array.isArray(side) && side.length <= 2);
    for (const a of side) verifyAttempt(a, errors);
  }
  for (const side of sides) {
    if (!side.length || side.some(a => a.outcome === "unknown")) return "incomplete";
    if (side.length === 2 && side[0].assertion !== side[1].assertion) return "unstable";
  }
  const before = row.base[0].assertion;
  const after = row.candidate[0].assertion;
  const twice = sides.every(side => side.length === 2);
  if (after !== null) {
    if (!twice) return "incomplete";
    if (before === null) return "regression";
    return before === after ? "existing_failure" : "candidate_failure";
  }
  if (before === null) return index ? "guard_preserved" : "already_passed";
  if (index) return "guard_not_established";
  return twice ? "transition" : "incomplete";
}

// The caller supplies a fresh single-use challenge, expected input identities
// and ordered check IDs/roles from its own review, plus the observed process exit.
export function interpretComparison(stdout, exit, expected) {
  try {
    const r = parseTerminal(stdout);
    verifyIdentity(r, exit, expected);
    const { errors, status } = r.operational;
    requireEvidence(Array.isArray(errors) && errors.every(x => typeof x === "string" && id.test(x)));
    const issues = new Set(errors);
    requireEvidence(issues.size === errors.length && status === (issues.size ? "failed" : "complete") &&
      r.receipt_persisted === !issues.has("publication_failed"));
    const reasons = r.checks.map((row, i) => {
      const reason = classify(row, i, issues);
      requireEvidence(reason === row.reason);
      return reason;
    });
    const unstable = reasons.includes("unstable");
    requireEvidence(unstable === issues.has("unstable"));
    const rejected = reasons.some(reason => refuses.has(reason));
    const demonstrated = reasons[0] === "transition" && reasons.slice(1).every(x => x === "guard_preserved");
    if (!issues.size) {
      const attempts = rejected || reasons[0] === "transition" ? 2 : 1;
      requireEvidence(!reasons.includes("incomplete") &&
        r.checks.every(c => c.base.length === attempts && c.candidate.length === attempts));
    } else if (demonstrated) {
      requireEvidence(r.checks.every(c => c.base.length === 2 && c.candidate.length === 2));
    }
    const observed = r.checks.some(c => [...c.base, ...c.candidate].some(a => a.outcome !== "unknown"));
    const decision = rejected ? "rejected" : demonstrated ? "demonstrated" :
      observed ? "inconclusive" : "not_evaluated";
    const allow = demonstrated && r.receipt_persisted && !issues.size;
    requireEvidence(r.gate.status === decision && exit === (rejected ? 1 : allow ? 0 : 2));
    requireEvidence((r.next_action === "review_example") === allow &&
      (r.next_action === "choose_new_destination") === !r.receipt_persisted);
    if (!issues.size && !allow) {
      const action = rejected ? "inspect_failure" :
        reasons[0] === "already_passed" ? "choose_reproducer" : "check_setup";
      requireEvidence(r.next_action === action);
    }
    return {
      valid: true, allow, decision, operational: status, persisted: r.receipt_persisted,
      score: allow ? 1 : rejected && !issues.size ? 0 : null,
    };
  } catch {
    return { valid: false, allow: false, score: null };
  }
}
