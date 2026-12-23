# MIT License
#
# Copyright (c) 2026 Mitchell Flindell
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

import json
import re
from html import escape
from pathlib import Path
from urllib.parse import urlsplit

from nikola.plugin_categories import ShortcodePlugin

MODES = ("live", "test")
OPTIONS = {
    "buy": {
        "label": None,
        "mode": MODES,
        "frame": ("modal", "slideout", "bottom", "fullscreen"),
        "size": ("standard", "compact", "wide", "fullscreen"),
        "timer": None,
        "align": ("left", "center", "right"),
        "css": None,
    },
    "checkout": {"mode": MODES},
    "timer": {"frame": ("inline", "bar", "banner")},
}
SLUG = re.compile(r"[a-zA-Z0-9_-]+")
HOST = re.compile(
    r"([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+plandalf\.dev", re.IGNORECASE | re.ASCII
)
STYLE = "float:none;width:auto;background:#12645d;color:white;padding:.7em 1.3em;border:0;border-radius:8px;font:inherit;cursor:pointer"


def settings(config):
    host = config.get("PLANDALF_HOST", "admin.plandalf.dev")
    mode = config.get("PLANDALF_MODE", "live")
    every = config.get("PLANDALF_LOAD_ON_EVERY_PAGE", False)
    if not isinstance(host, str) or len(host) > 253 or not HOST.fullmatch(host):
        raise ValueError("conf.py: invalid PLANDALF_HOST")
    if mode not in MODES or not isinstance(every, bool):
        raise ValueError(
            "conf.py: use live or test and a boolean for PLANDALF_LOAD_ON_EVERY_PAGE"
        )
    return host.lower(), mode, every


def render(tag, mode):
    name, *args = tag
    kind = name.removeprefix("plandalf-")
    if kind not in OPTIONS or not args:
        raise ValueError(
            "expected plandalf-buy, plandalf-checkout or plandalf-timer and a link or slug"
        )
    slug = args.pop(0)
    if kind != "timer" and re.fullmatch(
        r"https?://[^/\s?#]+/[^\s]*", slug, re.IGNORECASE
    ):
        link = urlsplit(slug)
        if not link.hostname or "\\" in slug:
            raise ValueError("invalid Checkout link")
        slug = link.path.rstrip("/").split("/")[-1]
    values = {}
    for arg in args:
        key, _, value = arg.partition("=")
        if key in values or key not in OPTIONS[kind] or not value.strip():
            raise ValueError(f"invalid or repeated option {key}")
        choices = OPTIONS[kind][key]
        if choices and value not in choices:
            raise ValueError(f"choose {key} from {choices}")
        values[key] = value
    if not SLUG.fullmatch(slug) or not SLUG.fullmatch(values.get("timer", "ok")):
        raise ValueError("invalid Checkout link or Timer slug")
    mode = values.get("mode", mode)
    if kind == "timer":
        return f'<div data-plandalf-promo="{slug}" data-plandalf-frame="{values.get("frame", "inline")}"></div>'
    if kind == "checkout":
        return f'<div data-plandalf-mount="{slug}" data-plandalf-mode="{mode}" style="margin:1em 0; isolation: isolate; width: 100%"></div>'
    extra = "".join(
        f' data-plandalf-{attr}="{values[key]}"'
        for key, attr in (("size", "size"), ("timer", "apply-promo"))
        if key in values
    )
    return (
        f'<div style="margin:1em 0; text-align:{values.get("align", "left")}">'
        f'<button type="button" class="{escape(values.get("css", "plandalf-button"))}" style="{STYLE}" '
        f'data-plandalf-present="{slug}" data-plandalf-mode="{mode}" '
        f'data-plandalf-frame="{values.get("frame", "modal")}"{extra}>{escape(values.get("label", "Buy now"))}</button></div>'
    )


MARKER = re.compile(r"(?:<p>\s*)?<!--pd:([0-9a-f]+)-->(?:\s*</p>)?")


class Plandalf(ShortcodePlugin):
    name = "plandalf-buy"

    def set_site(self, site):
        self.host, self.mode, self.every = settings(site.config)
        self.handler = self.shortcode("buy")
        super().set_site(site)
        for kind in ("checkout", "timer"):
            site.register_shortcode("plandalf-" + kind, self.shortcode(kind))
        filters = site.config["FILTERS"]
        for ext in (".html", ".xml", ".atom", ".rss"):
            key = next(
                (
                    key
                    for key in filters
                    if key == ext or isinstance(key, tuple) and ext in key
                ),
                ext,
            )
            if self.finish not in filters.setdefault(key, []):
                filters[key].insert(0, self.finish)

    def shortcode(self, kind):
        def handle(
            *args, filename=None, site=None, lang=None, post=None, data="", **kw
        ):
            tag = ["plandalf-" + kind, *args, *(f"{k}={v}" for k, v in kw.items())]
            try:
                render(tag, self.mode)
            except ValueError as exc:
                raise ValueError(f"{filename}: {exc}") from exc
            # Keep only inert arguments in fragments. Expand on the canonical page.
            encoded = json.dumps([post.destination_path(lang), tag]).encode().hex()
            return f"<!--pd:{encoded}-->"

        handle.nikola_shortcode_pass_filename = True
        return handle

    def finish(self, filename):
        path = Path(filename)
        html = path.read_text(encoding="utf8")
        if path.suffix != ".html":
            result = re.sub(
                r"(?:&lt;!--pd:[a-f0-9]+--&gt;|<!--pd:[a-f0-9]+-->)", "", html
            )
            if html != result:
                path.write_text(result, encoding="utf8")
            return
        needed = self.every

        def expand(match):
            nonlocal needed
            dest, tag = json.loads(bytes.fromhex(match[1]))
            source = Path(self.site.config["OUTPUT_FOLDER"], dest)
            if source.resolve() != path.resolve():
                return ""
            needed = True
            return render(tag, self.mode)

        result = MARKER.sub(expand, html)
        if needed:
            tag = (
                f'<script async src="https://{self.host}/js/plandalf-sdk.js"></script>'
            )
            result = (
                result.replace("</body>", tag + "</body>", 1)
                if "</body>" in result
                else result + tag
            )
        if result != html:
            path.write_text(result, encoding="utf8")
