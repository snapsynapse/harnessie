// Strict acceptance for this one reviewed fixture. No Harnessie installation.
import { readFileSync } from "node:fs";
import { isDeepStrictEqual } from "node:util";

import { parseTerminal } from "./interpret.mjs";

const expected = JSON.parse(readFileSync(new URL("./valid.json", import.meta.url), "utf8"));

export function acceptCafe(stdout, processExit, challenge) {
  if (processExit !== 0 || !/^[A-Za-z0-9_-]{1,96}$/.test(challenge) ||
      typeof challenge !== "string") return false;
  let record;
  try {
    record = parseTerminal(stdout);
  } catch {
    return false;
  }
  if (!record || !/^[a-f0-9]{32}$/.test(record.invocation_id) ||
      !Number.isFinite(Date.parse(record.finished))) return false;
  // Only these three values vary in this fixed example. Compare all requested
  // identities, roles, evidence, import results, persistence and gate together.
  return isDeepStrictEqual(record, {
    ...expected, nonce: challenge, finished: record.finished, invocation_id: record.invocation_id,
  });
}
