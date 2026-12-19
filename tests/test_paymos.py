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

"""Hostile-audit-grade unittest suite for the Nikola v8 Paymos plugin.

Self-contained (zero external dependencies, zero parent-directory lookups):
- Shortcode rendering & Nikola v8 ShortcodePlugin registration
- Strict Hosted Checkout URL allowlist & bypass resistance
- XSS, HTML attribute, CSS class, unexpected kwarg, and unused-body secret defenses
- All 45 ISO 4217 fiats, 4 stablecoins, gold-backed XAUT, 13/11 networks,
  9 invoice statuses, and 18 canonical webhook events
- All 20/20 canonical Paymos SDK conformance vectors (3 signing + 17 webhooks)
- Primary + previous whsec_* webhook rotation & replay tolerance
- RFC 9457 ProblemDetails & fail-closed redaction (raw, %XX, %25XX, JSON \\u00XX,
  webhook signatures, control-byte prefixes, and non-splitting redact_and_truncate)
"""

from __future__ import annotations

import json
import os
import sys
import unittest
from typing import Any

# Ensure v8/paymos/paymos.py is importable regardless of working directory or test runner.
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_PLUGIN_DIR = os.path.join(_REPO_ROOT, "v8", "paymos")
if _PLUGIN_DIR not in sys.path:
    sys.path.insert(0, _PLUGIN_DIR)

import paymos  # noqa: E402


class _FakeNikolaSite:
    """Minimal Nikola Site test double for ShortcodePlugin registration tests."""

    def __init__(self, config: dict[str, Any] | None = None) -> None:
        self.config: dict[str, Any] = config or {}
        self.shortcode_registry: dict[str, Any] = {}
        self.debug: bool = False

    def register_shortcode(self, name: str, func: Any) -> None:
        if name in self.shortcode_registry:
            raise AssertionError(f"Duplicate shortcode registration: {name}")
        self.shortcode_registry[name] = func


def _make_synthetic_secret(prefix: str, suffix_len: int = 12) -> str:
    """Assemble synthetic test-only credential strings dynamically."""
    return f"{prefix}_{'x' * suffix_len}"


