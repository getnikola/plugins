# Paymos for Nikola v8

Embed strict, XSS-safe [Paymos](https://paymos.io) Hosted Checkout payment buttons and accepted-asset badges inside [Nikola](https://getnikola.com/) v8 posts and pages using pure Python stdlib (zero external pip dependencies).

Paymos is a custodial crypto payment processor with unified double-entry merchant balances per asset (kept separately in the Paymos ledger, with no reserves or rolling reserves and no cards or fiat/bank off-ramps):

- **4 stablecoins:** `USDT`, `USDC`, `USD1`, `DAI` (2 invoice decimal places)
- **1 gold-backed asset:** `XAUT` (6 invoice decimal places)
- **13 mainnet deposit networks:** `TRC20`, `ERC20`, `BEP20`, `POLYGON`, `ARBITRUM`, `OPTIMISM`, `BASE`, `TON`, `AVAX`, `SOL`, `NEAR`, `SUI`, `PLASMA`
- **11 Payment Channel and withdrawal networks:** `NEAR` and `SUI` are deposit-only
- **45 ISO 4217 fiat invoicing currencies:** 0-decimal (`JPY`, `KRW`, `VND`, `CLP`), 3-decimal (`BHD`, `KWD`), and 39 2-decimal currencies
- **Pricing:** `1.0%` standard processing fee per settled incoming transfer (high-volume merchants may qualify for `0.3%` on request); `0%` Paymos withdrawal commission with a disclosed subsidised network fee
- **Onboarding:** Self-serve onboarding with no KYC or KYB documents gating Sandbox or Production at sign-up

## Installation

Install from the Nikola Plugins Index:

```bash
nikola plugin -i paymos
```

Or copy `v8/paymos/` into your Nikola site's `plugins/` directory.

## Shortcodes

### 1. Hosted Checkout Button (`paymos`)

Create invoices server-side against `https://api.paymos.io` and pass the resulting Hosted Checkout URL (`https://checkout.paymos.io/invoice/{id}` or `https://pay.paymos.io/i/{id}`) into your post or page:

```markdown
{{% raw %}}{{% paymos url="https://checkout.paymos.io/invoice/inv_01J9XYZ" label="Pay with crypto" amount="49.00" currency="USD" theme="dark" new_tab="true" %}}{{% /raw %}}
```

You can also pass `invoice_id` or a block label:

```markdown
{{% raw %}}{{% paymos invoice_id="inv_01J9XYZ" amount="19.99" currency="USDT" theme="light" %}}Buy Digital Edition{{% /paymos %}}{{% /raw %}}
```

*(Nikola shortcode note: if a single post contains multiple `paymos` shortcodes and any of them uses the closing `{{% raw %}}{{% /paymos %}}{{% /raw %}}` block form, close every `paymos` shortcode in that file so Nikola's parser matches tags unambiguously.)*

**Security guarantees:**

- Strict Hosted Checkout URL allowlist: ONLY `https://checkout.paymos.io/invoice/{id}` and `https://pay.paymos.io/i/{id}` are accepted (rejects `javascript:`, `data:`, non-HTTPS, `?`, `#`, `%`, `..`, `:443`, trailing dots, userinfo, and embedded credentials).
- Zero external `<script>` tags, zero third-party CDNs, and every user-supplied attribute and text value is escaped with `html.escape(..., quote=True)`.
- `target="_blank"` always emits `rel="noopener noreferrer"`.
- Fail-closed by default (`PAYMOS_STRICT = True` aborts invalid builds; `PAYMOS_STRICT = False` renders a safe escaped placeholder with no `href`).

### 2. Accepted Assets & Networks Badge (`paymos_badge`)

Render a self-contained HTML badge with zero external requests:

```markdown
{{% raw %}}{{% paymos_badge variant="full" theme="dark" title="Pay with crypto via Paymos" %}}{{% /raw %}}
```

Supported `variant` values: `assets` (default), `networks`, `full`. Optional booleans: `include_xaut="true"`, `include_deposit_only="true"`.

## Configuration (`conf.py`)

See `conf.py.sample` for optional non-secret display defaults:

```python
PAYMOS_DEFAULT_THEME = "dark"
PAYMOS_OPEN_IN_NEW_TAB = True
PAYMOS_DEFAULT_LABEL = "Pay with crypto"
PAYMOS_STRICT = True
```

> **Security Warning:** Never place Paymos API keys (`pk_*`, `rk_*`), API secrets (`sk_*`), or webhook signing secrets (`whsec_*`) in `conf.py`, posts, or templates. Static sites are public.

## Optional Python Backend Helpers

`paymos.py` also exposes pure-stdlib helpers for Python backends handling Paymos Merchant API requests (`https://api.paymos.io`) and webhooks:

- `sign_request(...)` — canonical `Authorization: HMAC-SHA256 {api_key}:{base64_hmac_sha256}` + `X-Request-Timestamp` signer (`pk_*` / `rk_*` paired with matching `live`/`test` `sk_*`, empty body hash `""`).
- `verify_webhook_signature(...)` / `parse_webhook_event(...)` — constant-time `X-Webhook-Signature` verifier supporting primary and optional `previous_secret` (`whsec_*`) rotation and replay tolerance.
- `ProblemDetails`, `build_problem_details(...)`, `parse_problem_details(...)`, `redact_secrets(...)`, `redact_and_truncate(...)` — RFC 9457 error envelopes with fail-closed redaction.

## Documentation & Support

- [Paymos Overview](https://paymos.io/docs/overview)
- [Hosted Checkout](https://paymos.io/docs/hosted-checkout)
- [Webhook Signature Verification](https://paymos.io/docs/webhooks/verify)
- [Supported Currencies & Networks](https://paymos.io/docs/supported-currencies)
- [Pricing](https://paymos.io/pricing)
- [Security Documentation](https://paymos.io/docs/security)
- Support: `support@paymos.io` | Security: `security@paymos.io`
