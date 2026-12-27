#!/bin/sh
# Use a new private directory. Never pipe the producer into a status-masking reader.
set -eu
umask 077
here=$(dirname "$0")
out=${1:?supply a new directory}
python=${2:-python3}
mkdir "$out"
nonce=$("$python" -I -S -c 'import secrets; print(secrets.token_hex(16))')
producer=$("$python" -I -c 'from importlib.metadata import version; print(version("harnessie"))')
status=0
"$python" "$here/demo.py" --json --nonce "$nonce" --report-dir "$out/report" \
  > "$out/terminal.json" || status=$?
if [ "$status" -ne 0 ]; then
  exit "$status"
fi
"$python" -I -S "$here/read_cafe.py" "$status" "$nonce" "$out/report/receipt.json" "$producer" \
  < "$out/terminal.json" || exit 2