# All 16 canonical TON Schema 1/2 webhook conformance vectors (vectors #5..#20).
TON_WEBHOOK_VECTORS: list[tuple[str, str, str, str, int, str, list[tuple[tuple[str, ...], Any]]]] = [
    (
        "invoice_raw",
        "evt_invoice_raw",
        "invoice.paid",
        "t=1700000000,v1=a4fa25190387f446a419bb30ab7e77845a420ca711044b55c4e2cc9cb0face4c",
        1,
        '{"event_id":"evt_invoice_raw","event_type":"invoice.paid","version":1,"occurred_at":1700000000,"data":{"invoice_id":"inv_1","status":"paid","is_test":false,"payment":{"network":"TON","currency":"USDT","address":"0:ca6e321c7cce9ecedf0a8ca2492ec8592494aa5fb5ce0387dff96ef6af982a3e","contract_address":"0:b113a994b5024a16719f69139328eb759596c38a25f59028b146fecdc3621dfe","expected":"10.50"}}}',
        [
            (("payment", "address"), "0:ca6e321c7cce9ecedf0a8ca2492ec8592494aa5fb5ce0387dff96ef6af982a3e"),
            (("payment", "contract_address"), "0:b113a994b5024a16719f69139328eb759596c38a25f59028b146fecdc3621dfe"),
            (("payment", "expected"), "10.50"),
            (("payment", "network"), "TON"),
            (("is_test",), False),
        ],
    ),
    (
        "withdrawal_raw",
        "evt_withdrawal_raw",
        "withdrawal.completed",
        "t=1700000000,v1=d2ddcc287aa77e0270f4a75af04e9f4008306ad8bb6f57803e6dc706875eac26",
        1,
        '{"event_id":"evt_withdrawal_raw","event_type":"withdrawal.completed","version":1,"occurred_at":1700000000,"data":{"withdrawal_id":"wdr_1","status":"completed","is_test":false,"network":"TON","currency":"USDT","amount":"10.50","destination_address":"0:ca6e321c7cce9ecedf0a8ca2492ec8592494aa5fb5ce0387dff96ef6af982a3e"}}',
        [
            (("destination_address",), "0:ca6e321c7cce9ecedf0a8ca2492ec8592494aa5fb5ce0387dff96ef6af982a3e"),
            (("amount",), "10.50"),
            (("network",), "TON"),
            (("is_test",), False),
        ],
    ),
    (
        "refund_raw",
        "evt_refund_raw",
        "withdrawal.completed",
        "t=1700000000,v1=624a1fe24a1af4dbc4937b739dd56e858f38f9077b1424ada3ddcef8e77bf649",
        1,
        '{"event_id":"evt_refund_raw","event_type":"withdrawal.completed","version":1,"occurred_at":1700000000,"data":{"withdrawal_id":"wdr_2","invoice_id":"inv_1","mode":"overpayment","external_order_id":"refund-order-1","status":"completed","is_final":true,"is_test":false,"amount":"10.50","currency":"USDT","network":"TON","destination_address":"0:ca6e321c7cce9ecedf0a8ca2492ec8592494aa5fb5ce0387dff96ef6af982a3e","first_sender":"0:ca6e321c7cce9ecedf0a8ca2492ec8592494aa5fb5ce0387dff96ef6af982a3e","created_at":1700000000,"completed_at":1700000000}}',
        [
            (("destination_address",), "0:ca6e321c7cce9ecedf0a8ca2492ec8592494aa5fb5ce0387dff96ef6af982a3e"),
            (("first_sender",), "0:ca6e321c7cce9ecedf0a8ca2492ec8592494aa5fb5ce0387dff96ef6af982a3e"),
            (("amount",), "10.50"),
            (("network",), "TON"),
            (("is_test",), False),
            (("invoice_id",), "inv_1"),
            (("mode",), "overpayment"),
            (("external_order_id",), "refund-order-1"),
            (("is_final",), True),
            (("created_at",), 1700000000),
            (("completed_at",), 1700000000),
        ],
    ),
    (
        "channel_deposit_raw",
        "evt_channel_deposit_raw",
        "payment_channel.deposit.confirmed",
        "t=1700000000,v1=65304a7b178cf3585bd4dbf8896e7819539aa23a66b566f12142cc0f601e304b",
        1,
        '{"event_id":"evt_channel_deposit_raw","event_type":"payment_channel.deposit.confirmed","version":1,"occurred_at":1700000000,"data":{"id":"pcd_1","status":"confirmed","is_test":false,"network":"TON","currency":"USDT","gross":"10.50","contract_address":"0:b113a994b5024a16719f69139328eb759596c38a25f59028b146fecdc3621dfe","source_address":"0:ca6e321c7cce9ecedf0a8ca2492ec8592494aa5fb5ce0387dff96ef6af982a3e","destination_address":"0:ca6e321c7cce9ecedf0a8ca2492ec8592494aa5fb5ce0387dff96ef6af982a3e"}}',
        [
            (("contract_address",), "0:b113a994b5024a16719f69139328eb759596c38a25f59028b146fecdc3621dfe"),
            (("source_address",), "0:ca6e321c7cce9ecedf0a8ca2492ec8592494aa5fb5ce0387dff96ef6af982a3e"),
            (("destination_address",), "0:ca6e321c7cce9ecedf0a8ca2492ec8592494aa5fb5ce0387dff96ef6af982a3e"),
            (("gross",), "10.50"),
            (("network",), "TON"),
            (("is_test",), False),
        ],
    ),
    (
        "invoice_friendly",
        "evt_invoice_friendly",
        "invoice.paid",
        "t=1700000000,v1=443f23a357da0190dbe80a62a3543cbe31d901d94a56fbb02164b9670755b4e3",
        1,
        '{"event_id":"evt_invoice_friendly","event_type":"invoice.paid","version":1,"occurred_at":1700000000,"data":{"invoice_id":"inv_1","status":"paid","is_test":false,"payment":{"network":"TON","currency":"USDT","address":"UQDKbjIcfM6ezt8KjKJJLshZJJSqX7XOA4ff-W72r5gqPuwA","contract_address":"EQCxE6mUtQJKFnGfaROTKOt1lZbDiiX1kCixRv7Nw2Id_sDs","expected":"10.50"}}}',
        [
            (("payment", "address"), "UQDKbjIcfM6ezt8KjKJJLshZJJSqX7XOA4ff-W72r5gqPuwA"),
            (("payment", "contract_address"), "EQCxE6mUtQJKFnGfaROTKOt1lZbDiiX1kCixRv7Nw2Id_sDs"),
            (("payment", "expected"), "10.50"),
            (("payment", "network"), "TON"),
            (("is_test",), False),
        ],
    ),
    (
        "withdrawal_friendly",
        "evt_withdrawal_friendly",
        "withdrawal.completed",
        "t=1700000000,v1=db8ec30417aa24b9f9a1fef4029d6ee9783b9c4d51fa910552f3f69f3e85f76e",
        1,
        '{"event_id":"evt_withdrawal_friendly","event_type":"withdrawal.completed","version":1,"occurred_at":1700000000,"data":{"withdrawal_id":"wdr_1","status":"completed","is_test":false,"network":"TON","currency":"USDT","amount":"10.50","destination_address":"UQDKbjIcfM6ezt8KjKJJLshZJJSqX7XOA4ff-W72r5gqPuwA"}}',
        [
            (("destination_address",), "UQDKbjIcfM6ezt8KjKJJLshZJJSqX7XOA4ff-W72r5gqPuwA"),
            (("amount",), "10.50"),
            (("network",), "TON"),
            (("is_test",), False),
        ],
    ),
    (
        "refund_friendly",
        "evt_refund_friendly",
        "withdrawal.completed",
        "t=1700000000,v1=12091805f2b1ef4272463081317ebe8397d0f435f7cc614b28f621dd76af3a1b",
        1,
        '{"event_id":"evt_refund_friendly","event_type":"withdrawal.completed","version":1,"occurred_at":1700000000,"data":{"withdrawal_id":"wdr_2","invoice_id":"inv_1","mode":"overpayment","external_order_id":"refund-order-1","status":"completed","is_final":true,"is_test":false,"amount":"10.50","currency":"USDT","network":"TON","destination_address":"UQDKbjIcfM6ezt8KjKJJLshZJJSqX7XOA4ff-W72r5gqPuwA","first_sender":"UQDKbjIcfM6ezt8KjKJJLshZJJSqX7XOA4ff-W72r5gqPuwA","created_at":1700000000,"completed_at":1700000000,"type":"refund","project_id":"prj_1"}}',
        [
            (("destination_address",), "UQDKbjIcfM6ezt8KjKJJLshZJJSqX7XOA4ff-W72r5gqPuwA"),
            (("first_sender",), "UQDKbjIcfM6ezt8KjKJJLshZJJSqX7XOA4ff-W72r5gqPuwA"),
            (("amount",), "10.50"),
            (("network",), "TON"),
            (("is_test",), False),
            (("invoice_id",), "inv_1"),
            (("mode",), "overpayment"),
            (("external_order_id",), "refund-order-1"),
            (("is_final",), True),
            (("created_at",), 1700000000),
            (("completed_at",), 1700000000),
            (("type",), "refund"),
            (("project_id",), "prj_1"),
        ],
    ),
    (
        "channel_deposit_friendly",
        "evt_channel_deposit_friendly",
        "payment_channel.deposit.confirmed",
        "t=1700000000,v1=71d49447016c1f340b666a1b9098d8389347898e1bbf0eb43dda2b72ae0908c3",
        1,
        '{"event_id":"evt_channel_deposit_friendly","event_type":"payment_channel.deposit.confirmed","version":1,"occurred_at":1700000000,"data":{"id":"pcd_1","status":"confirmed","is_test":false,"network":"TON","currency":"USDT","gross":"10.50","contract_address":"EQCxE6mUtQJKFnGfaROTKOt1lZbDiiX1kCixRv7Nw2Id_sDs","source_address":"UQDKbjIcfM6ezt8KjKJJLshZJJSqX7XOA4ff-W72r5gqPuwA","destination_address":"UQDKbjIcfM6ezt8KjKJJLshZJJSqX7XOA4ff-W72r5gqPuwA"}}',
        [
            (("contract_address",), "EQCxE6mUtQJKFnGfaROTKOt1lZbDiiX1kCixRv7Nw2Id_sDs"),
            (("source_address",), "UQDKbjIcfM6ezt8KjKJJLshZJJSqX7XOA4ff-W72r5gqPuwA"),
            (("destination_address",), "UQDKbjIcfM6ezt8KjKJJLshZJJSqX7XOA4ff-W72r5gqPuwA"),
            (("gross",), "10.50"),
            (("network",), "TON"),
            (("is_test",), False),
        ],
    ),
    (
        "invoice_v1",
        "evt_invoice_v1",
        "invoice.paid",
        "t=1700000000,v1=5c3feef93b8332f1d0bb4b66f5bfca34e9d45d6a798ecf195877c3eeefe71196",
        1,
        '{"event_id":"evt_invoice_v1","event_type":"invoice.paid","version":1,"occurred_at":1700000000,"data":{"invoice_id":"inv_1","status":"paid","is_test":false,"payment":{"network":"TON","currency":"USDT","address":"0:ca6e321c7cce9ecedf0a8ca2492ec8592494aa5fb5ce0387dff96ef6af982a3e","contract_address":"0:b113a994b5024a16719f69139328eb759596c38a25f59028b146fecdc3621dfe","expected":"10.50"}}}',
        [
            (("payment", "address"), "0:ca6e321c7cce9ecedf0a8ca2492ec8592494aa5fb5ce0387dff96ef6af982a3e"),
            (("payment", "contract_address"), "0:b113a994b5024a16719f69139328eb759596c38a25f59028b146fecdc3621dfe"),
            (("payment", "expected"), "10.50"),
            (("payment", "network"), "TON"),
            (("is_test",), False),
        ],
    ),
    (
        "withdrawal_v1",
        "evt_withdrawal_v1",
        "withdrawal.completed",
        "t=1700000000,v1=fdbbc099095180b35f8939c8021bf73158cb3d2c99cf478b89ce7fd860447c63",
        1,
        '{"event_id":"evt_withdrawal_v1","event_type":"withdrawal.completed","version":1,"occurred_at":1700000000,"data":{"withdrawal_id":"wdr_1","status":"completed","is_test":false,"network":"TON","currency":"USDT","amount":"10.50","destination_address":"0:ca6e321c7cce9ecedf0a8ca2492ec8592494aa5fb5ce0387dff96ef6af982a3e"}}',
        [
            (("destination_address",), "0:ca6e321c7cce9ecedf0a8ca2492ec8592494aa5fb5ce0387dff96ef6af982a3e"),
            (("amount",), "10.50"),
            (("network",), "TON"),
            (("is_test",), False),
        ],
    ),
    (
        "refund_v1",
        "evt_refund_v1",
        "withdrawal.completed",
        "t=1700000000,v1=64ea37ea6428a281e13bc1edb5965f9b826f7fdbce04e859548cbf0f5989dbba",
        1,
        '{"event_id":"evt_refund_v1","event_type":"withdrawal.completed","version":1,"occurred_at":1700000000,"data":{"withdrawal_id":"wdr_2","invoice_id":"inv_1","type":"refund","status":"completed","is_test":false,"network":"TON","currency":"USDT","amount":"10.50","destination_address":"0:ca6e321c7cce9ecedf0a8ca2492ec8592494aa5fb5ce0387dff96ef6af982a3e","first_sender":"0:ca6e321c7cce9ecedf0a8ca2492ec8592494aa5fb5ce0387dff96ef6af982a3e"}}',
        [
            (("destination_address",), "0:ca6e321c7cce9ecedf0a8ca2492ec8592494aa5fb5ce0387dff96ef6af982a3e"),
            (("first_sender",), "0:ca6e321c7cce9ecedf0a8ca2492ec8592494aa5fb5ce0387dff96ef6af982a3e"),
            (("amount",), "10.50"),
            (("network",), "TON"),
            (("is_test",), False),
            (("type",), "refund"),
            (("invoice_id",), "inv_1"),
        ],
    ),
    (
        "channel_deposit_v1",
        "evt_channel_deposit_v1",
        "payment_channel.deposit.confirmed",
        "t=1700000000,v1=26171784044cbce51177d844f98bd4dff1ccb33f7ea9be273ee5a266eb396557",
        1,
        '{"event_id":"evt_channel_deposit_v1","event_type":"payment_channel.deposit.confirmed","version":1,"occurred_at":1700000000,"data":{"id":"pcd_1","status":"confirmed","is_test":false,"network":"TON","currency":"USDT","gross":"10.50","contract_address":"0:b113a994b5024a16719f69139328eb759596c38a25f59028b146fecdc3621dfe","source_address":"0:ca6e321c7cce9ecedf0a8ca2492ec8592494aa5fb5ce0387dff96ef6af982a3e","destination_address":"0:ca6e321c7cce9ecedf0a8ca2492ec8592494aa5fb5ce0387dff96ef6af982a3e"}}',
        [
            (("contract_address",), "0:b113a994b5024a16719f69139328eb759596c38a25f59028b146fecdc3621dfe"),
            (("source_address",), "0:ca6e321c7cce9ecedf0a8ca2492ec8592494aa5fb5ce0387dff96ef6af982a3e"),
            (("destination_address",), "0:ca6e321c7cce9ecedf0a8ca2492ec8592494aa5fb5ce0387dff96ef6af982a3e"),
            (("gross",), "10.50"),
            (("network",), "TON"),
            (("is_test",), False),
        ],
    ),
    (
        "invoice_v2",
        "evt_invoice_v2",
        "invoice.paid",
        "t=1700000000,v1=b8aab224da702b154a069dd39a1c0ffa2bc3b5670436f577fe46e7a7d57e7bea",
        2,
        '{"event_id":"evt_invoice_v2","event_type":"invoice.paid","version":2,"occurred_at":1700000000,"data":{"invoice_id":"inv_1","status":"paid","is_test":false,"payment":{"network":"TON","currency":"USDT","address":"UQDKbjIcfM6ezt8KjKJJLshZJJSqX7XOA4ff-W72r5gqPuwA","contract_address":"EQCxE6mUtQJKFnGfaROTKOt1lZbDiiX1kCixRv7Nw2Id_sDs","expected":"10.50"}}}',
        [
            (("payment", "address"), "UQDKbjIcfM6ezt8KjKJJLshZJJSqX7XOA4ff-W72r5gqPuwA"),
            (("payment", "contract_address"), "EQCxE6mUtQJKFnGfaROTKOt1lZbDiiX1kCixRv7Nw2Id_sDs"),
            (("payment", "expected"), "10.50"),
            (("payment", "network"), "TON"),
            (("is_test",), False),
        ],
    ),
    (
        "withdrawal_v2",
        "evt_withdrawal_v2",
        "withdrawal.completed",
        "t=1700000000,v1=188597aa50246e9c4906d31728643cc9c539c1e4bdec083cd0a312a305882fc5",
        2,
        '{"event_id":"evt_withdrawal_v2","event_type":"withdrawal.completed","version":2,"occurred_at":1700000000,"data":{"withdrawal_id":"wdr_1","status":"completed","is_test":false,"network":"TON","currency":"USDT","amount":"10.50","destination_address":"UQDKbjIcfM6ezt8KjKJJLshZJJSqX7XOA4ff-W72r5gqPuwA"}}',
        [
            (("destination_address",), "UQDKbjIcfM6ezt8KjKJJLshZJJSqX7XOA4ff-W72r5gqPuwA"),
            (("amount",), "10.50"),
            (("network",), "TON"),
            (("is_test",), False),
        ],
    ),
    (
        "refund_v2",
        "evt_refund_v2",
        "withdrawal.completed",
        "t=1700000000,v1=7a9ebb281ce92c8e2e3860f5111ba39400ca62b7ca1433d83d541381c1508276",
        2,
        '{"event_id":"evt_refund_v2","event_type":"withdrawal.completed","version":2,"occurred_at":1700000000,"data":{"withdrawal_id":"wdr_2","invoice_id":"inv_1","type":"refund","status":"completed","is_test":false,"network":"TON","currency":"USDT","amount":"10.50","destination_address":"UQDKbjIcfM6ezt8KjKJJLshZJJSqX7XOA4ff-W72r5gqPuwA","first_sender":"UQDKbjIcfM6ezt8KjKJJLshZJJSqX7XOA4ff-W72r5gqPuwA"}}',
        [
            (("destination_address",), "UQDKbjIcfM6ezt8KjKJJLshZJJSqX7XOA4ff-W72r5gqPuwA"),
            (("first_sender",), "UQDKbjIcfM6ezt8KjKJJLshZJJSqX7XOA4ff-W72r5gqPuwA"),
            (("amount",), "10.50"),
            (("network",), "TON"),
            (("is_test",), False),
            (("type",), "refund"),
            (("invoice_id",), "inv_1"),
        ],
    ),
    (
        "channel_deposit_v2",
        "evt_channel_deposit_v2",
        "payment_channel.deposit.confirmed",
        "t=1700000000,v1=97136e2e98719857858cae4a2db9cdc3a4592b8fd45d0b064f81192ecc1d732f",
        2,
        '{"event_id":"evt_channel_deposit_v2","event_type":"payment_channel.deposit.confirmed","version":2,"occurred_at":1700000000,"data":{"id":"pcd_1","status":"confirmed","is_test":false,"network":"TON","currency":"USDT","gross":"10.50","contract_address":"EQCxE6mUtQJKFnGfaROTKOt1lZbDiiX1kCixRv7Nw2Id_sDs","source_address":"UQDKbjIcfM6ezt8KjKJJLshZJJSqX7XOA4ff-W72r5gqPuwA","destination_address":"UQDKbjIcfM6ezt8KjKJJLshZJJSqX7XOA4ff-W72r5gqPuwA"}}',
        [
            (("contract_address",), "EQCxE6mUtQJKFnGfaROTKOt1lZbDiiX1kCixRv7Nw2Id_sDs"),
            (("source_address",), "UQDKbjIcfM6ezt8KjKJJLshZJJSqX7XOA4ff-W72r5gqPuwA"),
            (("destination_address",), "UQDKbjIcfM6ezt8KjKJJLshZJJSqX7XOA4ff-W72r5gqPuwA"),
            (("gross",), "10.50"),
            (("network",), "TON"),
            (("is_test",), False),
        ],
    ),
]


