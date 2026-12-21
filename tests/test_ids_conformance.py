"""HardGuard25 1.4.0 shared vectors, run against the vendored identifier module.

The fixture is a byte copy of the upstream conformance file at the revision in
provenance.json. Passing these vectors is evidence for the groups they cover.
It is not a claim that Harnessie ran the upstream cross-runtime verifier.
"""
import hashlib
import json
from pathlib import Path

import pytest

from harness import ids

FIXTURE = Path(__file__).parent / "fixtures" / "hardguard25-1.4.0"
VECTORS = json.loads((FIXTURE / "vectors.json").read_text(encoding="utf-8"))
PROVENANCE = json.loads((FIXTURE / "provenance.json").read_text(encoding="utf-8"))

CONSUMED = {
    "version", "normalize", "normalize_rejection", "validate", "excluded_characters",
    "non_ascii_rejection", "separators", "unicode_whitespace", "check_digit",
    "check_digit_rejection", "verify", "single_substitution_checks",
    "adjacent_transposition_checks", "deterministic_generation", "checksum_repeated",
    "rejection_messages", "undetected_substitutions", "detected_substitutions",
}


def _cases(group: str):
    return pytest.mark.parametrize(
        "vector", VECTORS[group], ids=[f"{group}[{i}]" for i in range(len(VECTORS[group]))])


def _entropy(monkeypatch, values) -> None:
    remaining = list(values)

    def token_bytes(length: int) -> bytes:
        assert length == 1
        assert remaining, "deterministic entropy sequence exhausted"
        return bytes([remaining.pop(0)])

    monkeypatch.setattr(ids.secrets, "token_bytes", token_bytes)


def _substitute(vector: dict) -> str:
    index = vector["position"] - 1
    assert vector["code"][index] != vector["substitute"]
    return vector["code"][:index] + vector["substitute"] + vector["code"][index + 1:]


def test_fixture_is_the_pinned_upstream_revision():
    assert VECTORS["version"] == PROVENANCE["spec_version"] == "1.4.0"
    assert len(PROVENANCE["revision"]) == 40
    for name, digest in PROVENANCE["files"].items():
        assert hashlib.sha256((FIXTURE / name).read_bytes()).hexdigest() == digest, name


def test_every_vector_group_is_consumed():
    # A fixture update that adds a group fails here until a test reads it.
    assert set(VECTORS) == CONSUMED


@_cases("normalize")
def test_normalize(vector):
    assert ids.normalize(vector["input"]) == vector["output"]
    assert ids.normalize(vector["output"]) == vector["output"]


@_cases("separators")
def test_separators(vector):
    assert ids.normalize(vector["input"]) == vector["output"]


@_cases("unicode_whitespace")
def test_pinned_whitespace_is_removed(vector):
    assert ids.normalize(f"AC{vector}DF") == "ACDF"


@_cases("normalize_rejection")
def test_normalize_rejection(vector):
    with pytest.raises(ValueError):
        ids.normalize(vector)
    assert ids.validate(vector) is False


@_cases("validate")
def test_validate(vector):
    assert ids.validate(vector["input"]) is vector["valid"]


@_cases("excluded_characters")
def test_excluded_characters(vector):
    assert ids.validate(f"ACD{vector}123") is False
    with pytest.raises(ValueError):
        ids.normalize(f"ACD{vector}123")


@_cases("non_ascii_rejection")
def test_non_ascii_is_rejected_by_every_parser(vector):
    assert ids.validate(vector) is False
    assert ids.verify_check_digit(vector) is False
    with pytest.raises(ValueError):
        ids.normalize(vector)
    with pytest.raises(ValueError):
        ids.check_digit(vector)


@_cases("check_digit")
def test_check_digit(vector):
    assert ids.check_digit(vector["code"]) == vector["digit"]


@_cases("check_digit_rejection")
def test_check_digit_rejection(vector):
    with pytest.raises(ValueError):
        ids.check_digit(vector)


@_cases("verify")
def test_verify(vector):
    assert ids.verify_check_digit(vector["input"]) is vector["valid"]


@_cases("single_substitution_checks")
def test_single_substitution_profile(vector):
    code, digit = vector["code"], vector["check_digit"]
    assert ids.check_digit(code) == digit
    mutations = [code[:i] + char + code[i + 1:] + digit
                 for i, original in enumerate(code)
                 for char in ids.ALPHABET if char != original]
    caught = sum(not ids.verify_check_digit(mutated) for mutated in mutations)
    assert (caught, len(mutations)) == (vector["caught"], vector["total"])


