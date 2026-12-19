# -*- coding: utf-8 -*-
#
# MIT License
#
# Copyright (c) 2026 Paymos Labs
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

"""Paymos Crypto Payments shortcode plugin and stdlib helpers for Nikola v8.

Provides:
- ``paymos`` shortcode: XSS-safe Hosted Checkout button strictly allowlisted to
  ``https://checkout.paymos.io/invoice/{id}`` and ``https://pay.paymos.io/i/{id}``
  with zero external scripts or CDN loads.
- ``paymos_badge`` shortcode: semantic HTML badge showing Paymos's 4 stablecoins
  (USDT, USDC, USD1, DAI), gold-backed XAUT, and 13 mainnet deposit networks
  (11 Payment Channel & withdrawal networks; NEAR and SUI are deposit-only).
- Pure Python 3.9+ stdlib helpers for backend Paymos integrations:
  canonical HMAC-SHA256 request signing against ``https://api.paymos.io``,
  constant-time ``X-Webhook-Signature`` verification with dual-``v1`` and
  primary/previous ``whsec_*`` rotation, RFC 9457 ``ProblemDetails``, and
  linear-time fail-closed secret redaction (``redact_secrets`` and
  ``redact_and_truncate``).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import json
import re
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import Enum
from types import MappingProxyType
from typing import Any, NoReturn, Optional, Union
from urllib.parse import quote, unquote, urlsplit

try:
    from nikola.plugin_categories import ShortcodePlugin as _NikolaShortcodePlugin
except ImportError:  # pragma: no cover - fallback for standalone unit testing without Nikola

    class _NikolaShortcodePlugin:  # type: ignore[no-redef]
        """Minimal ShortcodePlugin fallback when imported outside Nikola."""

        name = "dummy_shortcode_plugin"
        site: Any = None

        def set_site(self, site: Any) -> Any:
            self.site = site
            if site is not None and hasattr(site, "register_shortcode"):
                site.register_shortcode(self.name, self.handler)
            return None


__all__ = (
    "API_BASE_URL",
    "ALLOWED_BADGE_VARIANTS",
    "ALLOWED_THEMES",
    "AUTHORIZATION_SCHEME",
    "CHECKOUT_HOSTS",
    "CHECKOUT_INVOICE_PREFIX",
    "CRYPTO_CURRENCIES",
    "CRYPTO_MINOR_UNITS",
    "DEFAULT_LABEL",
    "DEFAULT_OPEN_IN_NEW_TAB",
    "DEFAULT_THEME",
    "DEFAULT_WEBHOOK_TOLERANCE_SECONDS",
    "DEPOSIT_NETWORKS",
    "DEPOSIT_ONLY_NETWORKS",
    "FIAT_CURRENCIES",
    "FIAT_MINOR_UNITS",
    "GOLD_BACKED_ASSETS",
    "INVOICE_STATUSES",
    "INVOICE_WEBHOOK_EVENTS",
    "MAX_UNIX_TIMESTAMP",
    "MAX_WEBHOOK_TOLERANCE_SECONDS",
    "MIN_WEBHOOK_TOLERANCE_SECONDS",
    "PAYMENT_CHANNEL_NETWORKS",
    "PAYMENT_CHANNEL_WEBHOOK_EVENTS",
    "PAY_INVOICE_PREFIX",
    "PLUGIN_VERSION",
    "PROBLEM_CONTENT_TYPE",
    "PROBLEM_TYPE_PREFIX",
    "REDACTED",
    "REQUEST_TIMESTAMP_HEADER",
    "STABLECOINS",
    "SUPPORTED_CURRENCIES",
    "SUPPORTED_CURRENCY_MINOR_UNITS",
    "USER_AGENT",
    "WEBHOOK_EVENTS",
    "WEBHOOK_SIGNATURE_HEADER",
    "WITHDRAWAL_NETWORKS",
    "WITHDRAWAL_WEBHOOK_EVENTS",
    "InvoiceStatus",
    "ParsedWebhookHeader",
    "PaymosShortcode",
    "ProblemDetails",
    "SignedRequest",
    "WebhookPayloadError",
    "WebhookVerificationError",
    "WebhookVerificationResult",
    "build_hosted_checkout_url",
    "build_problem_details",
    "build_string_to_sign",
    "build_webhook_signature_header",
    "canonicalize_query",
    "is_invoice_status",
    "is_webhook_event",
    "parse_problem_details",
    "parse_webhook_event",
    "parse_webhook_signature_header",
    "problem_response_headers",
    "redact_and_truncate",
    "redact_secrets",
    "render_paymos_badge",
    "render_paymos_button",
    "rfc3986_encode",
    "sha256_body_hash",
    "sign_request",
    "sign_webhook_payload",
    "validate_amount",
    "validate_api_key_secret_pair",
    "validate_bool",
    "validate_css_classes",
    "validate_currency",
    "validate_hosted_checkout_url",
    "validate_invoice_id",
    "validate_request_path",
    "validate_text",
    "validate_theme",
    "verify_webhook_signature",
    "verify_webhook_signature_detailed",
)

# ---------------------------------------------------------------------------
# 1. Canonical Paymos Constants (Zero-Drift Product & Wire Truths)
# ---------------------------------------------------------------------------

PLUGIN_VERSION = "1.0.0"
USER_AGENT = f"paymos-nikola/{PLUGIN_VERSION}"

# Single API host shared by both Production (pk_live_*/rk_live_*) and
# Sandbox (pk_test_*/rk_test_*).
API_BASE_URL = "https://api.paymos.io"

CHECKOUT_HOSTS: tuple[str, ...] = ("checkout.paymos.io", "pay.paymos.io")
CHECKOUT_INVOICE_PREFIX = "https://checkout.paymos.io/invoice/"
PAY_INVOICE_PREFIX = "https://pay.paymos.io/i/"

AUTHORIZATION_SCHEME = "HMAC-SHA256"
REQUEST_TIMESTAMP_HEADER = "X-Request-Timestamp"
WEBHOOK_SIGNATURE_HEADER = "X-Webhook-Signature"

PROBLEM_CONTENT_TYPE = "application/problem+json; charset=utf-8"
PROBLEM_TYPE_PREFIX = "https://paymos.io/docs/errors/codes#"
REDACTED = "[REDACTED]"

DEFAULT_THEME = "dark"
DEFAULT_OPEN_IN_NEW_TAB = True
DEFAULT_LABEL = "Pay with crypto"
DEFAULT_STRICT = True

ALLOWED_THEMES: tuple[str, ...] = ("dark", "light")
ALLOWED_BADGE_VARIANTS: tuple[str, ...] = ("assets", "networks", "full")

DEFAULT_WEBHOOK_TOLERANCE_SECONDS = 300
MIN_WEBHOOK_TOLERANCE_SECONDS = 0
MAX_WEBHOOK_TOLERANCE_SECONDS = 86_400
MAX_UNIX_TIMESTAMP = 999_999_999_999
_MAX_WEBHOOK_HEADER_LENGTH = 8192
_MAX_WEBHOOK_SIGNATURES = 16
_MAX_WEBHOOK_SECRETS = 8
_MAX_WEBHOOK_JSON_DEPTH = 32
_MAX_DECODE_PASSES = 6
_MAX_URL_LENGTH = 2048
_MAX_CSS_CLASSES = 8
_MAX_LABEL_LENGTH = 120
_MAX_ARIA_LABEL_LENGTH = 200
_MAX_BADGE_TITLE_LENGTH = 120

# 4 supported stablecoins (2 invoice decimal places).
STABLECOINS: tuple[str, ...] = ("USDT", "USDC", "USD1", "DAI")

# 1 supported gold-backed asset (6 invoice decimal places; kept strictly
# separate from stablecoins).
GOLD_BACKED_ASSETS: tuple[str, ...] = ("XAUT",)

# All 5 supported crypto assets.
CRYPTO_CURRENCIES: tuple[str, ...] = STABLECOINS + GOLD_BACKED_ASSETS

CRYPTO_MINOR_UNITS: Mapping[str, int] = MappingProxyType(
    {
        "USDT": 2,
        "USDC": 2,
        "USD1": 2,
        "DAI": 2,
        "XAUT": 6,
    }
)

# Canonical 45 ISO 4217 fiat invoicing currencies mapped to exact minor units:
# - 4 zero-decimal currencies: JPY, KRW, VND, CLP
# - 2 three-decimal currencies: BHD, KWD
# - 39 two-decimal currencies
FIAT_MINOR_UNITS: Mapping[str, int] = MappingProxyType(
    {
        # 0 decimals (4)
        "JPY": 0,
        "KRW": 0,
        "VND": 0,
        "CLP": 0,
        # 3 decimals (2)
        "BHD": 3,
        "KWD": 3,
        # 2 decimals (39)
        "USD": 2,
        "EUR": 2,
        "GBP": 2,
        "CHF": 2,
        "CAD": 2,
        "AUD": 2,
        "NZD": 2,
        "PLN": 2,
        "CZK": 2,
        "DKK": 2,
        "SEK": 2,
        "NOK": 2,
        "HUF": 2,
        "RUB": 2,
        "UAH": 2,
        "GEL": 2,
        "CNY": 2,
        "HKD": 2,
        "INR": 2,
        "IDR": 2,
        "MYR": 2,
        "PHP": 2,
        "THB": 2,
        "PKR": 2,
        "SGD": 2,
        "BRL": 2,
        "MXN": 2,
        "ARS": 2,
        "TRY": 2,
        "AED": 2,
        "ILS": 2,
        "NGN": 2,
        "ZAR": 2,
        "BDT": 2,
        "BMD": 2,
        "LKR": 2,
        "MMK": 2,
        "SAR": 2,
        "TWD": 2,
    }
)

FIAT_CURRENCIES: tuple[str, ...] = tuple(FIAT_MINOR_UNITS.keys())

SUPPORTED_CURRENCY_MINOR_UNITS: Mapping[str, int] = MappingProxyType(
    {**FIAT_MINOR_UNITS, **CRYPTO_MINOR_UNITS}
)
SUPPORTED_CURRENCIES: tuple[str, ...] = FIAT_CURRENCIES + CRYPTO_CURRENCIES

# 13 mainnet invoice deposit networks.
DEPOSIT_NETWORKS: tuple[str, ...] = (
    "TRC20",
    "ERC20",
    "BEP20",
    "POLYGON",
    "ARBITRUM",
    "OPTIMISM",
    "BASE",
    "TON",
    "AVAX",
    "SOL",
    "NEAR",
    "SUI",
    "PLASMA",
)

# 11 mainnet Payment Channel and withdrawal networks (NEAR and SUI are deposit-only).
WITHDRAWAL_NETWORKS: tuple[str, ...] = (
    "TRC20",
    "ERC20",
    "BEP20",
    "POLYGON",
    "ARBITRUM",
    "OPTIMISM",
    "BASE",
    "TON",
    "AVAX",
    "SOL",
    "PLASMA",
)
PAYMENT_CHANNEL_NETWORKS: tuple[str, ...] = WITHDRAWAL_NETWORKS
DEPOSIT_ONLY_NETWORKS: tuple[str, ...] = ("NEAR", "SUI")


class InvoiceStatus(str, Enum):
    """Canonical Paymos invoice statuses (9)."""

    AWAITING_CLIENT = "awaiting_client"
    AWAITING_PAYMENT = "awaiting_payment"
    CONFIRMING = "confirming"
    UNDERPAID_WAITING = "underpaid_waiting"
    PAID = "paid"
    PAID_OVER = "paid_over"
    UNDERPAID = "underpaid"
    EXPIRED = "expired"
    CANCELLED = "cancelled"


INVOICE_STATUSES: tuple[str, ...] = tuple(item.value for item in InvoiceStatus)

# Canonical Paymos webhook event types (18 total: 9 invoice + 3 payment channel + 6 withdrawal).
INVOICE_WEBHOOK_EVENTS: tuple[str, ...] = (
    "invoice.awaiting_payment",
    "invoice.confirming",
    "invoice.underpaid_waiting",
    "invoice.paid",
    "invoice.paid_over",
    "invoice.underpaid",
    "invoice.expired",
    "invoice.cancelled",
    "invoice.paid_late",
)

PAYMENT_CHANNEL_WEBHOOK_EVENTS: tuple[str, ...] = (
    "payment_channel.deposit.confirming",
    "payment_channel.deposit.reorged",
    "payment_channel.deposit.confirmed",
)

WITHDRAWAL_WEBHOOK_EVENTS: tuple[str, ...] = (
    "withdrawal.created",
    "withdrawal.processing",
    "withdrawal.completed",
    "withdrawal.failed",
    "withdrawal.cancelled",
    "withdrawal.completion_rewound",
)

WEBHOOK_EVENTS: tuple[str, ...] = (
    INVOICE_WEBHOOK_EVENTS +
    PAYMENT_CHANNEL_WEBHOOK_EVENTS +
    WITHDRAWAL_WEBHOOK_EVENTS
)

_INVOICE_STATUS_SET = frozenset(INVOICE_STATUSES)
_WEBHOOK_EVENT_SET = frozenset(WEBHOOK_EVENTS)

HTTP_STATUS_TITLES: Mapping[int, str] = MappingProxyType(
    {
        400: "Bad Request",
        401: "Unauthorized",
        403: "Forbidden",
        404: "Not Found",
        405: "Method Not Allowed",
        409: "Conflict",
        410: "Gone",
        413: "Payload Too Large",
        415: "Unsupported Media Type",
        422: "Unprocessable Content",
        429: "Too Many Requests",
        500: "Internal Server Error",
        502: "Bad Gateway",
        503: "Service Unavailable",
    }
)


def is_invoice_status(status: Any) -> bool:
    """Return ``True`` iff ``status`` is one of the 9 canonical Paymos invoice statuses."""
    return isinstance(status, str) and status in _INVOICE_STATUS_SET


def is_webhook_event(event_type: Any) -> bool:
    """Return ``True`` iff ``event_type`` is one of the 18 canonical Paymos webhook events."""
    return isinstance(event_type, str) and event_type in _WEBHOOK_EVENT_SET


# ---------------------------------------------------------------------------
# 2. Regular Expressions & Fail-Closed Secret Redaction
# ---------------------------------------------------------------------------

RawBodyInput = Union[bytes, bytearray, memoryview, str]
SecretInput = Union[str, Sequence[str]]

# Strict Hosted Checkout URL patterns using \Z (never $, which matches before \n).
_CHECKOUT_URL_RE = re.compile(
    r"^https://(?:checkout\.paymos\.io/invoice|pay\.paymos\.io/i)/([A-Za-z0-9_-]{1,128})\Z",
    re.ASCII,
)
_INVOICE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}\Z", re.ASCII)
_EMBEDDED_KEY_PREFIXES: tuple[str, ...] = (
    "sk_live_",
    "sk_test_",
    "rk_live_",
    "rk_test_",
    "pk_live_",
    "pk_test_",
    "rs_live_",
    "rs_test_",
    "whsec_",
)

_AMOUNT_RE = re.compile(r"^(?:0|[1-9][0-9]{0,11})(?:\.[0-9]+)?\Z", re.ASCII)
_CSS_CLASS_TOKEN_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}\Z", re.ASCII)
_CONTROL_OR_LINE_SEP_RE = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")
_CONTROL_OR_C1_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_HEADER_VALUE_FORBIDDEN_RE = re.compile(r"[\x00-\x08\x0a-\x1f\x7f-\x9f]")
_RFC9110_HEADER_NAME_RE = re.compile(r"^[A-Za-z0-9!#$%&'*+\-.^_`|~]+\Z", re.ASCII)
_NON_VISIBLE_ASCII_RE = re.compile(r"[^\x21-\x7e]")

_API_KEY_PAIR_RE = re.compile(r"^(pk|rk)_(live|test)_([!-9;-~]+)\Z", re.ASCII)
_API_SECRET_PAIR_RE = re.compile(r"^sk_(live|test)_([\x21-\x7e]+)\Z", re.ASCII)
_WEBHOOK_SECRET_RE = re.compile(r"^whsec_[\x21-\x7e]+\Z", re.ASCII)

_ASCII_METHOD_RE = re.compile(r"^[A-Za-z]+\Z", re.ASCII)
_CANONICAL_POSITIVE_INT_RE = re.compile(r"^[1-9][0-9]*\Z", re.ASCII)
_LOWER_HEX_64_RE = re.compile(r"^[0-9a-f]{64}\Z", re.ASCII)
_PRINTABLE_ASCII_PATH_RE = re.compile(r"^/[\x21-\x7e]*\Z", re.ASCII)
_BAD_PERCENT_ESCAPE_RE = re.compile(r"%(?![0-9A-Fa-f]{2})", re.ASCII)
_ENCODED_TRAVERSAL_RE = re.compile(r"%(?:25|2e|2f|5c|00|0a|0d|3f|23)", re.IGNORECASE | re.ASCII)
_ENCODED_CONTROL_RE = re.compile(r"%(?:0[0-9a-f]|1[0-9a-f]|7f)", re.IGNORECASE | re.ASCII)
_INVALID_QUERY_RE = re.compile(r"[\x00-\x1f\x7f\s#]")
_PROBLEM_CODE_RE = re.compile(r"^[a-z0-9][a-z0-9_]{0,63}\Z", re.ASCII)

_SECRET_TOKEN_RE = re.compile(
    r"(?:(?:pk|rk|sk|rs)_(?:live|test)_|whsec_)[A-Za-z0-9_+/=.~!-]+",
    re.IGNORECASE | re.ASCII,
)
_AUTH_HEADER_TOKEN_RE = re.compile(
    r"(HMAC-SHA256(?:[\s+]|%09|\\t)+)([^\s,\"'}\];\\]+)",
    re.IGNORECASE | re.ASCII,
)
_WEBHOOK_SIGNATURE_TOKEN_RE = re.compile(
    r"(?:t=[0-9]{1,12}(?:,v1=[0-9a-fA-F]{64})+|v1=[0-9a-fA-F]{64})",
    re.IGNORECASE | re.ASCII,
)
_SENSITIVE_HEADER_RE = re.compile(
    r"^(?:authorization|proxy-authorization|cookie|set-cookie|"
    r"x-webhook-signature|x-.*(?:secret|token|key|signature))\Z",
    re.IGNORECASE | re.ASCII,
)


@dataclass(frozen=True)
class _MappedDecodeState:
    text: str
    starts: list[int]
    ends: list[int]


def _is_hex_digit(code: int) -> bool:
    return (0x30 <= code <= 0x39) or (0x41 <= code <= 0x46) or (0x61 <= code <= 0x66)


def _is_ascii_word_char(code: int) -> bool:
    return (
        (0x30 <= code <= 0x39) or
        (0x41 <= code <= 0x5A) or
        (0x61 <= code <= 0x7A) or
        code == 0x5F
    )


def _decode_escape_codepoint(cp: int) -> Optional[str]:
    """Map printable ASCII and control-byte escapes to boundary-preserving characters."""
    if 0x20 <= cp <= 0x7E:
        return chr(cp)
    if cp == 0x09:
        return "\t"
    if (0x00 <= cp <= 0x1F) or cp == 0x7F:
        return " "
    return None


def _is_control_boundary_code_point(cp: int) -> bool:
    return (
        (0x00 <= cp <= 0x1F) or
        cp == 0x7F or
        (0x80 <= cp <= 0x9F) or
        cp == 0x2028 or
        cp == 0x2029
    )


def _parse_hex_slice(text: str, start: int, length: int) -> int:
    end = start + length
    if start < 0 or end > len(text):
        return -1
    for idx in range(start, end):
        if not _is_hex_digit(ord(text[idx])):
            return -1
    return int(text[start:end], 16)


def _is_secret_start_boundary(text: str, idx: int) -> bool:
    if idx <= 0:
        return True
    prev_code = ord(text[idx - 1])
    if not _is_ascii_word_char(prev_code):
        return True
    if (
        idx >= 2 and
        ord(text[idx - 2]) == 0x5C and
        prev_code in (0x6E, 0x72, 0x74, 0x62, 0x66, 0x76, 0x30)
    ):
        return True
    if idx >= 3 and ord(text[idx - 3]) == 0x25:
        cp = _parse_hex_slice(text, idx - 2, 2)
        if cp >= 0 and _is_control_boundary_code_point(cp):
            return True
    if (
        idx >= 9 and
        ord(text[idx - 9]) == 0x25 and
        ord(text[idx - 6]) == 0x25 and
        ord(text[idx - 3]) == 0x25 and
        _parse_hex_slice(text, idx - 8, 2) == 0xE2 and
        _parse_hex_slice(text, idx - 5, 2) == 0x80 and
        _parse_hex_slice(text, idx - 2, 2) in (0xA8, 0xA9)
    ):
        return True
    if idx >= 4 and ord(text[idx - 4]) == 0x5C and ord(text[idx - 3]) == 0x78:
        cp = _parse_hex_slice(text, idx - 2, 2)
        if cp >= 0 and _is_control_boundary_code_point(cp):
            return True
    if idx >= 6 and ord(text[idx - 6]) == 0x5C and ord(text[idx - 5]) == 0x75:
        cp = _parse_hex_slice(text, idx - 4, 4)
        if cp >= 0 and _is_control_boundary_code_point(cp):
            return True
    return False


def _is_secret_end_boundary(text: str, end_idx: int) -> bool:
    if end_idx >= len(text):
        return True
    ch = ord(text[end_idx])
    return not (_is_ascii_word_char(ch) or ch in (0x2B, 0x2F, 0x3D, 0x2D, 0x2E, 0x7E, 0x21))


def _decode_one_pass(state: _MappedDecodeState) -> tuple[_MappedDecodeState, bool]:
    text = state.text
    starts = state.starts
    ends = state.ends
    length = len(text)
    out_chars: list[str] = []
    out_starts: list[int] = []
    out_ends: list[int] = []
    changed = False
    i = 0

    while i < length:
        ch = ord(text[i])
        if ch == 0x5C:
            j = i
            while j < length and ord(text[j]) == 0x5C:
                j += 1
            if j < length:
                next_ch = ord(text[j])
                run_len = j - i
                decoded_char: Optional[str] = None
                escape_end_idx = -1

                if next_ch == 0x2F:
                    decoded_char = "/"
                    escape_end_idx = j
                elif next_ch == 0x78 and j + 2 < length:
                    cp = _parse_hex_slice(text, j + 1, 2)
                    if cp >= 0:
                        decoded_char = _decode_escape_codepoint(cp)
                        if decoded_char is not None:
                            escape_end_idx = j + 2
                elif next_ch == 0x75 and j + 2 < length and ord(text[j + 1]) == 0x7B:
                    close_idx = -1
                    max_close = min(length - 1, j + 8)
                    for k in range(j + 2, max_close + 1):
                        if ord(text[k]) == 0x7D:
                            close_idx = k
                            break
                    hex_len = close_idx - (j + 2)
                    if close_idx != -1 and 1 <= hex_len <= 6:
                        cp = _parse_hex_slice(text, j + 2, hex_len)
                        if cp >= 0:
                            decoded_char = _decode_escape_codepoint(cp)
                            if decoded_char is not None:
                                escape_end_idx = close_idx
                elif next_ch == 0x75 and j + 4 < length:
                    cp = _parse_hex_slice(text, j + 1, 4)
                    if cp >= 0:
                        decoded_char = _decode_escape_codepoint(cp)
                        if decoded_char is not None:
                            escape_end_idx = j + 4

                if decoded_char is not None:
                    if run_len >= 3 and (run_len % 2) == 1:
                        out_chars.append("\\")
                        out_starts.append(starts[i])
                        out_ends.append(ends[j - 2])
                        out_chars.append(decoded_char)
                        out_starts.append(starts[j - 1])
                        out_ends.append(ends[escape_end_idx])
                    else:
                        out_chars.append(decoded_char)
                        out_starts.append(starts[i])
                        out_ends.append(ends[escape_end_idx])
                    changed = True
                    i = escape_end_idx + 1
                    continue

            out_chars.extend("\\" * (j - i))
            out_starts.extend(starts[i:j])
            out_ends.extend(ends[i:j])
            i = j
            continue

        if ch == 0x25 and i + 2 < length:
            cp = _parse_hex_slice(text, i + 1, 2)
            if cp >= 0:
                decoded_pct = _decode_escape_codepoint(cp)
                if decoded_pct is not None:
                    out_chars.append(decoded_pct)
                    out_starts.append(starts[i])
                    out_ends.append(ends[i + 2])
                    changed = True
                    i += 3
                    continue

        out_chars.append(text[i])
        out_starts.append(starts[i])
        out_ends.append(ends[i])
        i += 1

    return _MappedDecodeState("".join(out_chars), out_starts, out_ends), changed


def _build_decoded_states(text: str) -> list[_MappedDecodeState]:
    length = len(text)
    initial = _MappedDecodeState(text, list(range(length)), list(range(1, length + 1)))
    states = [initial]
    if "\\" not in text and "%" not in text:
        return states
    current = initial
    for _ in range(_MAX_DECODE_PASSES):
        next_state, changed = _decode_one_pass(current)
        if not changed:
            break
        current = next_state
        states.append(current)
    return states


def _to_ascii_lower(text: str) -> str:
    """Length-preserving ASCII-only lowercasing (safe for U+0130)."""
    out: list[str] = []
    last = 0
    for idx, ch in enumerate(text):
        code = ord(ch)
        if 0x41 <= code <= 0x5A:
            if idx > last:
                out.append(text[last:idx])
            out.append(chr(code + 0x20))
            last = idx + 1
    if last == 0:
        return text
    if last < len(text):
        out.append(text[last:])
    return "".join(out)


def _sort_unique_secrets(secrets: Sequence[str]) -> list[str]:
    unique = {s for s in secrets if isinstance(s, str) and len(s) > 0}
    return sorted(unique, key=len, reverse=True)


def _safe_url_encode(value: str) -> Optional[str]:
    try:
        return quote(value, safe="")
    except UnicodeEncodeError:
        return None


def _collect_substring_spans(
    haystack: str,
    needle: str,
    case_insensitive: bool,
    starts: list[int],
    ends: list[int],
    spans: list[tuple[int, int]],
) -> None:
    needle_len = len(needle)
    hay_len = len(haystack)
    if needle_len == 0 or needle_len > hay_len:
        return
    search_haystack = _to_ascii_lower(haystack) if case_insensitive else haystack
    search_needle = _to_ascii_lower(needle) if case_insensitive else needle
    pos = 0
    while pos <= hay_len - needle_len:
        idx = search_haystack.find(search_needle, pos)
        if idx == -1:
            break
        end_idx = idx + needle_len - 1
        if 0 <= idx <= end_idx < len(starts) and end_idx < len(ends):
            span_start = starts[idx]
            span_end = ends[end_idx]
            if span_end > span_start >= 0:
                spans.append((span_start, span_end))
        pos = idx + needle_len


def _collect_match_spans_on_state(
    state: _MappedDecodeState,
    original_input: str,
    sorted_secrets: list[str],
    spans: list[tuple[int, int]],
) -> None:
    text = state.text
    starts = state.starts
    ends = state.ends

    for secret in sorted_secrets:
        _collect_substring_spans(text, secret, False, starts, ends, spans)
        try:
            json_escaped_utf8 = json.dumps(secret, ensure_ascii=False)[1:-1]
        except (TypeError, ValueError):
            json_escaped_utf8 = secret
        if json_escaped_utf8 != secret:
            _collect_substring_spans(text, json_escaped_utf8, False, starts, ends, spans)
        try:
            json_escaped_ascii = json.dumps(secret, ensure_ascii=True)[1:-1]
        except (TypeError, ValueError):
            json_escaped_ascii = secret
        if json_escaped_ascii not in (secret, json_escaped_utf8):
            _collect_substring_spans(text, json_escaped_ascii, True, starts, ends, spans)
        if "/" in secret:
            _collect_substring_spans(text, secret.replace("/", "\\/"), False, starts, ends, spans)
        url_encoded = _safe_url_encode(secret)
        if url_encoded is not None and url_encoded != secret:
            _collect_substring_spans(text, url_encoded, True, starts, ends, spans)

    for match in _AUTH_HEADER_TOKEN_RE.finditer(text):
        token = match.group(2)
        if token and token != REDACTED:
            spans.append((starts[match.start(2)], ends[match.end(2) - 1]))

    orig_len = len(original_input)
    for match in _WEBHOOK_SIGNATURE_TOKEN_RE.finditer(text):
        match_start = match.start()
        match_end_excl = match.end()
        orig_start = starts[match_start]
        has_escape_boundary = orig_start < orig_len and ord(original_input[orig_start]) in (
            0x5C,
            0x25,
        )
        end_ok = match_end_excl >= len(text) or not _is_ascii_word_char(ord(text[match_end_excl]))
        if (_is_secret_start_boundary(text, match_start) or has_escape_boundary) and end_ok:
            spans.append((orig_start, ends[match_end_excl - 1]))

    for match in _SECRET_TOKEN_RE.finditer(text):
        match_start = match.start()
        match_end_excl = match.end()
        orig_start = starts[match_start]
        has_escape_boundary = orig_start < orig_len and ord(original_input[orig_start]) in (
            0x5C,
            0x25,
        )
        if (
            (_is_secret_start_boundary(text, match_start) or has_escape_boundary) and
            _is_secret_end_boundary(text, match_end_excl)
        ):
            spans.append((orig_start, ends[match_end_excl - 1]))


def _merge_spans(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    valid = [(s, e) for s, e in spans if s >= 0 and e > s]
    if len(valid) <= 1:
        return valid
    valid.sort(key=lambda item: (item[0], -item[1]))
    merged: list[tuple[int, int]] = [valid[0]]
    for start, end in valid[1:]:
        last_start, last_end = merged[-1]
        if start <= last_end:
            if end > last_end:
                merged[-1] = (last_start, end)
        else:
            merged.append((start, end))
    return merged


def redact_secrets(text: str, secrets: Sequence[str] = ()) -> str:
    """Redact raw, percent-encoded, and JSON ``\\u00XX``-escaped Paymos secrets in O(N) time."""
    if not isinstance(text, str) or len(text) == 0:
        return text if isinstance(text, str) else ""

    sorted_secrets = _sort_unique_secrets(secrets)
    states = _build_decoded_states(text)
    spans: list[tuple[int, int]] = []
    for state in states:
        _collect_match_spans_on_state(state, text, sorted_secrets, spans)

    if not spans:
        return text

    merged = _merge_spans(spans)
    if not merged:
        return text

    parts: list[str] = []
    cursor = 0
    for start, end in merged:
        if start > cursor:
            parts.append(text[cursor:start])
        parts.append(REDACTED)
        cursor = end
    if cursor < len(text):
        parts.append(text[cursor:])
    return "".join(parts)


def redact_and_truncate(
    text: str,
    max_len: int,
    secrets: Sequence[str] = (),
    *,
    ellipsis: str = "...",
) -> str:
    """Redact secrets first, then truncate to ``<= max_len`` without ever splitting ``[REDACTED]``."""
    if isinstance(max_len, bool) or not isinstance(max_len, int) or max_len < 0:
        raise ValueError("max_len must be a non-negative integer.")
    if not isinstance(ellipsis, str):
        raise TypeError("ellipsis must be a string.")
    if max_len == 0:
        return ""

    redacted = redact_secrets(text, secrets)
    if len(redacted) <= max_len:
        return redacted

    # Find every [REDACTED] span so truncation NEVER cuts through a marker.
    redacted_spans: list[tuple[int, int]] = []
    marker_len = len(REDACTED)
    search_pos = 0
    while True:
        found = redacted.find(REDACTED, search_pos)
        if found == -1:
            break
        redacted_spans.append((found, found + marker_len))
        search_pos = found + marker_len

    eff_ellipsis = ellipsis if len(ellipsis) <= max_len else ""
    cut = max_len - len(eff_ellipsis)

    for span_start, span_end in redacted_spans:
        if span_start < cut < span_end:
            cut = span_start
            break

    return redacted[:cut] + eff_ellipsis


# ---------------------------------------------------------------------------
# 3. Shortcode Input Validators (Hosted Checkout URL, Currency, Amount, XSS)
# ---------------------------------------------------------------------------


def _contains_lone_surrogate(text: str) -> bool:
    for ch in text:
        code = ord(ch)
        if 0xD800 <= code <= 0xDFFF:
            return True
    return False


def _contains_embedded_key_prefix(text: str) -> bool:
    lower = _to_ascii_lower(text)
    return any(prefix in lower for prefix in _EMBEDDED_KEY_PREFIXES)


def validate_invoice_id(invoice_id: str) -> str:
    """Strictly validate a Paymos invoice identifier (1-128 ASCII [A-Za-z0-9_-])."""
    if not isinstance(invoice_id, str) or not _INVOICE_ID_RE.fullmatch(invoice_id):
        raise ValueError(
            "invoice_id must be 1 to 128 ASCII letters, digits, underscores, or hyphens."
        )
    if _contains_embedded_key_prefix(invoice_id) or redact_secrets(invoice_id) != invoice_id:
        raise ValueError("invoice_id must never contain Paymos API or webhook keys.")
    return invoice_id


def build_hosted_checkout_url(invoice_id: str, *, short: bool = False) -> str:
    """Build an allowlisted Paymos Hosted Checkout URL from a validated ``invoice_id``."""
    clean_id = validate_invoice_id(invoice_id)
    prefix = PAY_INVOICE_PREFIX if short else CHECKOUT_INVOICE_PREFIX
    return f"{prefix}{clean_id}"


def validate_hosted_checkout_url(url: str) -> str:
    """Strictly allowlist Paymos Hosted Checkout URLs.

    Permitted canonical forms ONLY:
    - ``https://checkout.paymos.io/invoice/{id}``
    - ``https://pay.paymos.io/i/{id}``

    Rejects non-HTTPS schemes (``http:``, ``javascript:``, ``data:``), query
    strings (``?``), fragments (``#``), percent-encoding (``%``), dot traversal
    (``..``), explicit ports (``:443``), trailing dots, userinfo (``@``),
    whitespace/control characters, embedded Paymos keys, and all other hosts.
    """
    if not isinstance(url, str) or not url or len(url) > _MAX_URL_LENGTH:
        raise ValueError(
            "Checkout url must be a non-empty Paymos Hosted Checkout HTTPS URL "
            "(https://checkout.paymos.io/invoice/{id} or https://pay.paymos.io/i/{id})."
        )
    if not url.isascii() or _CONTROL_OR_LINE_SEP_RE.search(url):
        raise ValueError("Checkout url must be printable ASCII without whitespace or controls.")

    match = _CHECKOUT_URL_RE.fullmatch(url)
    if match is None:
        raise ValueError(
            "Checkout url must strictly match https://checkout.paymos.io/invoice/{id} "
            "or https://pay.paymos.io/i/{id} with no query, fragment, port, userinfo, "
            "percent-encoding, or path traversal."
        )

    invoice_id = match.group(1)
    validate_invoice_id(invoice_id)

    parsed = urlsplit(url)
    if (
        parsed.scheme != "https" or
        parsed.netloc not in CHECKOUT_HOSTS or
        parsed.username is not None or
        parsed.password is not None or
        parsed.port is not None or
        parsed.query != "" or
        parsed.fragment != ""
    ):
        raise ValueError("Checkout url failed structural Hosted Checkout host validation.")

    return url


def validate_currency(currency: str) -> str:
    """Validate currency against Paymos's 45 ISO 4217 fiats, 4 stablecoins, and gold-backed XAUT."""
    if not isinstance(currency, str) or currency not in SUPPORTED_CURRENCY_MINOR_UNITS:
        raise ValueError(
            "currency must be one of Paymos's 45 uppercase ISO 4217 fiat codes, "
            "4 stablecoins (USDT, USDC, USD1, DAI), or gold-backed XAUT."
        )
    return currency


def validate_amount(amount: str, currency: str) -> str:
    """Validate a positive finite decimal amount against the currency's exact minor units."""
    clean_currency = validate_currency(currency)
    minor_units = SUPPORTED_CURRENCY_MINOR_UNITS[clean_currency]

    if not isinstance(amount, str) or not _AMOUNT_RE.fullmatch(amount):
        raise ValueError(
            f"amount must be a positive finite decimal string matching {clean_currency} precision."
        )

    if "." in amount:
        _, frac_part = amount.split(".", 1)
        if minor_units == 0:
            raise ValueError(
                f"{clean_currency} is a zero-decimal currency and does not permit fractional digits."
            )
        if len(frac_part) > minor_units:
            raise ValueError(
                f"{clean_currency} allows at most {minor_units} decimal places."
            )

    try:
        dec = Decimal(amount)
    except InvalidOperation as exc:
        raise ValueError("amount must be a valid decimal number.") from exc

    if not dec.is_finite() or dec <= 0:
        raise ValueError("amount must be strictly greater than zero.")

    return amount


def validate_theme(theme: str) -> str:
    """Validate visual theme against ``('dark', 'light')``."""
    if not isinstance(theme, str) or theme not in ALLOWED_THEMES:
        raise ValueError("theme must be 'dark' or 'light'.")
    return theme


def validate_bool(value: Any, field_name: str) -> bool:
    """Strictly parse a boolean or boolean shortcode string."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.isascii() and not _CONTROL_OR_LINE_SEP_RE.search(value):
        lower = _to_ascii_lower(value)
        if lower in ("true", "1", "yes"):
            return True
        if lower in ("false", "0", "no"):
            return False
    raise ValueError(f"{field_name} must be a boolean ('true' or 'false').")


def validate_text(value: str, field_name: str, *, max_len: int = _MAX_LABEL_LENGTH) -> str:
    """Validate user-visible text (valid UTF-8, no control chars, non-blank, no secrets)."""
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a string.")
    if _contains_lone_surrogate(value):
        raise ValueError(f"{field_name} must be valid UTF-8.")
    if _CONTROL_OR_LINE_SEP_RE.search(value):
        raise ValueError(f"{field_name} must not contain control or line-separator characters.")
    if not value.replace("\u00a0", " ").strip():
        raise ValueError(f"{field_name} must not be blank.")
    if len(value) > max_len:
        raise ValueError(f"{field_name} must be at most {max_len} characters.")
    if _contains_embedded_key_prefix(value) or redact_secrets(value) != value:
        raise ValueError(f"{field_name} must never contain Paymos API or webhook keys.")
    return value


def validate_css_classes(raw: Optional[str]) -> tuple[str, ...]:
    """Validate optional whitespace-separated CSS class tokens against ``^[A-Za-z][A-Za-z0-9_-]{0,63}$``."""
    if raw is None or raw == "":
        return ()
    if not isinstance(raw, str) or not raw.isascii() or _CONTROL_OR_LINE_SEP_RE.search(raw):
        raise ValueError("css_class must be ASCII space-separated CSS class tokens.")
    tokens = [tok for tok in raw.split(" ") if tok]
    if len(tokens) > _MAX_CSS_CLASSES:
        raise ValueError(f"css_class accepts at most {_MAX_CSS_CLASSES} class tokens.")
    for token in tokens:
        if not _CSS_CLASS_TOKEN_RE.fullmatch(token):
            raise ValueError(
                "Each CSS class token must match ^[A-Za-z][A-Za-z0-9_-]{0,63}$."
            )
    return tuple(tokens)


# ---------------------------------------------------------------------------
# 4. XSS-Safe HTML Shortcode Renderers (Zero External Scripts / Zero CDNs)
# ---------------------------------------------------------------------------

_BUTTON_THEME_STYLES: Mapping[str, str] = MappingProxyType(
    {
        "dark": (
            "display:inline-flex;align-items:center;gap:0.5rem;padding:0.65rem 1.2rem;"
            "border-radius:0.5rem;background:#111827;color:#ffffff;font-weight:600;"
            "text-decoration:none;border:1px solid #1f2937;line-height:1.2;"
        ),
        "light": (
            "display:inline-flex;align-items:center;gap:0.5rem;padding:0.65rem 1.2rem;"
            "border-radius:0.5rem;background:#ffffff;color:#111827;font-weight:600;"
            "text-decoration:none;border:1px solid #d1d5db;line-height:1.2;"
        ),
    }
)

_BADGE_CONTAINER_STYLES: Mapping[str, str] = MappingProxyType(
    {
        "dark": (
            "display:inline-flex;flex-wrap:wrap;align-items:center;gap:0.4rem;"
            "padding:0.55rem 0.85rem;border-radius:0.5rem;background:#111827;"
            "color:#f9fafb;border:1px solid #1f2937;font-size:0.875rem;line-height:1.3;"
        ),
        "light": (
            "display:inline-flex;flex-wrap:wrap;align-items:center;gap:0.4rem;"
            "padding:0.55rem 0.85rem;border-radius:0.5rem;background:#f9fafb;"
            "color:#111827;border:1px solid #d1d5db;font-size:0.875rem;line-height:1.3;"
        ),
    }
)

_BADGE_PILL_STYLES: Mapping[str, str] = MappingProxyType(
    {
        "dark": (
            "display:inline-block;padding:0.15rem 0.5rem;border-radius:9999px;"
            "background:#1f2937;color:#f3f4f6;font-size:0.75rem;font-weight:600;"
        ),
        "light": (
            "display:inline-block;padding:0.15rem 0.5rem;border-radius:9999px;"
            "background:#e5e7eb;color:#111827;font-size:0.75rem;font-weight:600;"
        ),
    }
)

# Static hardcoded SVG glyph (zero user-controlled attributes, zero external requests).
_PAYMOS_GLYPH_SVG = (
    '<svg class="paymos-glyph" width="16" height="16" viewBox="0 0 16 16" '
    'fill="none" aria-hidden="true" focusable="false">'
    '<circle cx="8" cy="8" r="7" stroke="currentColor" stroke-width="1.5"/>'
    '<path d="M5.5 11V5h3.2a2.1 2.1 0 0 1 0 4.2H5.5" '
    'stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>'
    "</svg>"
)


def _safe_error_placeholder(code: str) -> str:
    safe_code = html.escape(code, quote=True)
    return (
        f'<span class="paymos-checkout-error" role="alert" '
        f'data-paymos-error="{safe_code}">Paymos checkout unavailable</span>'
    )


def render_paymos_button(
    *,
    url: Optional[str] = None,
    invoice_id: Optional[str] = None,
    label: str = DEFAULT_LABEL,
    amount: Optional[str] = None,
    currency: Optional[str] = None,
    theme: str = DEFAULT_THEME,
    new_tab: Any = DEFAULT_OPEN_IN_NEW_TAB,
    aria_label: Optional[str] = None,
    css_class: Optional[str] = None,
    strict: Any = DEFAULT_STRICT,
) -> str:
    """Render an XSS-safe Paymos Hosted Checkout anchor button with zero external scripts."""
    is_strict = validate_bool(strict, "strict")
    try:
        has_url = url is not None and url != ""
        has_invoice_id = invoice_id is not None and invoice_id != ""
        if has_url and has_invoice_id:
            raise ValueError("Specify either 'url' or 'invoice_id', not both.")
        if has_url:
            clean_url = validate_hosted_checkout_url(url)  # type: ignore[arg-type]
        elif has_invoice_id:
            clean_url = build_hosted_checkout_url(invoice_id)  # type: ignore[arg-type]
        else:
            raise ValueError(
                "Missing required 'url' (https://checkout.paymos.io/invoice/{id} or "
                "https://pay.paymos.io/i/{id}) or 'invoice_id'."
            )

        clean_label = validate_text(label, "label", max_len=_MAX_LABEL_LENGTH)
        clean_theme = validate_theme(theme)
        open_in_new_tab = validate_bool(new_tab, "new_tab")
        extra_classes = validate_css_classes(css_class)

        clean_amount: Optional[str] = None
        clean_currency: Optional[str] = None
        has_amount = amount is not None and amount != ""
        has_currency = currency is not None and currency != ""
        if has_amount and not has_currency:
            raise ValueError("currency is required whenever amount is provided.")
        if has_currency:
            clean_currency = validate_currency(currency)  # type: ignore[arg-type]
        if has_amount and clean_currency is not None:
            clean_amount = validate_amount(amount, clean_currency)  # type: ignore[arg-type]

        if aria_label is not None and aria_label != "":
            clean_aria = validate_text(aria_label, "aria_label", max_len=_MAX_ARIA_LABEL_LENGTH)
        elif clean_amount is not None and clean_currency is not None:
            clean_aria = f"{clean_label} ({clean_amount} {clean_currency})"
        else:
            clean_aria = clean_label
    except ValueError as exc:
        if is_strict:
            raise ValueError(redact_secrets(str(exc))) from None
        return _safe_error_placeholder("invalid-configuration")

    classes = ("paymos-checkout-button", f"paymos-theme-{clean_theme}") + extra_classes
    escaped_url = html.escape(clean_url, quote=True)
    escaped_classes = html.escape(" ".join(classes), quote=True)
    escaped_label = html.escape(clean_label, quote=True)
    escaped_aria = html.escape(clean_aria, quote=True)
    escaped_theme = html.escape(clean_theme, quote=True)
    style = _BUTTON_THEME_STYLES[clean_theme]

    attrs: list[str] = [
        f'href="{escaped_url}"',
        f'class="{escaped_classes}"',
        f'style="{style}"',
        f'aria-label="{escaped_aria}"',
        f'data-paymos-theme="{escaped_theme}"',
    ]
    if open_in_new_tab:
        attrs.append('target="_blank"')
        attrs.append('rel="noopener noreferrer"')
    else:
        attrs.append('rel="noopener"')

    inner_parts: list[str] = [
        _PAYMOS_GLYPH_SVG,
        f'<span class="paymos-checkout-label">{escaped_label}</span>',
    ]
    if clean_amount is not None and clean_currency is not None:
        escaped_amount = html.escape(clean_amount, quote=True)
        escaped_currency = html.escape(clean_currency, quote=True)
        attrs.append(f'data-paymos-amount="{escaped_amount}"')
        attrs.append(f'data-paymos-currency="{escaped_currency}"')
        inner_parts.append(
            f'<span class="paymos-checkout-amount">{escaped_amount} {escaped_currency}</span>'
        )
    elif clean_currency is not None:
        escaped_currency = html.escape(clean_currency, quote=True)
        attrs.append(f'data-paymos-currency="{escaped_currency}"')

    return f"<a {' '.join(attrs)}>{''.join(inner_parts)}</a>"


def render_paymos_badge(
    *,
    variant: str = "assets",
    theme: str = DEFAULT_THEME,
    title: str = "Accepted via Paymos",
    include_xaut: Any = True,
    include_deposit_only: Any = True,
    css_class: Optional[str] = None,
    strict: Any = DEFAULT_STRICT,
) -> str:
    """Render a zero-external-request Paymos accepted-assets / networks semantic HTML badge.

    Keeps the 4 stablecoins (USDT, USDC, USD1, DAI) strictly separate from
    gold-backed XAUT and distinguishes deposit-only networks (NEAR, SUI) from
    the 11 withdrawal / Payment Channel networks.
    """
    is_strict = validate_bool(strict, "strict")
    try:
        if not isinstance(variant, str) or variant not in ALLOWED_BADGE_VARIANTS:
            raise ValueError("variant must be 'assets', 'networks', or 'full'.")
        clean_theme = validate_theme(theme)
        clean_title = validate_text(title, "title", max_len=_MAX_BADGE_TITLE_LENGTH)
        show_xaut = validate_bool(include_xaut, "include_xaut")
        show_deposit_only = validate_bool(include_deposit_only, "include_deposit_only")
        extra_classes = validate_css_classes(css_class)
    except ValueError as exc:
        if is_strict:
            raise ValueError(redact_secrets(str(exc))) from None
        return _safe_error_placeholder("invalid-badge-configuration")

    classes = ("paymos-badge", f"paymos-badge-{variant}", f"paymos-theme-{clean_theme}") + extra_classes
    escaped_classes = html.escape(" ".join(classes), quote=True)
    escaped_title = html.escape(clean_title, quote=True)
    escaped_variant = html.escape(variant, quote=True)
    escaped_theme = html.escape(clean_theme, quote=True)
    container_style = _BADGE_CONTAINER_STYLES[clean_theme]
    pill_style = _BADGE_PILL_STYLES[clean_theme]

    sections: list[str] = [
        _PAYMOS_GLYPH_SVG,
        f'<span class="paymos-badge-title" style="font-weight:600;">{escaped_title}</span>',
    ]

    if variant in ("assets", "full"):
        stablecoin_pills = "".join(
            f'<span class="paymos-badge-item" data-paymos-asset="{html.escape(asset, quote=True)}" '
            f'style="{pill_style}">{html.escape(asset, quote=True)}</span>'
            for asset in STABLECOINS
        )
        sections.append(
            f'<span class="paymos-badge-group" data-paymos-group="stablecoins" '
            f'aria-label="Supported stablecoins">{stablecoin_pills}</span>'
        )
        if show_xaut:
            sections.append(
                f'<span class="paymos-badge-group" data-paymos-group="gold-backed" '
                f'aria-label="Gold-backed asset">'
                f'<span class="paymos-badge-item" data-paymos-asset="XAUT" '
                f'style="{pill_style}">XAUT (Gold-backed)</span></span>'
            )

    if variant in ("networks", "full"):
        networks = DEPOSIT_NETWORKS if show_deposit_only else WITHDRAWAL_NETWORKS
        network_pills = []
        for net in networks:
            safe_net = html.escape(net, quote=True)
            deposit_only_attr = (
                ' data-paymos-deposit-only="true"' if net in DEPOSIT_ONLY_NETWORKS else ""
            )
            label_text = f"{safe_net} (deposit-only)" if net in DEPOSIT_ONLY_NETWORKS else safe_net
            network_pills.append(
                f'<span class="paymos-badge-item" data-paymos-network="{safe_net}"'
                f'{deposit_only_attr} style="{pill_style}">{label_text}</span>'
            )
        sections.append(
            f'<span class="paymos-badge-group" data-paymos-group="networks" '
            f'aria-label="Supported networks">{"".join(network_pills)}</span>'
        )

    return (
        f'<div class="{escaped_classes}" role="region" aria-label="{escaped_title}" '
        f'data-paymos-variant="{escaped_variant}" data-paymos-theme="{escaped_theme}" '
        f'style="{container_style}">{"".join(sections)}</div>'
    )


# ---------------------------------------------------------------------------
# 5. Nikola v8 ShortcodePlugin Implementation
# ---------------------------------------------------------------------------


class PaymosShortcode(_NikolaShortcodePlugin):
    """Nikola v8 ShortcodePlugin registering ``paymos`` and ``paymos_badge``."""

    name = "paymos"

    def set_site(self, site: Any) -> Any:
        """Bind Nikola site and register ``paymos`` and ``paymos_badge`` shortcodes."""
        result = super().set_site(site)
        if site is not None and hasattr(site, "register_shortcode"):
            registry = getattr(site, "shortcode_registry", None)
            if not isinstance(registry, dict) or self.name not in registry:
                site.register_shortcode(self.name, self.handler)
            if not isinstance(registry, dict) or "paymos_badge" not in registry:
                site.register_shortcode("paymos_badge", self.badge_handler)
        return result

    def _site_config(self, site: Any) -> Mapping[str, Any]:
        resolved_site = site if site is not None else getattr(self, "site", None)
        cfg = getattr(resolved_site, "config", None)
        return cfg if isinstance(cfg, Mapping) else {}

    @staticmethod
    def _fail_shortcode(is_strict: bool, message: str, error_code: str) -> tuple[str, list[str]]:
        if is_strict:
            raise ValueError(redact_secrets(message))
        return _safe_error_placeholder(error_code), []

    def handler(
        self,
        *args: Any,
        url: Optional[str] = None,
        invoice_id: Optional[str] = None,
        label: Optional[str] = None,
        amount: Optional[str] = None,
        currency: Optional[str] = None,
        theme: Optional[str] = None,
        new_tab: Optional[Any] = None,
        aria_label: Optional[str] = None,
        css_class: Optional[str] = None,
        class_name: Optional[str] = None,
        strict: Optional[Any] = None,
        site: Any = None,
        data: str = "",
        lang: Optional[str] = None,
        post: Any = None,
        filename: Optional[str] = None,
        dependencies: Any = None,
        global_data: Any = None,
        **kwargs: Any,
    ) -> tuple[str, list[str]]:
        """Render ``paymos`` shortcode and return ``(html, deps)``."""
        del lang, post, filename, dependencies, global_data
        cfg = self._site_config(site)
        resolved_strict = strict if strict is not None else cfg.get("PAYMOS_STRICT", DEFAULT_STRICT)
        is_strict = validate_bool(resolved_strict, "strict")

        if kwargs:
            unexpected = ", ".join(sorted(str(k) for k in kwargs))
            return self._fail_shortcode(
                is_strict,
                f"paymos shortcode received unexpected option(s): {unexpected}.",
                "invalid-configuration",
            )

        if args:
            if url is not None or invoice_id is not None:
                return self._fail_shortcode(
                    is_strict,
                    "paymos shortcode cannot mix a positional URL with 'url' or 'invoice_id'.",
                    "invalid-configuration",
                )
            if len(args) > 1 or not isinstance(args[0], str):
                return self._fail_shortcode(
                    is_strict,
                    "paymos shortcode accepts at most one positional checkout URL string.",
                    "invalid-configuration",
                )
            resolved_url: Optional[str] = args[0]
        else:
            resolved_url = url

        if css_class is not None and class_name is not None and css_class != class_name:
            return self._fail_shortcode(
                is_strict,
                "Specify either 'css_class' or 'class_name', not conflicting values.",
                "invalid-configuration",
            )

        if isinstance(data, str) and data:
            if _contains_embedded_key_prefix(data) or redact_secrets(data) != data:
                return self._fail_shortcode(
                    is_strict,
                    "paymos shortcode body must never contain Paymos API or webhook keys.",
                    "invalid-configuration",
                )

        resolved_label = label
        if resolved_label is None:
            if isinstance(data, str) and data.strip():
                resolved_label = data.strip()
            else:
                resolved_label = cfg.get("PAYMOS_DEFAULT_LABEL", DEFAULT_LABEL)

        resolved_theme = theme if theme is not None else cfg.get("PAYMOS_DEFAULT_THEME", DEFAULT_THEME)
        resolved_new_tab = (
            new_tab if new_tab is not None else cfg.get("PAYMOS_OPEN_IN_NEW_TAB", DEFAULT_OPEN_IN_NEW_TAB)
        )
        resolved_css = css_class if css_class is not None else class_name

        rendered = render_paymos_button(
            url=resolved_url,
            invoice_id=invoice_id,
            label=resolved_label,
            amount=amount,
            currency=currency,
            theme=resolved_theme,
            new_tab=resolved_new_tab,
            aria_label=aria_label,
            css_class=resolved_css,
            strict=is_strict,
        )
        return rendered, []

    def badge_handler(
        self,
        *args: Any,
        variant: Optional[str] = None,
        theme: Optional[str] = None,
        title: Optional[str] = None,
        include_xaut: Any = True,
        include_deposit_only: Any = True,
        css_class: Optional[str] = None,
        class_name: Optional[str] = None,
        strict: Optional[Any] = None,
        site: Any = None,
        data: str = "",
        lang: Optional[str] = None,
        post: Any = None,
        filename: Optional[str] = None,
        dependencies: Any = None,
        global_data: Any = None,
        **kwargs: Any,
    ) -> tuple[str, list[str]]:
        """Render ``paymos_badge`` shortcode and return ``(html, deps)``."""
        del lang, post, filename, dependencies, global_data
        cfg = self._site_config(site)
        resolved_strict = strict if strict is not None else cfg.get("PAYMOS_STRICT", DEFAULT_STRICT)
        is_strict = validate_bool(resolved_strict, "strict")

        if kwargs:
            unexpected = ", ".join(sorted(str(k) for k in kwargs))
            return self._fail_shortcode(
                is_strict,
                f"paymos_badge shortcode received unexpected option(s): {unexpected}.",
                "invalid-badge-configuration",
            )

        if args:
            if variant is not None:
                return self._fail_shortcode(
                    is_strict,
                    "paymos_badge shortcode cannot mix a positional variant with 'variant'.",
                    "invalid-badge-configuration",
                )
            if len(args) > 1 or not isinstance(args[0], str):
                return self._fail_shortcode(
                    is_strict,
                    "paymos_badge shortcode accepts at most one positional variant string.",
                    "invalid-badge-configuration",
                )
            resolved_variant: Optional[str] = args[0]
        else:
            resolved_variant = variant

        if css_class is not None and class_name is not None and css_class != class_name:
            return self._fail_shortcode(
                is_strict,
                "Specify either 'css_class' or 'class_name', not conflicting values.",
                "invalid-badge-configuration",
            )

        if isinstance(data, str) and data:
            if _contains_embedded_key_prefix(data) or redact_secrets(data) != data:
                return self._fail_shortcode(
                    is_strict,
                    "paymos_badge shortcode body must never contain Paymos API or webhook keys.",
                    "invalid-badge-configuration",
                )

        resolved_title = title
        if resolved_title is None:
            resolved_title = data.strip() if isinstance(data, str) and data.strip() else "Accepted via Paymos"

        resolved_theme = theme if theme is not None else cfg.get("PAYMOS_DEFAULT_THEME", DEFAULT_THEME)
        resolved_css = css_class if css_class is not None else class_name

        rendered = render_paymos_badge(
            variant=resolved_variant or "assets",
            theme=resolved_theme,
            title=resolved_title,
            include_xaut=include_xaut,
            include_deposit_only=include_deposit_only,
            css_class=resolved_css,
            strict=is_strict,
        )
        return rendered, []


# ---------------------------------------------------------------------------
# 6. Canonical Paymos HMAC-SHA256 Request Signing (Backend Helper)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SignedRequest:
    """Canonical Paymos HMAC-SHA256 signed request with redacted ``repr``/``str``."""

    timestamp: str
    body_hash: str
    string_to_sign: str
    signature: str
    authorization: str
    headers: Mapping[str, str]

    def __post_init__(self) -> None:
        if not isinstance(self.headers, MappingProxyType):
            object.__setattr__(self, "headers", MappingProxyType(dict(self.headers)))

    def __repr__(self) -> str:
        safe_headers = {
            k: ("HMAC-SHA256 [REDACTED]" if k.lower() == "authorization" else redact_secrets(v))
            for k, v in self.headers.items()
        }
        return (
            f"SignedRequest(timestamp={self.timestamp!r}, body_hash={self.body_hash!r}, "
            f"signature='[REDACTED]', authorization='HMAC-SHA256 [REDACTED]', "
            f"headers={safe_headers!r})"
        )

    def __str__(self) -> str:
        return repr(self)


def _encode_utf8_or_none(value: str) -> Optional[bytes]:
    if _contains_lone_surrogate(value):
        return None
    try:
        return value.encode("utf-8")
    except UnicodeEncodeError:
        return None


def _unquote_strict_or_none(value: str) -> Optional[str]:
    try:
        return unquote(value, errors="strict")
    except UnicodeDecodeError:
        return None


def _to_optional_bytes(body: Optional[RawBodyInput]) -> bytes:
    if body is None:
        return b""
    if isinstance(body, (bytes, bytearray, memoryview)):
        return bytes(body)
    if isinstance(body, str):
        raw = _encode_utf8_or_none(body)
        if raw is None:
            raise ValueError("Request body string must be valid UTF-8.")
        return raw
    raise TypeError("Request body must be bytes, bytearray, memoryview, str, or None.")


def rfc3986_encode(value: str) -> str:
    """RFC 3986 percent-encode a URI component (unreserved ``-._~`` only)."""
    if not isinstance(value, str):
        raise TypeError("URI component must be a string.")
    if _encode_utf8_or_none(value) is None:
        raise ValueError("URI component must be valid UTF-8.")
    return quote(value, safe="-._~")


def sha256_body_hash(body: Optional[RawBodyInput] = None) -> str:
    """Return lowercase hex SHA-256 of exact body bytes, or ``""`` when body is empty."""
    raw = _to_optional_bytes(body)
    if len(raw) == 0:
        return ""
    return hashlib.sha256(raw).hexdigest()


def validate_request_path(path: str) -> str:
    """Validate a Paymos API request path against traversal and delimiter smuggling."""
    if (
        not isinstance(path, str) or
        not _PRINTABLE_ASCII_PATH_RE.fullmatch(path) or
        "//" in path or
        any(ch in path for ch in ("?", "#", "\\")) or
        _BAD_PERCENT_ESCAPE_RE.search(path) or
        _ENCODED_TRAVERSAL_RE.search(path)
    ):
        raise ValueError(
            "Request path must start with '/' and contain only printable ASCII characters "
            "without duplicate slashes, traversal segments, backslashes, '?', '#', or whitespace."
        )
    for segment in path.split("/"):
        if segment in (".", ".."):
            raise ValueError("Request path must not contain dot traversal segments.")
        cur = segment
        for _ in range(_MAX_DECODE_PASSES):
            decoded = _unquote_strict_or_none(cur)
            if decoded is None:
                raise ValueError("Request path contains invalid UTF-8 percent-encoding.")
            if (
                decoded in (".", "..") or
                "/" in decoded or
                "\\" in decoded or
                "\x00" in decoded or
                _CONTROL_OR_LINE_SEP_RE.search(decoded)
            ):
                raise ValueError("Request path contains disallowed percent-encoded characters.")
            if decoded == cur:
                break
            cur = decoded
        if _unquote_strict_or_none(cur) != cur:
            raise ValueError("Request path contains excessive nested percent-encoding.")
    return path


def canonicalize_query(params: Optional[Union[Mapping[str, Any], str]]) -> str:
    """Build a canonical Paymos query string (RFC 3986, sorted keys & repeated values, leading ``?``)."""
    if params is None or params == "" or params == "?":
        return ""

    if isinstance(params, str):
        if not params.isascii() or _INVALID_QUERY_RE.search(params):
            raise ValueError("Query string must be ASCII without '#', whitespace, or controls.")
        raw_query = params[1:] if params.startswith("?") else params
        if not raw_query:
            return ""
        if "?" in raw_query:
            raise ValueError("Query string must not contain multiple '?' characters.")
        encoded_pairs: list[tuple[str, str]] = []
        for pair in raw_query.split("&"):
            if not pair or "=" not in pair:
                raise ValueError("Each query parameter must be formatted as key=value.")
            raw_key, raw_val = pair.split("=", 1)
            if not raw_key or not raw_val:
                raise ValueError("Query parameters must have non-empty keys and values.")
            if _BAD_PERCENT_ESCAPE_RE.search(raw_key) or _BAD_PERCENT_ESCAPE_RE.search(raw_val):
                raise ValueError("Query string contains malformed percent-encoding.")
            dec_key = _unquote_strict_or_none(raw_key)
            dec_val = _unquote_strict_or_none(raw_val)
            if (
                dec_key is None or
                dec_val is None or
                not dec_key or
                not dec_val or
                _CONTROL_OR_C1_RE.search(dec_key) or
                _CONTROL_OR_C1_RE.search(dec_val)
            ):
                raise ValueError("Query parameters contain invalid UTF-8 or control characters.")
            encoded_pairs.append((rfc3986_encode(dec_key), rfc3986_encode(dec_val)))
        encoded_pairs.sort()
        return "?" + "&".join(f"{k}={v}" for k, v in encoded_pairs)

    if not isinstance(params, Mapping):
        raise TypeError("Query parameters must be a mapping, string, or None.")

    encoded_pairs = []
    for key, raw_value in params.items():
        if not isinstance(key, str) or not key or _CONTROL_OR_C1_RE.search(key):
            raise ValueError("Query parameter keys must be non-empty strings without controls.")
        if raw_value is None:
            continue
        enc_key = rfc3986_encode(key)
        if isinstance(raw_value, Sequence) and not isinstance(raw_value, (str, bytes, bytearray)):
            if len(raw_value) == 0:
                raise ValueError(f"Query filter '{key}' cannot be empty.")
            for item in raw_value:
                if isinstance(item, bool) or not isinstance(item, (str, int)):
                    raise ValueError(f"Invalid query filter value for '{key}'.")
                item_str = str(item)
                if not item_str or _CONTROL_OR_C1_RE.search(item_str):
                    raise ValueError(f"Invalid query filter value for '{key}'.")
                encoded_pairs.append((enc_key, rfc3986_encode(item_str)))
        else:
            if isinstance(raw_value, bool) or not isinstance(raw_value, (str, int)):
                raise ValueError(f"Invalid query filter value for '{key}'.")
            val_str = str(raw_value)
            if not val_str or _CONTROL_OR_C1_RE.search(val_str):
                raise ValueError(f"Invalid query filter value for '{key}'.")
            encoded_pairs.append((enc_key, rfc3986_encode(val_str)))

    if not encoded_pairs:
        return ""
    encoded_pairs.sort()
    return "?" + "&".join(f"{k}={v}" for k, v in encoded_pairs)


def _normalize_signing_query(query: Optional[Union[Mapping[str, Any], str]]) -> str:
    if query is None or query == "" or query == "?":
        return ""
    if isinstance(query, Mapping):
        return canonicalize_query(query)
    if isinstance(query, str):
        if not query.isascii() or _INVALID_QUERY_RE.search(query):
            raise ValueError("Request query must be ASCII without '#', whitespace, or controls.")
        raw_q = query[1:] if query.startswith("?") else query
        if "?" in raw_q:
            raise ValueError("Request query must not contain multiple '?' characters.")
        if _BAD_PERCENT_ESCAPE_RE.search(raw_q):
            raise ValueError("Request query contains malformed percent-encoding.")
        if _ENCODED_CONTROL_RE.search(raw_q):
            raise ValueError("Request query must not contain percent-encoded controls.")
        decoded_q = _unquote_strict_or_none(raw_q)
        if decoded_q is None or _CONTROL_OR_C1_RE.search(decoded_q):
            raise ValueError("Request query contains invalid UTF-8 or control characters.")
        return f"?{raw_q}" if raw_q else ""
    raise TypeError("Request query must be a string, mapping, or None.")


def _normalize_signing_timestamp(timestamp: Union[int, str]) -> str:
    if isinstance(timestamp, bool):
        raise ValueError("Request timestamp must be a positive integer Unix timestamp.")
    if isinstance(timestamp, int):
        if timestamp <= 0 or timestamp > MAX_UNIX_TIMESTAMP:
            raise ValueError(
                f"Request timestamp must be between 1 and {MAX_UNIX_TIMESTAMP}."
            )
        return str(timestamp)
    if isinstance(timestamp, str):
        if not _CANONICAL_POSITIVE_INT_RE.fullmatch(timestamp) or len(timestamp) > 12:
            raise ValueError("Request timestamp must be a canonical positive Unix integer string.")
        parsed = int(timestamp)
        if parsed <= 0 or parsed > MAX_UNIX_TIMESTAMP:
            raise ValueError(
                f"Request timestamp must be between 1 and {MAX_UNIX_TIMESTAMP}."
            )
        return timestamp
    raise TypeError("Request timestamp must be an int or str.")


def validate_api_key_secret_pair(api_key: str, api_secret: str) -> tuple[str, str]:
    """Validate that ``api_key`` (``pk_*`` or ``rk_*``) pairs with ``sk_*`` in the same environment."""
    if not isinstance(api_key, str):
        raise ValueError("api_key must be a string.")
    key_match = _API_KEY_PAIR_RE.fullmatch(api_key)
    if key_match is None:
        raise ValueError(
            "api_key must match pk_live_*, pk_test_*, rk_live_*, or rk_test_* "
            "(printable ASCII without whitespace or colons)."
        )

    if not isinstance(api_secret, str):
        raise ValueError("api_secret must be a string.")
    secret_match = _API_SECRET_PAIR_RE.fullmatch(api_secret)
    if secret_match is None:
        raise ValueError(
            "api_secret must match sk_live_* or sk_test_* "
            "(printable ASCII without whitespace or controls)."
        )

    key_env = key_match.group(2)
    secret_env = secret_match.group(1)
    if key_env != secret_env:
        raise ValueError(
            f"Environment mismatch: api_key is '{key_env}' but api_secret is '{secret_env}'."
        )
    return api_key, api_secret


def build_string_to_sign(
    timestamp: Union[int, str],
    method: str,
    path: str,
    query: Optional[Union[Mapping[str, Any], str]] = "",
    body: Optional[RawBodyInput] = None,
) -> str:
    """Build canonical Paymos string-to-sign: ``'{ts}\\n{METHOD}\\n{path}\\n{query}\\n{body_hash}'``."""
    ts_str = _normalize_signing_timestamp(timestamp)
    if not isinstance(method, str) or not _ASCII_METHOD_RE.fullmatch(method):
        raise ValueError("HTTP method must be a non-empty ASCII alphabetic token.")
    upper_method = method.upper()
    clean_path = validate_request_path(path)
    query_str = _normalize_signing_query(query)
    body_hash = sha256_body_hash(body)
    return f"{ts_str}\n{upper_method}\n{clean_path}\n{query_str}\n{body_hash}"


def sign_request(
    api_key: str,
    api_secret: str,
    timestamp: Union[int, str],
    method: str,
    path: str,
    query: Optional[Union[Mapping[str, Any], str]] = "",
    body: Optional[RawBodyInput] = None,
) -> SignedRequest:
    """Compute canonical Paymos HMAC-SHA256 request signing headers for ``https://api.paymos.io``."""
    clean_key, clean_secret = validate_api_key_secret_pair(api_key, api_secret)
    ts_str = _normalize_signing_timestamp(timestamp)
    if not isinstance(method, str) or not _ASCII_METHOD_RE.fullmatch(method):
        raise ValueError("HTTP method must be a non-empty ASCII alphabetic token.")
    upper_method = method.upper()
    clean_path = validate_request_path(path)
    query_str = _normalize_signing_query(query)
    body_hash = sha256_body_hash(body)

    canonical = f"{ts_str}\n{upper_method}\n{clean_path}\n{query_str}\n{body_hash}"
    digest = hmac.new(
        clean_secret.encode("utf-8"),
        canonical.encode("utf-8"),
        hashlib.sha256,
    ).digest()
    signature = base64.b64encode(digest).decode("ascii")
    authorization = f"{AUTHORIZATION_SCHEME} {clean_key}:{signature}"
    headers = MappingProxyType(
        {
            "Authorization": authorization,
            REQUEST_TIMESTAMP_HEADER: ts_str,
        }
    )
    return SignedRequest(
        timestamp=ts_str,
        body_hash=body_hash,
        string_to_sign=canonical,
        signature=signature,
        authorization=authorization,
        headers=headers,
    )


# ---------------------------------------------------------------------------
# 7. Constant-Time X-Webhook-Signature Verifier (Primary + Previous whsec_*)
# ---------------------------------------------------------------------------


class WebhookVerificationError(ValueError):
    """Raised when ``X-Webhook-Signature`` verification fails."""

    def __init__(self, message: str, *, reason: str = "invalid_signature") -> None:
        super().__init__(redact_secrets(message))
        self.reason = reason


class WebhookPayloadError(ValueError):
    """Raised when a cryptographically verified webhook body is invalid UTF-8/JSON/envelope."""

    def __init__(self, message: str, *, reason: str = "invalid_payload") -> None:
        super().__init__(redact_secrets(message))
        self.reason = reason


@dataclass(frozen=True)
class ParsedWebhookHeader:
    """Parsed Paymos ``X-Webhook-Signature`` header."""

    timestamp: int
    timestamp_str: str
    signatures: tuple[str, ...]


@dataclass(frozen=True)
class WebhookVerificationResult:
    """Structured fail-closed webhook signature verification result."""

    valid: bool
    reason: Optional[str] = None
    message: str = ""
    timestamp: Optional[int] = None
    matched_index: Optional[int] = None
    matched_secret_index: Optional[int] = None
    signature_count: int = 0
    skew_seconds: Optional[int] = None


def _to_required_webhook_bytes(body: Any) -> Optional[bytes]:
    if isinstance(body, (bytes, bytearray, memoryview)):
        return bytes(body)
    if isinstance(body, str):
        return _encode_utf8_or_none(body)
    return None


def _validate_single_webhook_secret(secret: object) -> Optional[bytes]:
    if not isinstance(secret, str) or not _WEBHOOK_SECRET_RE.fullmatch(secret):
        return None
    return _encode_utf8_or_none(secret)


def _normalize_webhook_secrets(
    secret: Optional[SecretInput],
    previous_secret: Optional[str] = None,
) -> Optional[list[bytes]]:
    candidates: list[Any] = []
    if secret is None:
        return None
    if isinstance(secret, str):
        candidates.append(secret)
    elif isinstance(secret, Sequence) and not isinstance(secret, (bytes, bytearray, memoryview)):
        candidates.extend(secret)
    else:
        return None

    if previous_secret is not None:
        if not isinstance(previous_secret, str):
            return None
        if previous_secret != "":
            candidates.append(previous_secret)

    if not candidates or len(candidates) > _MAX_WEBHOOK_SECRETS:
        return None

    encoded: list[bytes] = []
    seen: set[bytes] = set()
    for item in candidates:
        key_bytes = _validate_single_webhook_secret(item)
        if key_bytes is None:
            return None
        if key_bytes not in seen:
            seen.add(key_bytes)
            encoded.append(key_bytes)
    return encoded if encoded else None


def parse_webhook_signature_header(header: Optional[str]) -> Optional[ParsedWebhookHeader]:
    """Strictly parse ``X-Webhook-Signature: t={unix},v1={64-lower-hex}[,v1=...]``."""
    if (
        not isinstance(header, str) or
        not header or
        len(header) > _MAX_WEBHOOK_HEADER_LENGTH or
        _NON_VISIBLE_ASCII_RE.search(header)
    ):
        return None

    timestamp: Optional[int] = None
    timestamp_str = ""
    timestamp_count = 0
    signatures: list[str] = []

    for part in header.split(","):
        if not part:
            return None
        key, sep, value = part.partition("=")
        if not sep or not key or not value or "=" in value:
            return None

        if key == "t":
            timestamp_count += 1
            if timestamp_count > 1 or not _CANONICAL_POSITIVE_INT_RE.fullmatch(value):
                return None
            if len(value) > 12:
                return None
            parsed_ts = int(value)
            if parsed_ts <= 0 or parsed_ts > MAX_UNIX_TIMESTAMP:
                return None
            timestamp = parsed_ts
            timestamp_str = value
        elif key == "v1":
            if not _LOWER_HEX_64_RE.fullmatch(value) or len(signatures) >= _MAX_WEBHOOK_SIGNATURES:
                return None
            signatures.append(value)
        else:
            return None

    if timestamp is None or timestamp_count != 1 or not signatures:
        return None

    return ParsedWebhookHeader(
        timestamp=timestamp,
        timestamp_str=timestamp_str,
        signatures=tuple(signatures),
    )


def sign_webhook_payload(secret: str, timestamp: int, raw_body: RawBodyInput) -> str:
    """Compute lowercase hex HMAC-SHA256 webhook signature over ``{timestamp}.{raw_body}``."""
    secret_bytes = _validate_single_webhook_secret(secret)
    if secret_bytes is None:
        raise ValueError("Webhook secret must match whsec_<printable-ascii>.")
    if (
        isinstance(timestamp, bool) or
        not isinstance(timestamp, int) or
        timestamp <= 0 or
        timestamp > MAX_UNIX_TIMESTAMP
    ):
        raise ValueError(f"Webhook timestamp must be an integer between 1 and {MAX_UNIX_TIMESTAMP}.")
    raw_bytes = _to_required_webhook_bytes(raw_body)
    if raw_bytes is None:
        raise ValueError("Webhook raw_body must be bytes or valid UTF-8 string.")
    payload = f"{timestamp}.".encode("ascii") + raw_bytes
    return hmac.new(secret_bytes, payload, hashlib.sha256).hexdigest()


def build_webhook_signature_header(
    secret: str,
    timestamp: int,
    raw_body: RawBodyInput,
    *,
    secondary_secret: Optional[str] = None,
) -> str:
    """Build a canonical ``X-Webhook-Signature`` header with optional dual-``v1`` rotation."""
    primary = sign_webhook_payload(secret, timestamp, raw_body)
    parts = [f"t={timestamp}", f"v1={primary}"]
    if secondary_secret is not None and secondary_secret != "":
        secondary = sign_webhook_payload(secondary_secret, timestamp, raw_body)
        parts.append(f"v1={secondary}")
    return ",".join(parts)


def verify_webhook_signature_detailed(
    raw_body: RawBodyInput,
    signature_header: Optional[str],
    secret: Optional[SecretInput],
    *,
    previous_secret: Optional[str] = None,
    tolerance_seconds: int = DEFAULT_WEBHOOK_TOLERANCE_SECONDS,
    now_seconds: Optional[int] = None,
) -> WebhookVerificationResult:
    """Verify ``X-Webhook-Signature`` in constant time across primary + optional previous ``whsec_*``."""
    secret_bytes_list = _normalize_webhook_secrets(secret, previous_secret=previous_secret)
    if secret_bytes_list is None:
        return WebhookVerificationResult(
            valid=False,
            reason="invalid_secret",
            message="At least one valid whsec_* webhook signing secret is required.",
        )

    raw_bytes = _to_required_webhook_bytes(raw_body)
    if raw_bytes is None:
        return WebhookVerificationResult(
            valid=False,
            reason="invalid_body",
            message="Webhook body must be bytes or valid UTF-8 string.",
        )

    if (
        isinstance(tolerance_seconds, bool) or
        not isinstance(tolerance_seconds, int) or
        tolerance_seconds < MIN_WEBHOOK_TOLERANCE_SECONDS or
        tolerance_seconds > MAX_WEBHOOK_TOLERANCE_SECONDS
    ):
        return WebhookVerificationResult(
            valid=False,
            reason="invalid_tolerance",
            message=(
                f"Webhook tolerance must be an integer between "
                f"{MIN_WEBHOOK_TOLERANCE_SECONDS} and {MAX_WEBHOOK_TOLERANCE_SECONDS} seconds."
            ),
        )

    if now_seconds is None:
        current = int(time.time())
    else:
        if (
            isinstance(now_seconds, bool) or
            not isinstance(now_seconds, int) or
            now_seconds <= 0 or
            now_seconds > MAX_UNIX_TIMESTAMP
        ):
            return WebhookVerificationResult(
                valid=False,
                reason="invalid_timestamp",
                message="Reference Unix timestamp must be a positive integer.",
            )
        current = now_seconds

    if not isinstance(signature_header, str) or not signature_header:
        return WebhookVerificationResult(
            valid=False,
            reason="missing_signature",
            message=f"Missing {WEBHOOK_SIGNATURE_HEADER} header.",
        )

    parsed = parse_webhook_signature_header(signature_header)
    if parsed is None:
        return WebhookVerificationResult(
            valid=False,
            reason="malformed_header",
            message=f"Malformed {WEBHOOK_SIGNATURE_HEADER} header.",
        )

    skew = abs(current - parsed.timestamp)
    if skew > tolerance_seconds:
        return WebhookVerificationResult(
            valid=False,
            reason="timestamp_skew",
            message="Webhook timestamp is outside the allowed replay tolerance window.",
            timestamp=parsed.timestamp,
            signature_count=len(parsed.signatures),
            skew_seconds=skew,
        )

    signed_payload = parsed.timestamp_str.encode("ascii") + b"." + raw_bytes
    expected_digests = [
        hmac.new(key_bytes, signed_payload, hashlib.sha256).digest()
        for key_bytes in secret_bytes_list
    ]
    candidate_digests = [bytes.fromhex(sig_hex) for sig_hex in parsed.signatures]

    # Constant-time comparison across ALL (secret, v1) pairs with zero early exit.
    matched = 0
    matched_index: Optional[int] = None
    matched_secret_index: Optional[int] = None
    for secret_idx, expected_digest in enumerate(expected_digests):
        for sig_idx, candidate_digest in enumerate(candidate_digests):
            if hmac.compare_digest(candidate_digest, expected_digest):
                matched |= 1
                if matched_index is None:
                    matched_index = sig_idx
                    matched_secret_index = secret_idx

    if matched == 1 and matched_index is not None:
        return WebhookVerificationResult(
            valid=True,
            timestamp=parsed.timestamp,
            matched_index=matched_index,
            matched_secret_index=matched_secret_index,
            signature_count=len(parsed.signatures),
            skew_seconds=skew,
        )

    return WebhookVerificationResult(
        valid=False,
        reason="signature_mismatch",
        message="Webhook signature did not match payload.",
        timestamp=parsed.timestamp,
        signature_count=len(parsed.signatures),
        skew_seconds=skew,
    )


def verify_webhook_signature(
    raw_body: RawBodyInput,
    signature_header: Optional[str],
    secret: Optional[SecretInput],
    *,
    previous_secret: Optional[str] = None,
    tolerance_seconds: int = DEFAULT_WEBHOOK_TOLERANCE_SECONDS,
    now_seconds: Optional[int] = None,
) -> bool:
    """Return ``True`` iff ``X-Webhook-Signature`` verifies in constant time."""
    return verify_webhook_signature_detailed(
        raw_body,
        signature_header,
        secret,
        previous_secret=previous_secret,
        tolerance_seconds=tolerance_seconds,
        now_seconds=now_seconds,
    ).valid


def _reject_json_constant(token: str) -> NoReturn:
    raise ValueError(f"Non-standard JSON constant not allowed: {token}")


def _check_json_depth(text: str, max_depth: int) -> None:
    depth = 0
    in_string = False
    escaped = False
    for ch in text:
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
        else:
            if ch == '"':
                in_string = True
            elif ch in ("{", "["):
                depth += 1
                if depth > max_depth:
                    raise ValueError("JSON nesting depth exceeded.")
            elif ch in ("}", "]"):
                if depth > 0:
                    depth -= 1


def _reject_duplicate_json_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, val in pairs:
        if key in obj:
            raise ValueError("Duplicate JSON object key.")
        obj[key] = val
    return obj


def _strict_json_loads(text: str, *, max_depth: int = _MAX_WEBHOOK_JSON_DEPTH) -> Any:
    if not isinstance(text, str) or _contains_lone_surrogate(text):
        raise ValueError("Invalid JSON text.")
    _check_json_depth(text, max_depth)
    parsed = json.loads(
        text,
        object_pairs_hook=_reject_duplicate_json_keys,
        parse_constant=_reject_json_constant,
    )
    stack: list[tuple[Any, int]] = [(parsed, 0)]
    while stack:
        node, depth = stack.pop()
        if isinstance(node, str):
            if _contains_lone_surrogate(node):
                raise ValueError("Lone UTF-16 surrogate in JSON string.")
        elif isinstance(node, dict):
            next_depth = depth + 1
            if next_depth > max_depth:
                raise ValueError("JSON nesting depth exceeded.")
            for k, v in node.items():
                if isinstance(k, str) and _contains_lone_surrogate(k):
                    raise ValueError("Lone UTF-16 surrogate in JSON key.")
                stack.append((v, next_depth))
        elif isinstance(node, list):
            next_depth = depth + 1
            if next_depth > max_depth:
                raise ValueError("JSON nesting depth exceeded.")
            for item in node:
                stack.append((item, next_depth))
    return parsed


def parse_webhook_event(
    raw_body: RawBodyInput,
    signature_header: Optional[str],
    secret: Optional[SecretInput],
    *,
    previous_secret: Optional[str] = None,
    tolerance_seconds: int = DEFAULT_WEBHOOK_TOLERANCE_SECONDS,
    now_seconds: Optional[int] = None,
    require_known_event_type: bool = False,
) -> dict[str, Any]:
    """Verify ``X-Webhook-Signature`` over exact raw bytes, then parse & validate event JSON."""
    result = verify_webhook_signature_detailed(
        raw_body,
        signature_header,
        secret,
        previous_secret=previous_secret,
        tolerance_seconds=tolerance_seconds,
        now_seconds=now_seconds,
    )
    if not result.valid:
        raise WebhookVerificationError(
            result.message or "Webhook signature verification failed.",
            reason=result.reason or "invalid_signature",
        )

    raw_bytes = _to_required_webhook_bytes(raw_body)
    if raw_bytes is None:
        raise WebhookPayloadError("Webhook body must be valid UTF-8.", reason="invalid_utf8")

    try:
        body_text = raw_bytes.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise WebhookPayloadError("Webhook body is not valid UTF-8.", reason="invalid_utf8") from exc

    json_text = body_text[1:] if body_text.startswith("\ufeff") else body_text
    try:
        parsed = _strict_json_loads(json_text, max_depth=_MAX_WEBHOOK_JSON_DEPTH)
    except (json.JSONDecodeError, ValueError, RecursionError) as exc:
        raise WebhookPayloadError("Webhook body is not valid JSON.", reason="invalid_json") from exc

    if not isinstance(parsed, dict):
        raise WebhookPayloadError("Webhook payload must be a JSON object.", reason="invalid_payload")

    event_id = parsed.get("event_id")
    event_type = parsed.get("event_type")
    version = parsed.get("version")
    occurred_at = parsed.get("occurred_at")
    data = parsed.get("data")

    if (
        not isinstance(event_id, str) or
        not event_id.strip() or
        len(event_id) > 256 or
        _CONTROL_OR_LINE_SEP_RE.search(event_id)
    ):
        raise WebhookPayloadError("Webhook event_id must be a non-empty string without controls.")
    if (
        not isinstance(event_type, str) or
        not event_type.strip() or
        len(event_type) > 128 or
        _CONTROL_OR_LINE_SEP_RE.search(event_type)
    ):
        raise WebhookPayloadError("Webhook event_type must be a non-empty string without controls.")
    if require_known_event_type and not is_webhook_event(event_type):
        raise WebhookPayloadError("Unsupported Paymos webhook event_type.")
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise WebhookPayloadError("Webhook version must be a positive integer.")
    if (
        isinstance(occurred_at, bool) or
        not isinstance(occurred_at, int) or
        occurred_at <= 0 or
        occurred_at > MAX_UNIX_TIMESTAMP
    ):
        raise WebhookPayloadError("Webhook occurred_at must be a positive Unix timestamp.")
    if not isinstance(data, dict):
        raise WebhookPayloadError("Webhook data must be a JSON object.")

    return parsed


# ---------------------------------------------------------------------------
# 8. RFC 9457 ProblemDetails (Fail-Closed Redaction & Security Headers)
# ---------------------------------------------------------------------------


def problem_response_headers(
    extra_headers: Optional[Mapping[str, str]] = None,
) -> dict[str, str]:
    """Return mandatory RFC 9457 ProblemDetails HTTP response headers."""
    headers: dict[str, str] = {
        "Content-Type": PROBLEM_CONTENT_TYPE,
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "no-store",
    }
    if extra_headers:
        for key, value in extra_headers.items():
            if not isinstance(key, str) or not isinstance(value, str):
                continue
            if not _RFC9110_HEADER_NAME_RE.fullmatch(key):
                continue
            if _HEADER_VALUE_FORBIDDEN_RE.search(value):
                continue
            lower_key = _to_ascii_lower(key)
            if lower_key in ("content-type", "x-content-type-options", "cache-control"):
                continue
            if _SENSITIVE_HEADER_RE.match(lower_key):
                continue
            headers[key] = redact_secrets(value)
    return headers


@dataclass(frozen=True)
class ProblemDetails:
    """RFC 9457 Paymos Problem Details payload with automatic secret redaction."""

    type: Optional[str] = None
    title: Optional[str] = None
    status: Optional[int] = None
    detail: Optional[str] = None
    code: Optional[str] = None
    field: Optional[str] = None
    instance: Optional[str] = None
    trace_id: Optional[str] = None
    errors: tuple[dict[str, Any], ...] = ()

    def to_dict(self, *, omit_none: bool = True) -> dict[str, Any]:
        result: dict[str, Any] = {}
        fields = (
            ("type", self.type),
            ("title", self.title),
            ("status", self.status),
            ("detail", self.detail),
            ("code", self.code),
            ("field", self.field),
            ("instance", self.instance),
            ("trace_id", self.trace_id),
        )
        for key, value in fields:
            if value is not None or not omit_none:
                result[key] = value
        if self.errors or not omit_none:
            result["errors"] = [dict(item) for item in self.errors]
        return result

    def to_json(self) -> str:
        return json.dumps(self.to_dict(omit_none=True), separators=(",", ":"), ensure_ascii=False)

    def to_http_response(
        self,
        *,
        extra_headers: Optional[Mapping[str, str]] = None,
    ) -> tuple[str, int, dict[str, str]]:
        """Serialize to ``(body_json, status_code, headers)`` with RFC 9457 security headers."""
        status_code = self.status if isinstance(self.status, int) else 500
        return (self.to_json(), status_code, problem_response_headers(extra_headers))


def build_problem_details(
    status: int,
    code: str,
    detail: str,
    *,
    title: Optional[str] = None,
    field: Optional[str] = None,
    instance: Optional[str] = None,
    errors: Sequence[Mapping[str, Any]] = (),
    secrets: Sequence[str] = (),
    max_detail_len: int = 512,
) -> ProblemDetails:
    """Build a fail-closed RFC 9457 ``ProblemDetails`` with canonical Paymos error type URI."""
    if isinstance(status, bool) or not isinstance(status, int) or status < 400 or status > 599:
        raise ValueError("ProblemDetails status must be an integer between 400 and 599.")
    if not isinstance(code, str) or not _PROBLEM_CODE_RE.fullmatch(code):
        raise ValueError("ProblemDetails code must match ^[a-z0-9][a-z0-9_]{0,63}$.")
    resolved_title = title if isinstance(title, str) and title else HTTP_STATUS_TITLES.get(status, "Error")

    safe_errors: list[dict[str, Any]] = []
    for item in errors:
        if not isinstance(item, Mapping):
            continue
        entry: dict[str, Any] = {}
        if isinstance(item.get("code"), str):
            entry["code"] = redact_secrets(item["code"], secrets)
        if isinstance(item.get("field"), str):
            entry["field"] = redact_secrets(item["field"], secrets)
        if isinstance(item.get("message"), str):
            entry["message"] = redact_and_truncate(item["message"], max_detail_len, secrets)
        if entry:
            safe_errors.append(entry)

    return ProblemDetails(
        type=f"{PROBLEM_TYPE_PREFIX}{code}",
        title=redact_secrets(resolved_title, secrets),
        status=status,
        detail=redact_and_truncate(str(detail), max_detail_len, secrets),
        code=code,
        field=redact_secrets(field, secrets) if isinstance(field, str) and field else None,
        instance=redact_secrets(instance, secrets) if isinstance(instance, str) and instance else None,
        errors=tuple(safe_errors),
    )


def parse_problem_details(
    raw_body: str,
    status: Optional[int] = None,
    *,
    secrets: Sequence[str] = (),
    max_detail_len: int = 512,
) -> Optional[ProblemDetails]:
    """Parse RFC 9457 ``ProblemDetails`` from an API response body with fail-closed redaction."""
    if not isinstance(raw_body, str) or not raw_body.strip():
        return None
    try:
        parsed = _strict_json_loads(raw_body, max_depth=_MAX_WEBHOOK_JSON_DEPTH)
    except (json.JSONDecodeError, ValueError, RecursionError):
        return None
    if not isinstance(parsed, dict):
        return None

    parsed_status = parsed.get("status")
    if parsed_status is not None:
        if (
            isinstance(parsed_status, bool) or
            not isinstance(parsed_status, int) or
            parsed_status < 400 or
            parsed_status > 599
        ):
            return None
        if status is not None and parsed_status != status:
            return None

    has_marker = any(
        isinstance(parsed.get(k), str) for k in ("type", "title", "detail", "code")
    ) or isinstance(parsed.get("errors"), list)
    if not has_marker:
        return None

    safe_errors: list[dict[str, Any]] = []
    raw_errors = parsed.get("errors")
    if isinstance(raw_errors, list):
        for item in raw_errors:
            if not isinstance(item, dict):
                continue
            code = (
                redact_secrets(item["code"], secrets)
                if isinstance(item.get("code"), str)
                else ""
            )
            message = (
                redact_and_truncate(item["message"], max_detail_len, secrets)
                if isinstance(item.get("message"), str)
                else ""
            )
            entry: dict[str, Any] = {"code": code, "message": message}
            if isinstance(item.get("field"), str):
                entry["field"] = redact_secrets(item["field"], secrets)
            elif item.get("field") is None and "field" in item:
                entry["field"] = None
            if code or message:
                safe_errors.append(entry)

    resolved_status = (
        parsed_status
        if isinstance(parsed_status, int) and not isinstance(parsed_status, bool)
        else status
    )

    return ProblemDetails(
        type=(
            redact_secrets(parsed["type"], secrets)
            if isinstance(parsed.get("type"), str)
            else None
        ),
        title=(
            redact_secrets(parsed["title"], secrets)
            if isinstance(parsed.get("title"), str)
            else None
        ),
        status=resolved_status,
        detail=(
            redact_and_truncate(parsed["detail"], max_detail_len, secrets)
            if isinstance(parsed.get("detail"), str)
            else None
        ),
        code=(
            redact_secrets(parsed["code"], secrets)
            if isinstance(parsed.get("code"), str)
            else None
        ),
        field=(
            redact_secrets(parsed["field"], secrets)
            if isinstance(parsed.get("field"), str)
            else None
        ),
        instance=(
            redact_secrets(parsed["instance"], secrets)
            if isinstance(parsed.get("instance"), str)
            else None
        ),
        trace_id=(
            redact_secrets(parsed["trace_id"], secrets)
            if isinstance(parsed.get("trace_id"), str)
            else None
        ),
        errors=tuple(safe_errors),
    )
