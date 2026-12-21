"""Human-safe checksummed identifiers for run and request references.

Adapted from HardGuard25's Python reference implementation at v1.4.0
(https://github.com/snapsynapse/hardguard25, commit
b442b887a7d91369581e84b9dc04eb60a44cbc4f, MIT; see NOTICE): a 25-character
alphabet with ambiguous letters removed, rejection-sampled generation, and a
Mod-25 check digit. tests/test_ids_conformance.py runs the upstream 1.4.0
shared vectors against this module.
"""

from __future__ import annotations

import re
import secrets

ALPHABET = "0123456789ACDFGHJKMNPRUWY"
ALPHABET_SET = frozenset(ALPHABET)
_CHAR_TO_INDEX = {char: idx for idx, char in enumerate(ALPHABET)}
# Only ASCII a-z folds. str.upper() expands U+FB00 to "FF" and maps other
# non-ASCII letters into the alphabet.
_ASCII_UPPER = str.maketrans("abcdefghijklmnopqrstuvwxyz", "ABCDEFGHIJKLMNOPQRSTUVWXYZ")
_REGEX = re.compile(r"^[0-9ACDFGHJKMNPRUWY]+$")
# Punctuation separators plus the pinned Unicode White_Space set. Python's \s
# is a superset (it also matches U+001C to U+001F) and must not be used.
_SEPARATOR_REGEX = re.compile(
    "[-_.\\u0009-\\u000D\\u0020\\u0085\\u00A0\\u1680"
    "\\u2000-\\u200A\\u2028\\u2029\\u202F\\u205F\\u3000]+"
)


def _describe_code_point(text: str) -> str:
    # Errors name the first offending code point and never echo the input, so
    # a logged refusal cannot carry a pasted secret or an injected line.
    for char in text:
        if char not in ALPHABET_SET:
            return f"U+{ord(char):04X}"
    return "U+FFFD"


def generate(length: int, *, check_digit: bool = False) -> str:
    if isinstance(length, bool) or not isinstance(length, int) or length <= 0:
        raise ValueError("length must be a positive integer")
    result: list[str] = []
    while len(result) < length:
        byte_val = secrets.token_bytes(1)[0]
        if byte_val < 225:
            result.append(ALPHABET[byte_val % 25])
    code = "".join(result)
    if check_digit:
        code += check_digit_func(code)
    return code


def validate(input_str: str) -> bool:
    try:
        return bool(_REGEX.match(normalize(input_str)))
    except ValueError:
        return False


def normalize(input_str: str) -> str:
    if not isinstance(input_str, str):
        raise ValueError("input must be a string")
    normalized = _SEPARATOR_REGEX.sub("", input_str).translate(_ASCII_UPPER)
    if not normalized:
        raise ValueError("input must contain at least one identifier character")
    if not _REGEX.match(normalized):
        raise ValueError(f"invalid character {_describe_code_point(normalized)} in input")
    return normalized


def check_digit(code: str) -> str:
    if not code:
        raise ValueError("code must not be empty")
    upper_code = code.translate(_ASCII_UPPER)
    try:
        weighted_sum = 0
        for idx, char in enumerate(upper_code):
            weighted_sum = (weighted_sum + _CHAR_TO_INDEX[char] * ((idx % 25) + 1)) % 25
    except KeyError:
        raise ValueError(
            f"invalid character {_describe_code_point(upper_code)} in code") from None
    return ALPHABET[weighted_sum]


def verify_check_digit(code_with_check: str) -> bool:
    if not isinstance(code_with_check, str) or len(code_with_check) < 2:
        return False
    try:
        normalized = normalize(code_with_check)
        if len(normalized) < 2:
            return False
        return normalized[-1] == check_digit(normalized[:-1])
    except (ValueError, AttributeError):
        return False


check_digit_func = check_digit