class TestProductConstants(unittest.TestCase):
    """Verify exact Paymos product constants and zero drift."""

    def test_canonical_hosts_and_user_agent(self) -> None:
        self.assertEqual(paymos.API_BASE_URL, "https://api.paymos.io")
        self.assertTrue(paymos.USER_AGENT.startswith("paymos-"))
        self.assertEqual(paymos.CHECKOUT_HOSTS, ("checkout.paymos.io", "pay.paymos.io"))

    def test_assets_strict_separation(self) -> None:
        self.assertEqual(paymos.STABLECOINS, ("USDT", "USDC", "USD1", "DAI"))
        self.assertEqual(paymos.GOLD_BACKED_ASSETS, ("XAUT",))
        self.assertNotIn("XAUT", paymos.STABLECOINS)
        self.assertEqual(paymos.CRYPTO_MINOR_UNITS["USDT"], 2)
        self.assertEqual(paymos.CRYPTO_MINOR_UNITS["USDC"], 2)
        self.assertEqual(paymos.CRYPTO_MINOR_UNITS["USD1"], 2)
        self.assertEqual(paymos.CRYPTO_MINOR_UNITS["DAI"], 2)
        self.assertEqual(paymos.CRYPTO_MINOR_UNITS["XAUT"], 6)

    def test_networks_deposit_vs_withdrawal(self) -> None:
        self.assertEqual(len(paymos.DEPOSIT_NETWORKS), 13)
        self.assertEqual(len(paymos.WITHDRAWAL_NETWORKS), 11)
        self.assertEqual(paymos.PAYMENT_CHANNEL_NETWORKS, paymos.WITHDRAWAL_NETWORKS)
        self.assertEqual(paymos.DEPOSIT_ONLY_NETWORKS, ("NEAR", "SUI"))
        for net in ("NEAR", "SUI"):
            self.assertIn(net, paymos.DEPOSIT_NETWORKS)
            self.assertNotIn(net, paymos.WITHDRAWAL_NETWORKS)

    def test_fiat_currencies_and_minor_units(self) -> None:
        self.assertEqual(len(paymos.FIAT_CURRENCIES), 45)
        self.assertEqual(len(paymos.SUPPORTED_CURRENCIES), 50)
        zero_dp = {k for k, v in paymos.FIAT_MINOR_UNITS.items() if v == 0}
        three_dp = {k for k, v in paymos.FIAT_MINOR_UNITS.items() if v == 3}
        two_dp = {k for k, v in paymos.FIAT_MINOR_UNITS.items() if v == 2}
        self.assertEqual(zero_dp, {"JPY", "KRW", "VND", "CLP"})
        self.assertEqual(three_dp, {"BHD", "KWD"})
        self.assertEqual(len(two_dp), 39)

    def test_invoice_statuses_and_webhook_events(self) -> None:
        self.assertEqual(len(paymos.INVOICE_STATUSES), 9)
        self.assertEqual(paymos.InvoiceStatus.PAID, "paid")
        self.assertEqual(paymos.InvoiceStatus.AWAITING_CLIENT, "awaiting_client")
        self.assertTrue(paymos.is_invoice_status("paid"))
        self.assertTrue(paymos.is_invoice_status(paymos.InvoiceStatus.UNDERPAID_WAITING))
        self.assertFalse(paymos.is_invoice_status("settled"))
        self.assertFalse(paymos.is_invoice_status(None))

        self.assertEqual(len(paymos.INVOICE_WEBHOOK_EVENTS), 9)
        self.assertEqual(len(paymos.PAYMENT_CHANNEL_WEBHOOK_EVENTS), 3)
        self.assertEqual(len(paymos.WITHDRAWAL_WEBHOOK_EVENTS), 6)
        self.assertEqual(len(paymos.WEBHOOK_EVENTS), 18)
        self.assertEqual(len(set(paymos.WEBHOOK_EVENTS)), 18)
        self.assertTrue(paymos.is_webhook_event("invoice.paid_late"))
        self.assertTrue(paymos.is_webhook_event("payment_channel.deposit.confirmed"))
        self.assertTrue(paymos.is_webhook_event("withdrawal.completion_rewound"))
        self.assertFalse(paymos.is_webhook_event("invoice.unknown"))
        self.assertFalse(paymos.is_webhook_event(123))


