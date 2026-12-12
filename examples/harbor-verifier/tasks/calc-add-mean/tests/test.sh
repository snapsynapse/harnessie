#!/bin/bash
# Harbor verifier, in-sandbox form. Runs inside the task environment after
# the agent and writes the reward under /logs/verifier/.
#
# Clear both Harbor formats before setup, even if the verifier never starts.
set -eu

LOGS="${HARBOR_VERIFIER_DIR:-/logs/verifier}"
WORKSPACE="${HARBOR_WORKSPACE:-/app}"
CLAIMS="${HARBOR_CLAIMS:-/tests/claims.md}"
HARNESSIE_VERSION="${HARNESSIE_VERSION:-1.5.1}"
mkdir -p "$LOGS"
rm -f -- "$LOGS/reward.txt" "$LOGS/reward.json" "$LOGS/harnessie-verify.json"
REPORT=$(mktemp -d "$LOGS/harnessie-XXXXXXXX")
SCORER="$(dirname "$0")/score.py"

if [ -n "${HARNESSIE_VERIFY_CMD:-}" ]; then
  VERIFY=("$HARNESSIE_VERIFY_CMD")
else
  # Fresh install of the pinned release through uv; harnessie needs an OS
  # sandbox backend (bubblewrap is in the image) or every check reports
  # cannot-verify and the trial stays unscorable, which is the honest result.
  if ! command -v uv >/dev/null 2>&1; then
    curl -LsSf https://astral.sh/uv/install.sh | sh >/dev/null 2>&1
    # shellcheck disable=SC1091
    [ -f "$HOME/.local/bin/env" ] && . "$HOME/.local/bin/env"
  fi
  VERIFY=(uvx --from "harnessie==${HARNESSIE_VERSION}" harnessie verify)
fi

# Match the host checks, including bypassing workspace bytecode.
code=0
"${VERIFY[@]}" \
  --workspace "$WORKSPACE" \
  --criteria "$CLAIMS" \
  --no-verifier \
  --report-dir "$REPORT" \
  --check "python3 -B -X pycache_prefix=/dev/null -c 'import calc; assert calc.add(2, 3) == 5'" \
  --check "python3 -B -X pycache_prefix=/dev/null -c \"import calc
raised = False
try:
    calc.mean([])
except ValueError:
    raised = True
assert raised\"" \
  > "$LOGS/harnessie-verify.log" 2>&1 || code=$?
python3 -I "$SCORER" "$LOGS" "$code" "$REPORT/report.md" 2