@_cases("adjacent_transposition_checks")
def test_adjacent_transposition_profile(vector):
    code, digit = vector["code"], vector["check_digit"]
    assert ids.check_digit(code) == digit
    mutations = [code[:i] + code[i + 1] + code[i] + code[i + 2:] + digit
                 for i in range(len(code) - 1) if code[i] != code[i + 1]]
    caught = sum(not ids.verify_check_digit(mutated) for mutated in mutations)
    assert (caught, len(mutations)) == (vector["caught"], vector["total"])


@_cases("deterministic_generation")
def test_deterministic_generation(vector, monkeypatch):
    _entropy(monkeypatch, bytes.fromhex(vector["bytes_hex"]))
    assert ids.generate(vector["length"]) == vector["output"]


@_cases("checksum_repeated")
def test_repeated_checksum_matches_exact_integer_oracle(vector):
    character, count = vector["character"], vector["count"]
    expected = ids.ALPHABET[(ids.ALPHABET.index(character) * count * (count + 1) // 2) % 25]
    assert vector["digit"] == expected
    assert ids.check_digit(character * count) == expected
    assert ids.verify_check_digit(character * count + expected) is True


@_cases("rejection_messages")
@pytest.mark.parametrize("parser", [ids.normalize, ids.check_digit], ids=["normalize", "check_digit"])
def test_rejection_names_code_point_and_never_echoes_input(vector, parser):
    with pytest.raises(ValueError) as refusal:
        parser(vector["input"])
    message = str(refusal.value)
    assert vector["code_point"] in message
    assert vector["forbidden"] not in message
    # A chained lookup error would carry the offending character into tracebacks.
    assert refusal.value.__cause__ is None
    assert refusal.value.__context__ is None or refusal.value.__suppress_context__
    assert ids.validate(vector["input"]) is False
    assert ids.verify_check_digit(vector["input"]) is False


@_cases("undetected_substitutions")
def test_known_blind_spots_are_reproduced(vector):
    mutated = _substitute(vector)
    assert ids.check_digit(vector["code"]) == vector["check_digit"]
    assert ids.check_digit(mutated) == vector["check_digit"]
    assert ids.verify_check_digit(mutated + vector["check_digit"]) is True


@_cases("detected_substitutions")
def test_detected_substitutions_are_reproduced(vector):
    mutated = _substitute(vector)
    assert ids.check_digit(mutated) != vector["check_digit"]
    assert ids.verify_check_digit(mutated + vector["check_digit"]) is False


# The specification requires deterministic byte streams through the production
# generator for the acceptance boundary, rejection path, residue mapping,
# refill and entropy failure. The shared vectors cover only three streams.

def test_generate_maps_every_accepted_byte_residue(monkeypatch):
    _entropy(monkeypatch, range(225))
    assert ids.generate(225) == ids.ALPHABET * 9


def test_generate_rejects_bytes_225_through_255_and_refills(monkeypatch):
    _entropy(monkeypatch, [*range(225, 256), 0, 24])
    assert ids.generate(2) == "0Y"


def test_generate_appends_check_digit_to_deterministic_payload(monkeypatch):
    _entropy(monkeypatch, [0, 1, 2])
    assert ids.generate(3, check_digit=True) == "0128"


def test_generate_fails_closed_when_entropy_is_unavailable(monkeypatch):
    def unavailable(_length):
        raise OSError("entropy unavailable")

    monkeypatch.setattr(ids.secrets, "token_bytes", unavailable)
    with pytest.raises(OSError):
        ids.generate(8)


@pytest.mark.parametrize("length", [0, -1, True, 2.0, "5", None])
def test_generate_refuses_a_length_that_is_not_a_positive_integer(length):
    with pytest.raises(ValueError):
        ids.generate(length)


@pytest.mark.parametrize("value", [None, 123, b"ACDF"])
def test_parsers_refuse_non_strings_without_raising_from_predicates(value):
    with pytest.raises(ValueError):
        ids.normalize(value)
    assert ids.validate(value) is False
    assert ids.verify_check_digit(value) is False


def test_verification_needs_a_payload_and_a_check_character():
    assert ids.verify_check_digit("1") is False
    assert ids.verify_check_digit("-1-") is False
    assert ids.verify_check_digit("1-1") is True