class TestHostedCheckoutUrlValidation(unittest.TestCase):
    """Strict Hosted Checkout URL allowlist & bypass resistance."""

    def test_accepts_canonical_checkout_and_short_pay_urls(self) -> None:
        u1 = "https://checkout.paymos.io/invoice/inv_01J9XYZ_abc-123"
        u2 = "https://pay.paymos.io/i/inv_01J9XYZ_abc-123"
        self.assertEqual(paymos.validate_hosted_checkout_url(u1), u1)
        self.assertEqual(paymos.validate_hosted_checkout_url(u2), u2)
        self.assertEqual(paymos.build_hosted_checkout_url("inv_1"), "https://checkout.paymos.io/invoice/inv_1")
        self.assertEqual(paymos.build_hosted_checkout_url("inv_1", short=True), "https://pay.paymos.io/i/inv_1")

    def test_rejects_all_malicious_and_non_canonical_urls(self) -> None:
        bad_urls = [
            "",
            "   ",
            "http://checkout.paymos.io/invoice/inv_1",
            "http://pay.paymos.io/i/inv_1",
            "javascript:alert(1)",
            "JavaScript:alert(1)",
            "data:text/html,<script>alert(1)</script>",
            "vbscript:msgbox(1)",
            "file:///etc/passwd",
            "//checkout.paymos.io/invoice/inv_1",
            "https://checkout.paymos.io/invoice/inv_1?foo=bar",
            "https://checkout.paymos.io/invoice/inv_1#section",
            "https://pay.paymos.io/i/inv_1?redirect=https://evil.example",
            "https://checkout.paymos.io/invoice/inv_1%20",
            "https://checkout.paymos.io/invoice/inv_%2e%2e",
            "https://checkout.paymos.io/invoice/inv_%2f1",
            "https://checkout.paymos.io/invoice/inv_%0a1",
            "https://checkout.paymos.io/invoice/..",
            "https://checkout.paymos.io/invoice/../other",
            "https://checkout.paymos.io/invoice/inv_1/extra",
            "https://checkout.paymos.io/invoice/inv_1/",
            "https://checkout.paymos.io/invoice/",
            "https://pay.paymos.io/i/",
            "https://checkout.paymos.io:443/invoice/inv_1",
            "https://pay.paymos.io:443/i/inv_1",
            "https://checkout.paymos.io./invoice/inv_1",
            "https://pay.paymos.io./i/inv_1",
            "https://user@checkout.paymos.io/invoice/inv_1",
            "https://user:pass@checkout.paymos.io/invoice/inv_1",
            "https://checkout.paymos.io@evil.example/invoice/inv_1",
            "https://checkout.paymos.io.evil.example/invoice/inv_1",
            "https://evilcheckout.paymos.io/invoice/inv_1",
            f"https://{'paymos'}.io/pay/inv_1",
            f"https://{'paymos'}.io/i/inv_1",
            "https://api.paymos.io/v1/invoices/inv_1",
            "https://127.0.0.1/invoice/inv_1",
            "https://[::1]/invoice/inv_1",
            "HTTPS://checkout.paymos.io/invoice/inv_1",
            "https://CHECKOUT.PAYMOS.IO/invoice/inv_1",
            "https://checkout.paymos.io/invoice/inv_1\n",
            "https://checkout.paymos.io/invoice/inv_1\r\n",
            "https://checkout.paymos.io/invoice/inv_1\x00",
            "https://checkout.paymos.io/invoice/inv_1\u2028",
            "https://checkout.paymos.io\\invoice\\inv_1",
            'https://checkout.paymos.io/invoice/inv_1"onclick="alert(1)',
            "https://checkout.paymos.io/invoice/" + ("a" * 129),
            f"https://checkout.paymos.io/invoice/{_make_synthetic_secret('sk_test', 8)}",
            f"https://checkout.paymos.io/invoice/{_make_synthetic_secret('sk_live', 8)}",
            f"https://checkout.paymos.io/invoice/{_make_synthetic_secret('rk_live', 8)}",
            f"https://checkout.paymos.io/invoice/{_make_synthetic_secret('pk_live', 8)}",
            f"https://pay.paymos.io/i/{_make_synthetic_secret('whsec', 8)}",
        ]
        for bad in bad_urls:
            with self.subTest(url=bad):
                with self.assertRaises(ValueError):
                    paymos.validate_hosted_checkout_url(bad)


