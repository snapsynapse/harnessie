"""Independent strict reader for the reviewed Café success only. Standard library."""

import json
import re
import sys
from datetime import datetime
from pathlib import Path


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate member")
    return result


def load(raw):
    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique)


def canonical(record):
    # Python equality alone equates False with 0 and True with 1.
    return json.dumps(record, sort_keys=True, allow_nan=False)


def accepted(stdout, status, nonce, receipt, producer_version=None):
    if status != "0" or not re.fullmatch(r"[A-Za-z0-9_-]{1,96}", nonce):
        return False
    try:
        record = load(stdout)
        if not isinstance(record, dict) or not re.fullmatch(
            r"[a-f0-9]{32}", record["invocation_id"]
        ):
            return False
        finished = record["finished"]
        if not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|\+00:00)", finished):
            return False
        datetime.fromisoformat(finished)
        expected = load(Path(__file__).with_name("valid.json").read_bytes())
        if producer_version is not None:
            if not producer_version:
                return False
            expected["producer"] = producer_version
        expected.update(nonce=nonce, invocation_id=record["invocation_id"], finished=finished)
        return canonical(record) == canonical(expected) == canonical(load(receipt.read_bytes()))
    except (ValueError, KeyError, TypeError, OSError, RecursionError):
        return False


if __name__ == "__main__":
    if len(sys.argv) not in (4, 5) or not accepted(
        sys.stdin.buffer.read(), sys.argv[1], sys.argv[2], Path(sys.argv[3]), *sys.argv[4:]
    ):
        sys.exit("Café evidence incomplete or inconsistent")
    print("Café comparison and delivered receipt agree")
