Shortcodes for selling from a Nikola site with [Plandalf](https://plandalf.com): a buy button that opens a checkout, a checkout shown in the page, and a deadline timer.

You need a Plandalf account. It's free for your first $2k in sales, and payments go to your own Stripe account.

## Setup

Install with `nikola plugin -i plandalf`, then add your shop's address to `conf.py`:

```python
PLANDALF_HOST = "YOUR-SHOP.plandalf.dev"
PLANDALF_MODE = "live"
PLANDALF_LOAD_ON_EVERY_PAGE = False
```

## Usage

Put each shortcode in its own paragraph. They work in Markdown and reStructuredText, in posts and pages.

```text
{{% plandalf-buy YOUR-CHECKOUT-LINK label="Join for $249" %}}

{{% plandalf-checkout YOUR-CHECKOUT-LINK %}}

{{% plandalf-timer YOUR-TIMER frame=inline %}}
```

Button options: `label`, `css`, `timer`, `mode` (`live` or `test`), `align` (`left`, `center` or `right`), `frame` (`modal`, `slideout`, `bottom` or `fullscreen`) and `size` (`compact`, `standard`, `wide` or `fullscreen`). A timer's `frame` is `inline`, `bar` or `banner`.

A missing or malformed link stops the build with a message naming the file. The shortcodes are left out of index pages and RSS feeds.

## External script

Pages with one of these shortcodes load `https://<your shop>/js/plandalf-sdk.js` in the visitor's browser. Other pages don't, unless you set `PLANDALF_LOAD_ON_EVERY_PAGE`.

Setup guide with screenshots: <https://plandalf.com/docs/frameworks/nikola>