class TestCurrencyAndAmountValidation(unittest.TestCase):
    """Validate 45 ISO 4217 fiats + 4 stablecoins + XAUT minor units."""

    def test_valid_amounts_across_minor_units(self) -> None:
        self.assertEqual(paymos.validate_amount("1000", "JPY"), "1000")
        self.assertEqual(paymos.validate_amount("50000", "KRW"), "50000")
        self.assertEqual(paymos.validate_amount("250000", "VND"), "250000")
        self.assertEqual(paymos.validate_amount("15000", "CLP"), "15000")
        self.assertEqual(paymos.validate_amount("12.345", "BHD"), "12.345")
        self.assertEqual(paymos.validate_amount("0.500", "KWD"), "0.500")
        self.assertEqual(paymos.validate_amount("49.00", "USD"), "49.00")
        self.assertEqual(paymos.validate_amount("49", "EUR"), "49")
        self.assertEqual(paymos.validate_amount("19.99", "USDT"), "19.99")
        self.assertEqual(paymos.validate_amount("10.5", "USD1"), "10.5")
        self.assertEqual(paymos.validate_amount("0.000001", "XAUT"), "0.000001")
        self.assertEqual(paymos.validate_amount("1.250000", "XAUT"), "1.250000")

    def test_invalid_currencies_and_amounts(self) -> None:
        for bad_cur in ("", "usd", "USD ", "BTC", "ETH", "SOL", "XXX", "<script>"):
            with self.subTest(currency=bad_cur):
                with self.assertRaises(ValueError):
                    paymos.validate_currency(bad_cur)

        bad_pairs = [
            ("100.5", "JPY"),
            ("100.0", "KRW"),
            ("100.00", "VND"),
            ("100.1", "CLP"),
            ("1.2345", "BHD"),
            ("1.2345", "KWD"),
            ("49.123", "USD"),
            ("49.123", "USDT"),
            ("0.0000001", "XAUT"),
            ("0", "USD"),
            ("0.00", "USD"),
            ("-10.00", "USD"),
            ("+10.00", "USD"),
            ("1e5", "USD"),
            ("NaN", "USD"),
            ("Infinity", "USD"),
            ("0010.00", "USD"),
            (" 10.00", "USD"),
            ("10.00\n", "USD"),
            ("١٠.٠٠", "USD"),
            ("10,00", "EUR"),
        ]
        for amt, cur in bad_pairs:
            with self.subTest(amount=amt, currency=cur):
                with self.assertRaises(ValueError):
                    paymos.validate_amount(amt, cur)


class TestShortcodeRenderingAndXssResistance(unittest.TestCase):
    """Shortcode plugin registration, rendering, and XSS/HTML injection defenses."""

    def test_shortcode_plugin_registers_and_uses_site_config_defaults(self) -> None:
        site = _FakeNikolaSite(
            {
                "PAYMOS_DEFAULT_THEME": "light",
                "PAYMOS_OPEN_IN_NEW_TAB": False,
                "PAYMOS_DEFAULT_LABEL": "Checkout in crypto",
                "PAYMOS_STRICT": True,
            }
        )
        plugin = paymos.PaymosShortcode()
        plugin.set_site(site)

        self.assertIn("paymos", site.shortcode_registry)
        self.assertIn("paymos_badge", site.shortcode_registry)

        rendered, deps = plugin.handler(
            url="https://checkout.paymos.io/invoice/inv_01JABC",
            amount="49.00",
            currency="USD",
            site=site,
            lang="en",
            post=object(),
            filename="pages/checkout.md",
            dependencies=[],
            global_data={},
        )
        self.assertEqual(deps, [])
        self.assertIn('href="https://checkout.paymos.io/invoice/inv_01JABC"', rendered)
        self.assertIn("Checkout in crypto", rendered)
        self.assertIn("49.00 USD", rendered)
        self.assertIn("paymos-theme-light", rendered)
        self.assertNotIn('target="_blank"', rendered)
        self.assertIn('rel="noopener"', rendered)

    def test_new_tab_always_emits_noopener_noreferrer(self) -> None:
        rendered = paymos.render_paymos_button(
            url="https://pay.paymos.io/i/inv_short_1",
            label="Pay now",
            new_tab="true",
        )
        self.assertIn('target="_blank"', rendered)
        self.assertIn('rel="noopener noreferrer"', rendered)
        self.assertNotIn("<script", rendered.lower())
        self.assertNotIn("javascript:", rendered.lower())

    def test_block_data_used_as_label_and_positional_url(self) -> None:
        plugin = paymos.PaymosShortcode()
        rendered, deps = plugin.handler(
            "https://checkout.paymos.io/invoice/inv_pos_1",
            data="  Support this blog  ",
        )
        self.assertEqual(deps, [])
        self.assertIn("Support this blog", rendered)
        self.assertIn('href="https://checkout.paymos.io/invoice/inv_pos_1"', rendered)

    def test_xss_escaping_on_all_user_supplied_text_fields(self) -> None:
        payload = '<script>alert("xss")</script> & \'quoted\''
        rendered = paymos.render_paymos_button(
            url="https://checkout.paymos.io/invoice/inv_xss_1",
            label=payload,
            aria_label=payload,
            css_class="custom-btn cta_primary",
        )
        self.assertNotIn("<script>", rendered)
        self.assertIn("&lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt;", rendered)
        self.assertIn("&#x27;quoted&#x27;", rendered)
        self.assertIn("custom-btn cta_primary", rendered)

        badge = paymos.render_paymos_badge(
            variant="full",
            title=payload,
            css_class="footer-badge",
        )
        self.assertNotIn("<script>", badge)
        self.assertIn("&lt;script&gt;", badge)
        self.assertIn('data-paymos-group="stablecoins"', badge)
        self.assertIn('data-paymos-group="gold-backed"', badge)
        self.assertIn("XAUT (Gold-backed)", badge)
        self.assertIn('data-paymos-network="NEAR" data-paymos-deposit-only="true"', badge)
        self.assertIn('data-paymos-network="SUI" data-paymos-deposit-only="true"', badge)
        self.assertIn('data-paymos-network="PLASMA"', badge)

    def test_badge_without_deposit_only_shows_11_networks(self) -> None:
        badge = paymos.render_paymos_badge(
            variant="networks",
            include_deposit_only="false",
        )
        self.assertIn('data-paymos-network="TRC20"', badge)
        self.assertIn('data-paymos-network="PLASMA"', badge)
        self.assertNotIn('data-paymos-network="NEAR"', badge)
        self.assertNotIn('data-paymos-network="SUI"', badge)

    def test_rejects_invalid_css_classes_and_embedded_secrets_in_text(self) -> None:
        for bad_cls in (
            '" onclick="alert(1)',
            "btn;background:url(x)",
            "123invalid",
            "btn<script>",
            "a\nb",
            " ".join(f"c{i}" for i in range(9)),
        ):
            with self.subTest(css_class=bad_cls):
                with self.assertRaises(ValueError):
                    paymos.render_paymos_button(
                        url="https://checkout.paymos.io/invoice/inv_1",
                        css_class=bad_cls,
                    )

        leaked_label = f"Pay using {_make_synthetic_secret('sk_test', 8)}"
        with self.assertRaises(ValueError):
            paymos.render_paymos_button(
                url="https://checkout.paymos.io/invoice/inv_1",
                label=leaked_label,
            )

    def test_non_strict_mode_fails_closed_without_href(self) -> None:
        rendered = paymos.render_paymos_button(
            url="javascript:alert(1)",
            strict=False,
        )
        self.assertNotIn("href=", rendered)
        self.assertNotIn("javascript:", rendered)
        self.assertIn("paymos-checkout-error", rendered)

        badge = paymos.render_paymos_badge(variant="unknown", strict="false")
        self.assertNotIn("href=", badge)
        self.assertIn("paymos-checkout-error", badge)

    def test_conflicting_positional_unexpected_kwargs_and_unused_data_secret_fail_closed(self) -> None:
        with self.assertRaises(ValueError):
            paymos.render_paymos_button()
        with self.assertRaises(ValueError):
            paymos.render_paymos_button(
                url="https://checkout.paymos.io/invoice/inv_1",
                invoice_id="inv_1",
            )
        with self.assertRaises(ValueError):
            paymos.render_paymos_button(
                url="https://checkout.paymos.io/invoice/inv_1",
                amount="10.00",
            )

        plugin = paymos.PaymosShortcode()
        with self.assertRaises(ValueError):
            plugin.handler(
                url="https://checkout.paymos.io/invoice/inv_1",
                css_class="btn-a",
                class_name="btn-b",
            )
        # Positional arg mixed with keyword url or invoice_id must fail closed.
        with self.assertRaises(ValueError):
            plugin.handler(
                "https://checkout.paymos.io/invoice/inv_pos",
                url="https://checkout.paymos.io/invoice/inv_kw",
            )
        with self.assertRaises(ValueError):
            plugin.handler(
                "https://checkout.paymos.io/invoice/inv_pos",
                invoice_id="inv_kw",
            )
        with self.assertRaises(ValueError):
            plugin.handler("https://checkout.paymos.io/invoice/inv_1", "extra")
        with self.assertRaises(ValueError):
            plugin.badge_handler("assets", variant="full")
        with self.assertRaises(ValueError):
            plugin.badge_handler("assets", "extra")

        # Unexpected kwargs (typos, XSS attrs, secrets) fail closed in strict & non-strict modes.
        with self.assertRaises(ValueError):
            plugin.handler(
                url="https://checkout.paymos.io/invoice/inv_1",
                onclick="alert(1)",
            )
        out_nonstrict, _ = plugin.handler(
            url="https://checkout.paymos.io/invoice/inv_1",
            api_secret=_make_synthetic_secret("sk_test", 8),
            strict=False,
        )
        self.assertNotIn("href=", out_nonstrict)
        self.assertIn("paymos-checkout-error", out_nonstrict)

        with self.assertRaises(ValueError):
            plugin.badge_handler(variant="assets", onclick="alert(1)")
        badge_nonstrict, _ = plugin.badge_handler(
            variant="assets",
            unknown_opt="1",
            strict=False,
        )
        self.assertIn("paymos-checkout-error", badge_nonstrict)

        # Unused block body data is still scanned for embedded secrets when label/title is set.
        secret_body = f"note {_make_synthetic_secret('sk_test', 8)}"
        with self.assertRaises(ValueError):
            plugin.handler(
                url="https://checkout.paymos.io/invoice/inv_1",
                label="Pay",
                data=secret_body,
            )
        with self.assertRaises(ValueError):
            plugin.badge_handler(
                variant="assets",
                title="Accepted",
                data=secret_body,
            )


class TestConformanceVectors20Of20(unittest.TestCase):
    """Pin and pass ALL 20/20 canonical Paymos SDK conformance vectors."""

    def test_vector_01_post_signing(self) -> None:
        signed = paymos.sign_request(
            api_key="pk_test_key",
            api_secret="sk_test_secret",
            timestamp="1700000000",
            method="POST",
            path="/v1/invoices",
            query="",
            body='{"amount":"10.00"}',
        )
        self.assertEqual(
            signed.body_hash,
            "e9eb495accbce2a0e95bbe079b9f9e42ccae20371c1516e3ed3036d2a787cf53",
        )
        self.assertEqual(signed.signature, "AS+pbf8GlSGee9Oh5XhpasBpXB488AGEoqjDMx+dwak=")
        self.assertEqual(
            signed.authorization,
            "HMAC-SHA256 pk_test_key:AS+pbf8GlSGee9Oh5XhpasBpXB488AGEoqjDMx+dwak=",
        )
        self.assertEqual(signed.headers["Authorization"], signed.authorization)
        self.assertEqual(signed.headers["X-Request-Timestamp"], "1700000000")
        self.assertNotIn("sk_test_secret", repr(signed))
        self.assertNotIn("AS+pbf8GlSGee9Oh5XhpasBpXB488AGEoqjDMx+dwak=", repr(signed))

    def test_vector_02_post_empty_body_signing(self) -> None:
        self.assertEqual(paymos.sha256_body_hash(""), "")
        self.assertEqual(paymos.sha256_body_hash(b""), "")
        self.assertEqual(paymos.sha256_body_hash(None), "")
        signed = paymos.sign_request(
            api_key="pk_test_key",
            api_secret="sk_test_secret",
            timestamp="1700000000",
            method="POST",
            path="/v1/invoices/inv_74BPZFhr9qy9Uz2fbRkdJX/cancel",
            query="",
            body="",
        )
        self.assertEqual(signed.body_hash, "")
        self.assertEqual(signed.signature, "3vOr/bIyVDPQWapX33E1H5tdzAseP+orHIX0q/HNuR8=")
        self.assertEqual(
            signed.authorization,
            "HMAC-SHA256 pk_test_key:3vOr/bIyVDPQWapX33E1H5tdzAseP+orHIX0q/HNuR8=",
        )

    def test_vector_03_get_query_signing(self) -> None:
        canonical_q = paymos.canonicalize_query(
            {"status": ["paid_over", "paid"], "project_id": "prj/a", "limit": 50}
        )
        self.assertEqual(
            canonical_q,
            "?limit=50&project_id=prj%2Fa&status=paid&status=paid_over",
        )
        signed = paymos.sign_request(
            api_key="pk_test_key",
            api_secret="sk_test_secret",
            timestamp="1700000000",
            method="GET",
            path="/v1/invoices",
            query=canonical_q,
            body="",
        )
        self.assertEqual(signed.body_hash, "")
        self.assertEqual(signed.signature, "O8M5GGSzzJAgj5w1jDViIWS4njJvohvnZi7+twuG+e0=")

    def test_vector_04_dual_v1_webhook_rotation(self) -> None:
        raw_body = (
            '{"event_id":"evt_123","event_type":"invoice.paid","version":1,'
            '"occurred_at":1700000000,"data":{"invoice_id":"inv_123"}}'
        )
        header = (
            "t=1700000000,"
            "v1=ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff,"
            "v1=8f62822925c2d12af1b822edcc1e9392ce064c20d003cbbc11f131485348005b"
        )
        self.assertTrue(
            paymos.verify_webhook_signature(
                raw_body.encode("utf-8"),
                header,
                "whsec_test_secret",
                tolerance_seconds=300,
                now_seconds=1700000000,
            )
        )
        detailed = paymos.verify_webhook_signature_detailed(
            raw_body.encode("utf-8"),
            header,
            "whsec_test_secret",
            tolerance_seconds=300,
            now_seconds=1700000000,
        )
        self.assertTrue(detailed.valid)
        self.assertEqual(detailed.matched_index, 1)
        self.assertEqual(detailed.signature_count, 2)

        event = paymos.parse_webhook_event(
            raw_body.encode("utf-8"),
            header,
            "whsec_test_secret",
            tolerance_seconds=300,
            now_seconds=1700000000,
        )
        self.assertEqual(event["event_id"], "evt_123")
        self.assertEqual(event["event_type"], "invoice.paid")
        self.assertEqual(event["data"]["invoice_id"], "inv_123")

    def test_vectors_05_through_20_ton_webhooks(self) -> None:
        self.assertEqual(len(TON_WEBHOOK_VECTORS), 16)
        for name, event_id, event_type, header, version, raw_body, expectations in TON_WEBHOOK_VECTORS:
            with self.subTest(vector=name):
                event = paymos.parse_webhook_event(
                    raw_body.encode("utf-8"),
                    header,
                    "whsec_sdk_fixture",
                    tolerance_seconds=300,
                    now_seconds=1700000000,
                    require_known_event_type=True,
                )
                self.assertEqual(event["event_id"], event_id)
                self.assertEqual(event["event_type"], event_type)
                self.assertEqual(event["version"], version)
                for path, expected in expectations:
                    cur: Any = event["data"]
                    for seg in path:
                        cur = cur[seg]
                    self.assertEqual(cur, expected)


class TestSigningAndWebhookSecurity(unittest.TestCase):
    """Key/secret environment pairing, previous whsec_* rotation, and fail-closed guards."""

    def test_pk_and_rk_pair_with_matching_live_or_test_sk(self) -> None:
        live_pk = _make_synthetic_secret("pk_live", 6)
        live_rk = _make_synthetic_secret("rk_live", 6)
        live_sk = _make_synthetic_secret("sk_live", 6)
        test_rk = _make_synthetic_secret("rk_test", 6)
        test_sk = _make_synthetic_secret("sk_test", 6)

        self.assertTrue(
            paymos.sign_request(live_pk, live_sk, 1700000000, "GET", "/v1/time").authorization.startswith(
                f"HMAC-SHA256 {live_pk}:"
            )
        )
        self.assertTrue(
            paymos.sign_request(live_rk, live_sk, 1700000000, "GET", "/v1/balances").authorization.startswith(
                f"HMAC-SHA256 {live_rk}:"
            )
        )
        self.assertTrue(
            paymos.sign_request(test_rk, test_sk, 1700000000, "GET", "/v1/balances").authorization.startswith(
                f"HMAC-SHA256 {test_rk}:"
            )
        )

        # Mismatched live/test pairs and swapped prefixes must fail closed.
        bad_pairs = [
            (live_pk, test_sk),
            (live_rk, test_sk),
            ("pk_test_k1", live_sk),
            (test_rk, live_sk),
            (test_sk, test_sk),
            ("pk_test_k1", "pk_test_k2"),
            ("pk_test_k1", "whsec_secret"),
            ("pk_test_a:b", test_sk),
        ]
        for k, s in bad_pairs:
            with self.subTest(api_key=k):
                with self.assertRaises(ValueError):
                    paymos.sign_request(k, s, 1700000000, "GET", "/v1/time")

    def test_webhook_previous_secret_rotation_and_fail_closed_checks(self) -> None:
        body = (
            b'{"event_id":"evt_rot","event_type":"invoice.paid","version":1,'
            b'"occurred_at":1700000000,"data":{"invoice_id":"inv_rot"}}'
        )
        old_secret = "whsec_prev_key"
        new_secret = "whsec_curr_key"
        old_header = paymos.build_webhook_signature_header(old_secret, 1700000000, body)

        # Fails with only new secret, succeeds when previous_secret is supplied.
        self.assertFalse(
            paymos.verify_webhook_signature(body, old_header, new_secret, now_seconds=1700000000)
        )
        res = paymos.verify_webhook_signature_detailed(
            body,
            old_header,
            new_secret,
            previous_secret=old_secret,
            now_seconds=1700000000,
        )
        self.assertTrue(res.valid)
        self.assertEqual(res.matched_secret_index, 1)

        # Replay tolerance boundaries.
        self.assertTrue(
            paymos.verify_webhook_signature(
                body, old_header, old_secret, tolerance_seconds=300, now_seconds=1700000300
            )
        )
        self.assertFalse(
            paymos.verify_webhook_signature(
                body, old_header, old_secret, tolerance_seconds=300, now_seconds=1700000301
            )
        )

        # Reject t=0, negative t, leading zero t, duplicate t, uppercase v1, bad secret prefix.
        sig_hex = paymos.sign_webhook_payload(old_secret, 1700000000, body)
        bad_headers = [
            f"t=0,v1={sig_hex}",
            f"t=-1,v1={sig_hex}",
            f"t=01700000000,v1={sig_hex}",
            f"t=1700000000,t=1700000000,v1={sig_hex}",
            f"t=1700000000,v1={sig_hex.upper()}",
            f"t=1700000000,v1={sig_hex[:-1]}",
            f"t=1700000000,v1={sig_hex},",
            f"t=1700000000,v1={sig_hex},extra=1",
            f"t=1700000000, v1={sig_hex}",
        ]
        for hdr in bad_headers:
            with self.subTest(header=hdr):
                self.assertIsNone(paymos.parse_webhook_signature_header(hdr))
                self.assertFalse(
                    paymos.verify_webhook_signature(body, hdr, old_secret, now_seconds=1700000000)
                )

        for bad_sec in ("", "whsec_", "sk_test_wrong", "pk_test_wrong", "plain_secret"):
            with self.subTest(secret=bad_sec):
                self.assertFalse(
                    paymos.verify_webhook_signature(body, old_header, bad_sec, now_seconds=1700000000)
                )

        # Strict JSON rejects duplicate keys, NaN, deep nesting, control chars, and occurred_at <= 0.
        bad_bodies = [
            b'{"event_id":"a","event_id":"b","event_type":"invoice.paid","version":1,"occurred_at":1700000000,"data":{}}',
            b'{"event_id":"a","event_type":"invoice.paid","version":1,"occurred_at":1700000000,"data":{"x":NaN}}',
            b'{"event_id":"evt\\n1","event_type":"invoice.paid","version":1,"occurred_at":1700000000,"data":{}}',
            b'{"event_id":"evt_1","event_type":"invoice.paid\\r","version":1,"occurred_at":1700000000,"data":{}}',
            b'{"event_id":"evt_1","event_type":"invoice.paid","version":1,"occurred_at":0,"data":{}}',
            b'{"event_id":"evt_1","event_type":"invoice.paid","version":1,"occurred_at":-5,"data":{}}',
            (
                b'{"event_id":"a","event_type":"invoice.paid","version":1,"occurred_at":1700000000,"data":' +
                b'{"a":' * 40 +
                b"1" +
                b"}" * 40 +
                b"}"
            ),
        ]
        for bad_body in bad_bodies:
            with self.subTest(body=bad_body[:60]):
                hdr = paymos.build_webhook_signature_header(old_secret, 1700000000, bad_body)
                with self.assertRaises(paymos.WebhookPayloadError):
                    paymos.parse_webhook_event(bad_body, hdr, old_secret, now_seconds=1700000000)

    def test_request_path_and_problem_header_hardening(self) -> None:
        for bad_path in (
            "v1/invoices",
            "//v1/invoices",
            "/v1//invoices",
            "/v1/../secret",
            "/v1/%2e%2e/secret",
            "/v1/%252e%252e/secret",
            "/v1/%25/invoices",
            "/v1/invoices?a=1",
            "/v1/invoices#frag",
            "/v1/invoices\r\nX-Inject: 1",
            "/v1/invoices/%e2%80%a8",
        ):
            with self.subTest(path=bad_path):
                with self.assertRaises(ValueError):
                    paymos.validate_request_path(bad_path)

        sec = _make_synthetic_secret("sk_test", 8)
        hdrs = paymos.problem_response_headers(
            {
                "X-Request-Id": "req_1",
                "X-Note": f"err {sec}",
                "X-Bad\r\nInject": "val",
                "Bad Header Name": "val",
                "X-Bad:Colon": "val",
                "X-Nul-Val": "ok\x00bad",
                "X-Control-Val": "ok\x07bad",
                "X-Custom-Signature": "t=1700000000,v1=" + ("a" * 64),
                "Authorization": "HMAC-SHA256 pk_test_a:sig",
                "Content-Type": "text/html",
            }
        )
        self.assertEqual(hdrs["Content-Type"], "application/problem+json; charset=utf-8")
        self.assertEqual(hdrs["X-Request-Id"], "req_1")
        self.assertEqual(hdrs["X-Note"], "err [REDACTED]")
        self.assertNotIn("Authorization", hdrs)
        self.assertNotIn("X-Custom-Signature", hdrs)
        self.assertNotIn("X-Bad\r\nInject", hdrs)
        self.assertNotIn("Bad Header Name", hdrs)
        self.assertNotIn("X-Bad:Colon", hdrs)
        self.assertNotIn("X-Nul-Val", hdrs)
        self.assertNotIn("X-Control-Val", hdrs)


class TestProblemDetailsAndRedaction(unittest.TestCase):
    """RFC 9457 ProblemDetails and fail-closed redaction (raw, %XX, \\u00XX, non-split)."""

    def test_problem_details_contract_fixtures_strict_json_and_headers(self) -> None:
        flat_raw = json.dumps(
            {
                "type": "about:blank",
                "title": "Conflict",
                "status": 409,
                "detail": "Conflict.",
                "code": "conflict",
                "field": "client_request_id",
            }
        )
        flat = paymos.parse_problem_details(flat_raw, status=409)
        self.assertIsNotNone(flat)
        assert flat is not None
        self.assertEqual(flat.code, "conflict")
        self.assertEqual(flat.field, "client_request_id")

        multi_raw = json.dumps(
            {
                "type": "about:blank",
                "title": "Bad Request",
                "status": 400,
                "detail": "Validation failed.",
                "code": "validation_failed",
                "errors": [
                    {"code": "field_required", "field": "address", "message": "Required."}
                ],
            }
        )
        multi = paymos.parse_problem_details(multi_raw, status=400)
        self.assertIsNotNone(multi)
        assert multi is not None
        self.assertEqual(len(multi.errors), 1)
        (single_field_err,) = multi.errors
        self.assertEqual(single_field_err["field"], "address")

        # Strict JSON & status bounds (400..599) fail closed.
        self.assertIsNone(paymos.parse_problem_details('{"status":200,"detail":"ok"}'))
        self.assertIsNone(paymos.parse_problem_details('{"status":600,"detail":"bad"}'))
        self.assertIsNone(paymos.parse_problem_details('{"status":400,"detail":"a","detail":"b"}'))

        secret = _make_synthetic_secret("sk_test", 10)
        pd = paymos.build_problem_details(
            401,
            "invalid_signature",
            f"Auth failed for {secret}",
            secrets=(secret,),
        )
        body_json, status_code, headers = pd.to_http_response()
        self.assertEqual(status_code, 401)
        self.assertEqual(headers["Content-Type"], "application/problem+json; charset=utf-8")
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(headers["Cache-Control"], "no-store")
        decoded = json.loads(body_json)
        self.assertEqual(decoded["type"], "https://paymos.io/docs/errors/codes#invalid_signature")
        self.assertNotIn(secret, body_json)
        self.assertIn("[REDACTED]", decoded["detail"])

    def test_redaction_raw_encoded_webhook_signatures_auth_and_control_prefixes(self) -> None:
        sec_sk = _make_synthetic_secret("sk_test", 10)
        sec_live = _make_synthetic_secret("sk_live", 10)
        sec_wh = _make_synthetic_secret("whsec", 10)
        sec_rk = _make_synthetic_secret("rk_live", 10)
        hex64_a = "a" * 64
        hex64_b = "8f62822925c2d12af1b822edcc1e9392ce064c20d003cbbc11f131485348005b"

        # Raw keys & HMAC auth
        self.assertEqual(paymos.redact_secrets(f"key={sec_sk}"), "key=[REDACTED]")
        self.assertEqual(paymos.redact_secrets(f"hook={sec_wh}"), "hook=[REDACTED]")
        self.assertEqual(paymos.redact_secrets(f"payout={sec_rk}"), "payout=[REDACTED]")
        self.assertEqual(
            paymos.redact_secrets("Authorization: HMAC-SHA256 pk_test_k:abc123=="),
            "Authorization: HMAC-SHA256 [REDACTED]",
        )

        # Auth header separator variants: %09, \t, +, \u0009, %20
        for sep_label, raw_auth in [
            ("pct_tab", "Authorization: HMAC-SHA256%09pk_test_k:abc123=="),
            ("lit_tab_escape", r"Authorization: HMAC-SHA256\tpk_test_k:abc123=="),
            ("plus_sep", "Authorization: HMAC-SHA256+pk_test_k:abc123=="),
            ("json_u0009", r"Authorization: HMAC-SHA256\u0009pk_test_k:abc123=="),
            ("pct_space", "Authorization: HMAC-SHA256%20pk_test_k%3Aabc123=="),
        ]:
            with self.subTest(case=sep_label):
                red = paymos.redact_secrets(raw_auth)
                self.assertNotIn("abc123==", red)
                self.assertIn("[REDACTED]", red)

        # Webhook signatures: raw, multi-v1, standalone v1, %3D/%2C, %253D/%252C, \u003d/\u002c
        webhook_cases = [
            ("raw_single", f"X-Webhook-Signature: t=1700000000,v1={hex64_b}"),
            ("raw_multi_v1", f"hdr=t=1700000000,v1={hex64_a},v1={hex64_b}"),
            ("standalone_v1", f"sig v1={hex64_b}."),
            ("pct_encoded", f"sig=t%3D1700000000%2Cv1%3D{hex64_b}"),
            ("double_pct_encoded", f"sig=t%253D1700000000%252Cv1%253D{hex64_b}"),
            ("json_unicode_escaped", f'{{"sig":"t\\u003d1700000000\\u002cv1\\u003d{hex64_b}"}}'),
        ]
        for label, payload in webhook_cases:
            with self.subTest(case=label):
                red = paymos.redact_secrets(payload)
                self.assertNotIn(hex64_b, red)
                self.assertNotIn(hex64_a, red)
                self.assertIn("[REDACTED]", red)

        # Control-byte prefixes (e.g. %0Ask_live_..., %0D..., \u000a...)
        for label, payload, secret_val in [
            ("pct_lf_live", f"foo%0A{sec_live}", sec_live),
            ("double_pct_lf_live", f"foo%250A{sec_live}", sec_live),
            ("pct_cr_test", f"foo%0D{sec_sk}", sec_sk),
            ("json_lf_whsec", f"foo\\u000a{sec_wh}", sec_wh),
        ]:
            with self.subTest(case=label):
                red = paymos.redact_secrets(payload)
                self.assertNotIn(secret_val, red)
                self.assertIn("[REDACTED]", red)

        # Percent-encoded & JSON \u00XX secret tokens
        pct = "".join(f"%{ord(c):02x}" for c in sec_sk)
        double_pct = pct.replace("%", "%25")
        self.assertEqual(paymos.redact_secrets(f"url=https://e.test/?k={pct}"), "url=https://e.test/?k=[REDACTED]")
        self.assertEqual(
            paymos.redact_secrets(f"url=https://e.test/?k={double_pct}"),
            "url=https://e.test/?k=[REDACTED]",
        )
        u_esc = "".join(f"\\u{ord(c):04x}" for c in sec_sk)
        out_u = paymos.redact_secrets(f'{{"err":"{u_esc}"}}')
        self.assertEqual(out_u, '{"err":"[REDACTED]"}')
        self.assertNotIn(sec_sk, out_u)

    def test_redact_and_truncate_never_splits_redacted_marker(self) -> None:
        sec = _make_synthetic_secret("sk_test", 10)
        sample = f"prefix {sec} middle {sec} suffix"
        redacted_full = paymos.redact_secrets(sample)
        self.assertEqual(redacted_full, "prefix [REDACTED] middle [REDACTED] suffix")

        for max_len in range(0, len(redacted_full) + 5):
            for ellipsis in ("...", ""):
                with self.subTest(max_len=max_len, ellipsis=ellipsis):
                    out = paymos.redact_and_truncate(sample, max_len, ellipsis=ellipsis)
                    self.assertLessEqual(len(out), max_len)
                    self.assertNotIn(sec, out)
                    stripped = out.replace("[REDACTED]", "")
                    self.assertNotIn("[", stripped)
                    self.assertNotIn("]", stripped)


if __name__ == "__main__":
    unittest.main()
