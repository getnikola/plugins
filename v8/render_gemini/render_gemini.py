# Copyright (c) 2026 Gary Gale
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

"""
Render posts and pages as gemtext for a Gemini capsule
"""

from __future__ import annotations

import hashlib
import os
import posixpath
import re
from dataclasses import dataclass, field
from pathlib import Path, PurePath, PurePosixPath
from typing import TYPE_CHECKING, Any, cast
from urllib.parse import quote, unquote, urlsplit, urlunsplit

import lxml.etree
import lxml.html
from lxml.builder import ElementMaker
from nikola import utils
from nikola.plugin_categories import LateTask

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Sequence

    from nikola.nikola import Nikola
    from nikola.post import Post

DEFAULT_OUTPUT_FOLDER = 'gemini'
FEED_FILE = 'atom.xml'
INDEX_PAGES_POSITIONS = ('top', 'bottom')
HEADER_POSITIONS = ('before', 'after')
ATOM_NAMESPACE = 'http://www.w3.org/2005/Atom'
MAGIC_PREFIX = '####MAGIC####'
# RFC-3986 reserved and unreserved characters plus '%'
URL_SAFE_CHARS = ":/?#[]@!$&'()*+,;=%~-._"
# A '%' that doesn't start a %XX escape
STRAY_PERCENT = re.compile(r'%(?![0-9A-Fa-f]{2})')
# The HTML rules for parsing integers: leading whitespace, an optional sign, then digits
HTML_INTEGER = re.compile(r'[\t\n\f\r ]*([+-]?[0-9]+)')
LINE_TYPE_PREFIXES = ('=>', '#', '* ', '>', '```')
PREFORMAT_TOGGLE = '```'
# Replacement for <br> in inline text
LINE_BREAK = '\x00'
HEADING_PREFIXES = {
    'h1': '#',
    'h2': '##',
    'h3': '###',
    'h4': '###',
    'h5': '###',
    'h6': '###',
}
PARAGRAPH_TAGS = frozenset({'p', 'dt', 'dd', 'figcaption', 'summary', 'address', 'caption', 'legend'})
CONTAINER_TAGS = frozenset(
    {
        'article',
        'aside',
        'body',
        'center',
        'details',
        'dialog',
        'div',
        'dl',
        'fieldset',
        'footer',
        'form',
        'header',
        'main',
        'nav',
        'section',
    }
)
BLOCK_TAGS = frozenset(
    {
        *HEADING_PREFIXES,
        *PARAGRAPH_TAGS,
        *CONTAINER_TAGS,
        'blockquote',
        'figure',
        'hr',
        'ol',
        'pre',
        'table',
        'ul',
    }
)
DROPPED_TAGS = frozenset(
    {
        'script',
        'style',
        'template',
        'noscript',
        'svg',
        'input',
        'button',
        'select',
        'textarea',
    }
)
EMBED_LABELS = {
    'iframe': 'Embedded content',
    'video': 'Video',
    'audio': 'Audio',
    'embed': 'Embedded content',
}
FOOTNOTE_REF_CLASSES = frozenset({'footnote-ref', 'footnote-reference'})
FOOTNOTE_BACKREF_CLASSES = frozenset({'footnote-backref', 'fn-backref'})
CODE_CLASSES_IGNORED = frozenset({'code', 'literal-block', 'codehilite', 'highlight', 'sourceCode'})


@dataclass
class Links:
    """
    Link lines collected while converting a document; numbered in order of appearance
    """

    lines: list[str] = field(default_factory=list[str])
    count: int = 0
    resolve: Callable[[str], str] | None = None

    def target(self, url: str) -> str:
        """
        Points a URL at its capsule copy, where there is one, using resolve
        """

        return self.resolve(url) if self.resolve else url

    def add_numbered(self, url: str, label: str) -> int:
        """
        Adds a link line with the next [n] marker, returning n to the caller to allow tagging the text
        """

        self.count += 1
        self.lines.append(link_line(self.target(url), f'[{self.count}] {label}'))
        return self.count

    def add(self, url: str, label: str) -> None:
        """
        Adds a link line without a marker, for images and embeds that don't have any text to tag
        """

        self.lines.append(link_line(self.target(url), label))

    def pop(self, start: int) -> list[str]:
        """
        Pop and return link lines
        """

        popped = self.lines[start:]
        del self.lines[start:]
        return popped


@dataclass(frozen=True)
class CapsuleComponents:
    """
    The parts of a capsule a document needs to be able to rewrite its links and wrap its content

    - documents holds the output-relative HTML paths that have a gemtext counterpart
    - copied holds the output-relative paths of files copied into the capsule as is
    """

    site_url: str
    index_file: str
    documents: frozenset[str] = frozenset()
    copied: frozenset[str] = frozenset()
    header: str = ''
    header_position: str = 'before'
    footer: str = ''


@dataclass(frozen=True)
class Entry:
    """
    One post in an index, archive or tag listing
    """

    path: str
    date: str
    title: str
    published: str = ''
    updated: str = ''


@dataclass(frozen=True)
class FeedElement:
    """
    The feed-level elements of an Atom feed; url is the feed's own URL and home the capsule index's
    """

    title: str
    subtitle: str
    author: str
    url: str
    home: str
    updated: str


@dataclass(frozen=True)
class LanguageComponents:
    """
    One language's share of the capsule

    documents holds the output-relative HTML paths of its posts, pages and index pages; feed is
    the Atom feed's path and text, or None when the language has no posts.
    """

    posts: list[Post]
    indexes: dict[str, tuple[str, list[str]]]
    documents: frozenset[str]
    feed: tuple[str, str] | None


class SiteNotSetError(RuntimeError):
    """
    Nikola hasn't called set_site() on this plugin
    """


class InvalidSettingError(ValueError):
    """
    A GEMINI_* setting in conf.py holds a value the plugin doesn't accept
    """

    def __init__(self, name: str, value: object, accepted: Sequence[str]) -> None:
        super().__init__(f'{name} is {value!r}; expected one of {", ".join(map(repr, accepted))}')


def collapse(text: str) -> str:
    """
    Collapse multiple whitespace and line breaks to single spaces, dropping soft-hyphens
    """

    return ' '.join(text.replace('\xad', '').replace(LINE_BREAK, ' ').split())


def encode_url(url: str) -> str:
    """
    Percent-encodes the characters a URL can't hold, keeping %XX escapes and encoding any other '%' as %25
    """

    return STRAY_PERCENT.sub('%25', quote(url.strip(), safe=URL_SAFE_CHARS))


def encode_path(path: str) -> str:
    """
    Percent-encodes a capsule path so '#', '?' and '%' in a file name stay part of the path
    """

    return quote(path, safe='/')


def link_line(url: str, label: str) -> str:
    """
    Format a gemtext link line with a percent-encoded URL
    """

    encoded = encode_url(url)
    label = collapse(label)
    return f'=> {encoded} {label}' if label else f'=> {encoded}'


def text_line(text: str) -> str:
    """
    Prevents a text line from being read as a link, heading, list, quote or preformat toggle
    """

    return f' {text}' if text.startswith(LINE_TYPE_PREFIXES) else text


def get_tag(element: lxml.html.HtmlElement) -> str:
    """
    Return the element's tag as a str (note that lxml can also types this as bytes or QName)
    """

    return element.tag if isinstance(element.tag, str) else ''


def get_css_classes(element: lxml.html.HtmlElement) -> set[str]:
    """
    Gets the element's CSS classes as a set, or empty is no CSS is present
    """

    return set((element.get('class') or '').split())


def is_node(child: lxml.html.HtmlElement) -> bool:
    """
    Is this child an element, non comment, processing instruction or entity?
    """

    return not isinstance(
        child,
        (
            lxml.html.HtmlComment,
            lxml.html.HtmlProcessingInstruction,
            lxml.html.HtmlEntity,
        ),
    )


def file_name(url: str) -> str:
    """
    Pulls the decoded file name from the end of a URL's path, to label images that come without any alt text
    """

    return unquote(PurePosixPath(urlsplit(url).path).name)


def embed_source(element: lxml.html.HtmlElement) -> str:
    """
    Return the src of an iframe, video, audio or embed, falling back to the first <source> child
    """

    src = element.get('src')
    if src:
        return src

    for source in element.iter('source'):
        source_src = source.get('src')

        if source_src:
            return source_src

    return ''


def inline(element: lxml.html.HtmlElement, links: Links, parts: list[str]) -> None:
    """
    Append the text of element's content to parts, with LINE_BREAK for each <br>.

    Links add a [n] marker to the text and a numbered link line. Images and embeds add an
    unnumbered link line.
    """

    if element.text:
        parts.append(element.text)

    for child in element:
        inline_child(child, links, parts)

        if child.tail:
            parts.append(child.tail)


def inline_child(child: lxml.html.HtmlElement, links: Links, parts: list[str]) -> None:
    """
    Turns one inline child into text in parts, splitting out line breaks, links, images and
    embeds.
    """

    if not is_node(child) or child.tag in DROPPED_TAGS:
        return

    match get_tag(child):
        case 'br':
            parts.append(LINE_BREAK)

        case 'a':
            inline_anchor(child, links, parts)

        case 'img':
            src = child.get('src')

            if src:
                links.add(src, child.get('alt') or file_name(src))

        case tag if tag in EMBED_LABELS:
            src = embed_source(child)

            if src:
                title = child.get('title')
                links.add(src, f'{EMBED_LABELS[tag]}: {title}' if title else EMBED_LABELS[tag])

        case tag if tag in BLOCK_TAGS:
            parts.append(' ')
            inline(child, links, parts)
            parts.append(' ')

        case _:
            inline(child, links, parts)


def inline_anchor(anchor: lxml.html.HtmlElement, links: Links, parts: list[str]) -> None:
    """
    Convert an anchor; footnote references become [^n], backlinks are dropped, all other links get an [n] marker
    """

    anchor_classes = get_css_classes(anchor)
    role = anchor.get('role')

    if anchor_classes & FOOTNOTE_BACKREF_CLASSES or role == 'doc-backlink':
        return

    if anchor_classes & FOOTNOTE_REF_CLASSES or role == 'doc-noteref':
        parts.append(f'[^{collapse(anchor.text_content()).strip("[]")}]')
        return

    href = (anchor.get('href') or '').strip()
    label_parts: list[str] = []
    start = len(links.lines)
    inline(anchor, links, label_parts)
    label = collapse(''.join(label_parts))

    if not href or href.startswith('javascript:'):
        parts.extend(label_parts)
        return

    if not label:
        image_sources = {img.get('src') for img in anchor.iter('img')}

        if href not in image_sources:
            alt = next((img.get('alt') for img in anchor.iter('img') if img.get('alt')), '')
            links.add(href, alt or file_name(href))

        return

    # Link lines for images inside the anchor's text follow the anchor's own link line
    nested = links.pop(start)
    number = links.add_numbered(href, label)
    links.lines.extend(nested)
    parts.extend([*label_parts, f'[{number}]'])


def text_lines(parts: list[str]) -> list[str]:
    """
    Join inline parts and split them into text lines at each <br>
    """

    lines = (collapse(line) for line in ''.join(parts).split(LINE_BREAK))

    return [text_line(line) for line in lines if line]


def paragraph(element: lxml.html.HtmlElement, links: Links) -> list[str]:
    """
    Turns a paragraph into text lines, each <br> starting a new one, with its link lines tacked onto the end
    """

    start = len(links.lines)
    parts: list[str] = []
    inline(element, links, parts)

    return text_lines(parts) + links.pop(start)


def heading(element: lxml.html.HtmlElement, links: Links) -> list[str]:
    """
    Turns h1 to h6 into a gemtext heading; h4 to h6 get squashed down to ### as gemtext stops at 3 levels
    """

    start = len(links.lines)
    parts: list[str] = []
    inline(element, links, parts)
    text = collapse(''.join(parts))
    lines = [f'{HEADING_PREFIXES[get_tag(element)]} {text}'] if text else []

    return lines + links.pop(start)


def list_start(element: lxml.html.HtmlElement) -> int:
    """
    Reads an <ol>'s start attribute the way browsers do, so '3abc' gives 3 and 'abc' or '' gives 1
    """

    match = HTML_INTEGER.match(element.get('start') or '')

    return int(match.group(1)) if match else 1


def list_items(element: lxml.html.HtmlElement, links: Links, lines: list[str]) -> None:
    """
    Append '* ' lines for each list item element, flattening nested lists after their parent item
    """

    ordered = element.tag == 'ol'
    number = list_start(element)

    for item in element:
        if not is_node(item) or item.tag != 'li':
            continue

        parts: list[str] = []
        nested: list[lxml.html.HtmlElement] = []

        if item.text:
            parts.append(item.text)

        for child in item:
            if is_node(child) and child.tag in {'ul', 'ol'}:
                nested.append(child)

            else:
                inline_child(child, links, parts)

            if child.tail:
                parts.append(child.tail)

        text = collapse(''.join(parts))

        if text:
            lines.append(f'* {number}. {text}' if ordered else f'* {text}')
        number += 1

        for sublist in nested:
            list_items(sublist, links, lines)


def convert_list(element: lxml.html.HtmlElement, links: Links) -> list[str]:
    """
    Turns an ordered/unordered list into '* ' lines with the list's link lines underneath
    """

    start = len(links.lines)
    lines: list[str] = []
    list_items(element, links, lines)

    return lines + links.pop(start)


def convert_blockquote(element: lxml.html.HtmlElement, links: Links) -> list[str]:
    """
    Prefix every block quoted line with '> ', moving link lines to after the quote

    Gemtext can't hold preformatted text inside a quote, so a preformatted block, nested
    quotes included, ends the quote and keeps its lines as is.
    """

    start = len(links.lines)
    quoted: list[str] = []
    moved: list[str] = []

    for block in convert_blocks(element, links):
        is_preformatted = False
        is_block_start = True

        for line in block:
            is_toggle = line.startswith(PREFORMAT_TOGGLE)

            if is_toggle or is_preformatted:
                is_preformatted = is_preformatted != is_toggle
                quoted.append(line)
                continue

            if line.startswith('=> '):
                moved.append(line)
                continue

            if is_block_start and quoted and quoted[-1].startswith('>'):
                quoted.append('>')

            is_block_start = False
            quoted.append(f'> {line.lstrip()}')

    return quoted + moved + links.pop(start)


def code_language(element: lxml.html.HtmlElement) -> str:
    """
    Return the language from a language-* class for <pre> or <code> tags or Nikola's 'code <lang>' class
    """

    candidates = [element, *element.iter('code')]

    for candidate in candidates:
        for name in get_css_classes(candidate):
            if name.startswith('language-'):
                return name.removeprefix('language-')

    remaining = get_css_classes(element) - CODE_CLASSES_IGNORED

    return remaining.pop() if len(remaining) == 1 else ''


def preformatted_line(line: str) -> str:
    """
    Indents a line inside a preformatted block by one space when it starts with ```, which would end the block
    """

    return f' {line}' if line.startswith(PREFORMAT_TOGGLE) else line


def preformatted(element: lxml.html.HtmlElement, _links: Links) -> list[str]:
    """
    Wraps preformatted text in ``` toggles, keeping the lines "as is" and using the code language as alt text

    _links goes unused; it gives preformatted() the same signature as the other SINGLE_BLOCK_CONVERTERS.
    """

    text = element.text_content().removesuffix('\n')
    language = code_language(element)

    return [f'{PREFORMAT_TOGGLE}{language}', *map(preformatted_line, text.split('\n')), PREFORMAT_TOGGLE]


def cell_text(cell: lxml.html.HtmlElement, links: Links) -> str:
    """
    Collapse a table cell down to one line of text; links will still get their [n] markers
    """

    parts: list[str] = []
    inline(cell, links, parts)

    return collapse(''.join(parts))


def convert_table(element: lxml.html.HtmlElement, links: Links) -> list[str]:
    """
    Render a table as a preformatted block, dropping empty rows and columns
    """

    start = len(links.lines)
    rows: list[list[str]] = []
    header_rows = 0

    for row in element.iter('tr'):
        cells = [cell for cell in row if is_node(cell) and cell.tag in {'td', 'th'}]
        texts = [cell_text(cell, links) for cell in cells]

        if not any(texts):
            continue

        parent = row.getparent()
        is_header = all(cell.tag == 'th' for cell in cells) or (parent is not None and parent.tag == 'thead')

        if is_header and header_rows == len(rows):
            header_rows += 1

        rows.append(texts)

    if not rows:
        return links.pop(start)

    width = max(len(row) for row in rows)
    rows = [row + [''] * (width - len(row)) for row in rows]
    kept = [column for column in range(width) if any(row[column] for row in rows)]
    rows = [[row[column] for column in kept] for row in rows]
    widths = [max(len(row[index]) for row in rows) for index in range(len(kept))]

    lines = [
        preformatted_line(' | '.join(text.ljust(size) for text, size in zip(row, widths, strict=True)).rstrip())
        for row in rows
    ]

    if header_rows:
        lines.insert(header_rows, '-+-'.join('-' * size for size in widths))

    return [f'{PREFORMAT_TOGGLE}Table', *lines, PREFORMAT_TOGGLE, *links.pop(start)]


def convert_figure(element: lxml.html.HtmlElement, links: Links) -> list[list[str]]:
    """
    Turn each image in a <figure> into a link line labelled with the figcaption
    """

    images = [(src, img.get('alt')) for img in element.iter('img') if (src := img.get('src'))]

    if not images:
        return convert_blocks(element, links)

    start = len(links.lines)
    caption = next((collapse(cap.text_content()) for cap in element.iter('figcaption')), '')

    for src, alt in images:
        links.add(src, caption or alt or file_name(src))

    return [links.pop(start)]


def footnote_notes(element: lxml.html.HtmlElement) -> list[lxml.html.HtmlElement]:
    """
    Return the notes of a docutils aside.footnote-list or a Python-Markdown div.footnote
    """

    if element.tag == 'aside':
        return [note for note in element if is_node(note) and 'footnote' in get_css_classes(note)]

    return list(element.iter('li'))


def footnote_list(element: lxml.html.HtmlElement, links: Links) -> list[str]:
    """
    Render each footnote as a '* [^n] text' line
    """

    start = len(links.lines)
    lines: list[str] = []

    for number, note in enumerate(footnote_notes(element), start=1):
        label = str(number)
        parts: list[str] = [note.text or '']

        for child in note:
            if is_node(child) and 'label' in get_css_classes(child):
                label = collapse(child.text_content()).strip('[]') or label

            else:
                inline_child(child, links, parts)
                parts.append(' ')

            if child.tail:
                parts.append(child.tail)

        lines.append(f'* [^{label}] {collapse("".join(parts))}')

    return lines + links.pop(start)


def is_footnote_list(element: lxml.html.HtmlElement) -> bool:
    """
    Is this a footnote list at the bottom of a post, from either Python-Markdown or docutils?
    """

    element_classes = get_css_classes(element)

    return (element.tag == 'div' and 'footnote' in element_classes) or (
        element.tag == 'aside' and 'footnote-list' in element_classes
    )


SINGLE_BLOCK_CONVERTERS: dict[str, Callable[[lxml.html.HtmlElement, Links], list[str]]] = {
    **dict.fromkeys(HEADING_PREFIXES, heading),
    **dict.fromkeys(PARAGRAPH_TAGS, paragraph),
    'ul': convert_list,
    'ol': convert_list,
    'blockquote': convert_blockquote,
    'pre': preformatted,
    'table': convert_table,
}


def convert_block(element: lxml.html.HtmlElement, links: Links) -> list[list[str]]:
    """
    Convert one block-level element into gemtext blocks
    """

    if is_footnote_list(element):
        return [footnote_list(element, links)]

    converter = SINGLE_BLOCK_CONVERTERS.get(get_tag(element))

    if converter is not None:
        return [converter(element, links)]

    if element.tag == 'figure':
        return convert_figure(element, links)

    if element.tag == 'hr':
        return []

    return convert_blocks(element, links)


def convert_blocks(element: lxml.html.HtmlElement, links: Links) -> list[list[str]]:
    """
    Convert an element's children into gemtext blocks; subsequent blocks of inline content become paragraphs
    """

    result: list[list[str]] = []
    parts: list[str] = []
    start = len(links.lines)

    def flush() -> None:
        """
        Wrap the aggregate inline text into a paragraph block and starts a fresh one
        """

        nonlocal parts, start
        lines = text_lines(parts) + links.pop(start)

        if lines:
            result.append(lines)
        parts = []
        start = len(links.lines)

    if element.text:
        parts.append(element.text)

    for child in element:
        if is_node(child) and child.tag in BLOCK_TAGS:
            flush()
            result.extend(convert_block(child, links))
            start = len(links.lines)

        else:
            inline_child(child, links, parts)

        if child.tail:
            parts.append(child.tail)

    flush()

    return result


def normalise(lines: list[str]) -> list[str]:
    """
    Strip trailing whitespace and drop repeated blank lines outside of preformatted blocks
    """

    result: list[str] = []
    is_preformatted = False

    for line in lines:
        if line.startswith(PREFORMAT_TOGGLE):
            is_preformatted = not is_preformatted
            result.append(line)
            continue

        if is_preformatted:
            result.append(line)
            continue

        stripped = line.rstrip()

        if not stripped and (not result or not result[-1]):
            continue

        result.append(stripped)

    while result and not result[-1]:
        result.pop()

    return result


def html_to_gemtext(
    html: str,
    base_url: str | None = None,
    resolve: Callable[[str], str] | None = None,
) -> str:
    """
    Convert a Nikola HTML fragment to gemtext

    Post.text() resolves links against a root-relative permalink, so '/images/x.png' stays
    root-relative; base_url, the post's absolute permalink, turns every link into an absolute URL.
    resolve then gets each absolute URL and returns the URL to write in the link line.
    """

    if not html.strip():
        return ''

    root = lxml.html.fragment_fromstring(html, create_parent='div')

    if base_url:
        root.make_links_absolute(base_url)

    lines: list[str] = []

    for converted in convert_blocks(root, Links(resolve=resolve)):
        if lines:
            lines.append('')

        lines.extend(converted)

    normalised = normalise(lines)

    return '\n'.join(normalised) + '\n' if normalised else ''


def choice(name: str, value: object, accepted: Sequence[str]) -> str:
    """
    Checks a setting holds one of the accepted values and returns it
    """

    if value not in accepted:
        raise InvalidSettingError(name, value, accepted)

    return cast('str', value)


def sections(blocks: Sequence[Sequence[str]]) -> list[str]:
    """
    Joins the non-empty blocks of lines with a blank line between each
    """

    lines: list[str] = []

    for block in blocks:
        if block:
            lines.extend(['', *block] if lines else block)

    return lines


def matches_glob(path: str, pattern: str) -> bool:
    """
    Does a whole path match the glob pattern?
    """

    source = PurePath(path)
    glob = PurePath(pattern)

    return len(source.parts) == len(glob.parts) and source.match(pattern)


def is_renderable(
    post: Post,
    lang: str,
    *,
    show_untranslated: bool,
    include_pages: bool,
    exclude: Sequence[str] = (),
) -> bool:
    """
    Does a post have gemtext output for the specific language?

    Posts whose source path matches a glob in exclude are skipped. The globs use the
    POSTS and PAGES syntax, relative to the site directory, e.g. 'microsite/*.html'.

    - Pages are skipped if include_pages is False.
    - Drafts, posts scheduled for later publication and posts with password metadata are skipped.
    - Untranslated posts are skipped unless show_untranslated is True.
    """

    if any(matches_glob(post.source_path, pattern) for pattern in exclude):
        return False

    if not include_pages and not post.is_post:
        return False

    if post.is_draft or post.publish_later or post.meta('password'):
        return False

    return show_untranslated or post.is_translation_available(lang)


def gemtext_path(html_path: str) -> str:
    """
    Swaps an output-relative HTML path's extension for .gmi
    """

    return str(PurePosixPath(html_path).with_suffix('.gmi'))


def relative_link(target: str, current: str) -> str:
    """
    Works out the percent-encoded link from the capsule document at current to the capsule path target
    """

    return encode_path(posixpath.relpath(target, posixpath.dirname(current) or '.'))


def output_path(url: str, site_url: str, index_file: str) -> str | None:
    """
    Turns an absolute URL under site_url into an output-relative path

    Queries and fragments are dropped and a trailing / gets the index file name, so
    'https://example.org/2024/post/#top' comes back as '2024/post/index.html'. Nikola adds a
    trailing / to BASE_URL but leaves SITE_URL as is, so one is added here; without it
    'https://example.org' would also match 'https://example.org.evil.com/'.
    """

    prefix = site_url if site_url.endswith('/') else f'{site_url}/'

    if not url.startswith(prefix):
        return None

    path = unquote(urlsplit(url.removeprefix(prefix)).path)

    return path + index_file if not path or path.endswith('/') else path


def resolve_link(url: str, capsule: CapsuleComponents, current: str) -> str:
    """
    Points a link at the capsule document or copied file for its URL, relative to current

    URLs outside the site, and site URLs with nothing in the capsule, are left as is
    """

    path = output_path(url, capsule.site_url, capsule.index_file)

    if path is None:
        return url

    if path in capsule.documents:
        return relative_link(gemtext_path(path), current)

    if path in capsule.copied:
        return relative_link(path, current)

    return url


def translated(value: object, lang: str) -> str:
    """
    Picks the language's value out of a per-language dict setting
    """

    if isinstance(value, dict):
        return str(cast('dict[str, object]', value).get(lang) or '')

    return str(value or '')


def build_document(title: str, body: str, capsule: CapsuleComponents) -> str:
    """
    Builds a document from the header, the title as a heading, the body and the footer

    The header goes before or after the title as capsule.header_position sets.
    """

    heading = f'# {title}'
    header = capsule.header.strip('\n')
    top = [heading, header] if capsule.header_position == 'after' else [header, heading]
    sections = [*top, body.strip('\n'), capsule.footer.strip('\n')]

    return '\n\n'.join(section for section in sections if section) + '\n'


def listing(entries: Sequence[Entry], current: str) -> list[str]:
    """
    Lists posts as '=> path YYYY-MM-DD Title' lines, the format Gemini clients subscribe to
    """

    return [link_line(relative_link(entry.path, current), f'{entry.date} {entry.title}') for entry in entries]


def write_gemtext(post: Post, lang: str, target: str, current: str, capsule: CapsuleComponents) -> None:
    """
    Write the post's title and its compiled HTML fragment, converted to gemtext, to the target
    """

    title = collapse(cast('str', post.title(lang)))
    html = cast('str', post.text(lang, show_read_more_link=False))
    body = html_to_gemtext(
        html,
        cast('str', post.permalink(lang, absolute=True)),
        lambda url: resolve_link(url, capsule, current),
    )
    write_text(target, build_document(title, body, capsule))


def write_text(target: str, text: str) -> None:
    """
    Writes text to target, creating missing path elements
    """

    path = Path(target)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')


def folder_files(folders: dict[str, str]) -> list[str]:
    """
    Lists the output relative paths that Nikola copies FILES_FOLDERS or IMAGE_FOLDERS into
    """

    paths: list[str] = []

    for source, destination in folders.items():
        for root, _dirs, files in os.walk(source):
            relative_root = os.path.relpath(root, source)
            paths.extend(
                posixpath.normpath(posixpath.join(destination, *Path(relative_root).parts, name)) for name in files
            )

    return sorted(paths)


def build_entry(post: Post, lang: str) -> Entry:
    """
    Makes a listing and feed entry for a post
    """

    return Entry(
        path=gemtext_path(cast('str', post.destination_path(lang, sep='/'))),
        date=post.date.strftime('%Y-%m-%d'),
        title=collapse(cast('str', post.title(lang))),
        published=post.date.isoformat(),
        updated=post.updated.isoformat(),
    )


def capsule_url(site_url: str) -> str:
    """
    Swaps SITE_URL's scheme for gemini and drops its port, giving the default GEMINI_SITE_URL
    """

    parts = urlsplit(site_url)

    return urlunsplit(('gemini', parts.hostname or '', parts.path or '/', '', ''))


def absolute_url(path: str, base_url: str) -> str:
    """
    Turns an output-relative capsule path into a percent-encoded URL under base_url
    """

    return encode_url(base_url.rstrip('/')) + '/' + encode_path(path)


def atom_feed(feed: FeedElement, entries: Sequence[Entry], base_url: str) -> str:
    """
    Writes an Atom feed whose entries link to their gemtext documents under base_url
    """

    atom = ElementMaker(namespace=ATOM_NAMESPACE, nsmap={None: ATOM_NAMESPACE})
    items = [
        atom.entry(
            atom.id(url),
            atom.title(item.title),
            atom.updated(item.updated),
            atom.published(item.published),
            atom.link(href=url),
        )
        for item in entries
        for url in [absolute_url(item.path, base_url)]
    ]
    subtitle = [atom.subtitle(feed.subtitle)] if feed.subtitle else []
    root = atom.feed(
        atom.id(feed.url),
        atom.title(feed.title),
        *subtitle,
        atom.updated(feed.updated),
        atom.author(atom.name(feed.author)),
        atom.link(href=feed.url, rel='self'),
        atom.link(href=feed.home),
        *items,
    )

    return '<?xml version="1.0" encoding="utf-8"?>\n' + lxml.etree.tostring(root, encoding='unicode', pretty_print=True)


def message(site: Nikola, key: str, lang: str) -> str:
    """
    Looks up the theme's translation of a Nikola message, such as 'Archive' or 'Tags'
    """

    return str(site.MESSAGES(key, lang))


def root_index(site: Nikola, lang: str, index_file: str) -> str:
    """
    Works out the gemtext path of a language's capsule index, e.g. 'index.gmi' or 'fr/index.gmi'
    """

    return gemtext_path(posixpath.normpath(posixpath.join(site.path('root', None, lang), index_file)))


def feed_path(root: str) -> str:
    """
    Puts a language's Atom feed next to its capsule index
    """

    return posixpath.join(posixpath.dirname(root), FEED_FILE)


def build_index(
    site: Nikola, lang: str, documents: Sequence[Post], kw: dict[str, Any], roots: dict[str, str]
) -> dict[str, tuple[str, list[str]]]:
    """
    Builds the capsule's index, archive and tag pages as {gemtext path: (title, body lines)}

    Each page sits at the gemtext twin of the HTML page Nikola builds for it, so links to the
    HTML page can be rewritten to it. roots maps every language to its capsule index, which the
    index page links to when there's more than one. documents holds the language's posts and
    pages; the pages are listed by title on the index page when GEMINI_INDEX_PAGES is set, above
    the posts or below the archive, tag and feed links as GEMINI_INDEX_PAGES_POSITION sets.
    """

    root = roots[lang]
    posts = [document for document in documents if document.is_post]
    site_pages = sorted(
        (build_entry(document, lang) for document in documents if not document.is_post and kw['gemini_index_pages']),
        key=lambda item: item.title.casefold(),
    )
    archive_index = gemtext_path(site.path('archive', None, lang))
    tag_index = gemtext_path(site.path('tag_index', None, lang))

    years: dict[int, list[Post]] = {}
    tags: dict[str, list[Post]] = {}

    for post in posts:
        years.setdefault(post.date.year, []).append(post)

        for tag in post.tags_for_language(lang):
            if tag not in kw['hidden_tags']:
                tags.setdefault(tag, []).append(post)

    limit = kw['gemini_index_limit']
    entries = [build_entry(post, lang) for post in posts[:limit]]
    feed = [link_line(relative_link(feed_path(root), root), message(site, 'Atom feed', lang))] if posts else []
    languages = [
        link_line(relative_link(path, root), message(site, 'LANGUAGE', other))
        for other, path in roots.items()
        if other != lang
    ]
    navigation = [
        link_line(relative_link(archive_index, root), message(site, 'Archive', lang)),
        link_line(relative_link(tag_index, root), message(site, 'Tags', lang)),
        *feed,
    ]
    posts_listing = listing(entries, root)
    page_links = [link_line(relative_link(item.path, root), item.title) for item in site_pages]
    pages: dict[str, tuple[str, list[str]]] = {
        root: (
            kw['blog_title'][lang],
            sections(
                [page_links, posts_listing, navigation, languages]
                if kw['gemini_index_pages_position'] == 'top'
                else [posts_listing, navigation, page_links, languages]
            ),
        ),
    }

    year_paths = {year: gemtext_path(site.path('archive', str(year), lang)) for year in years}
    pages[archive_index] = (
        message(site, 'Archive', lang),
        [
            link_line(relative_link(path, archive_index), f'{year} ({len(years[year])})')
            for year, path in sorted(year_paths.items(), reverse=True)
        ],
    )
    pages.update(
        {
            path: (
                message(site, 'Posts for year %s', lang) % year,
                listing([build_entry(post, lang) for post in years[year]], path),
            )
            for year, path in year_paths.items()
        }
    )

    tag_paths = {tag: gemtext_path(site.path('tag', tag, lang)) for tag in tags}
    pages[tag_index] = (
        message(site, 'Tags', lang),
        [
            link_line(relative_link(path, tag_index), f'{tag} ({len(tags[tag])})')
            for tag, path in sorted(tag_paths.items(), key=lambda item: item[0].casefold())
        ],
    )
    pages.update(
        {
            path: (
                message(site, 'Posts about %s', lang) % tag,
                listing([build_entry(post, lang) for post in tags[tag]], path),
            )
            for tag, path in tag_paths.items()
        }
    )

    return pages


def build_feed(lang: str, posts: Sequence[Post], root: str, kw: dict[str, Any]) -> str:
    """
    Builds a language's Atom feed from its newest FEED_LENGTH posts
    """

    recent = posts[: kw['feed_length']]
    base_url = kw['gemini_site_url']

    return atom_feed(
        FeedElement(
            title=kw['blog_title'][lang],
            subtitle=kw['blog_description'][lang],
            author=kw['blog_author'][lang],
            url=absolute_url(feed_path(root), base_url),
            home=absolute_url(root, base_url),
            updated=max(post.updated for post in recent).isoformat(),
        ),
        [build_entry(post, lang) for post in recent],
        base_url,
    )


def build_lang_components(site: Nikola, lang: str, roots: dict[str, str], kw: dict[str, Any]) -> LanguageComponents:
    """
    Picks out a language's renderable posts and pages and builds its index pages and feed
    """

    posts = [
        post
        for post in site.timeline
        if is_renderable(
            post,
            lang,
            show_untranslated=kw['show_untranslated_posts'],
            include_pages=kw['gemini_include_pages'],
            exclude=kw['gemini_exclude'],
        )
    ]
    blog_posts = [post for post in posts if post.is_post]
    indexes = build_index(site, lang, posts, kw, roots)
    index_suffix = PurePosixPath(kw['index_file']).suffix
    documents = frozenset(
        [
            *(cast('str', post.destination_path(lang, sep='/')) for post in posts),
            *(str(PurePosixPath(path).with_suffix(index_suffix)) for path in indexes),
        ]
    )
    feed = (feed_path(roots[lang]), build_feed(lang, blog_posts, roots[lang], kw)) if blog_posts else None

    return LanguageComponents(posts=posts, indexes=indexes, documents=documents, feed=feed)


class RenderGemini(LateTask):
    """
    Render posts and pages as gemtext
    """

    name = 'render_gemini'

    def gen_tasks(self) -> Iterator[dict[str, Any]]:  # type: ignore[override]
        """
        Yield one doit task per post, page, capsule index, feed and copied file
        """

        site = self.site
        if site is None:
            raise SiteNotSetError(self.name)

        config = site.config
        translations = config['TRANSLATIONS']
        kw = {
            'translations': translations,
            'show_untranslated_posts': config['SHOW_UNTRANSLATED_POSTS'],
            'site_url': config['SITE_URL'],
            'index_file': config['INDEX_FILE'],
            'output_folder': config['OUTPUT_FOLDER'],
            'hidden_tags': sorted(config.get('HIDDEN_TAGS', [])),
            'feed_length': config['FEED_LENGTH'],
            'blog_title': {lang: collapse(config['BLOG_TITLE'](lang)) for lang in translations},
            'blog_description': {lang: collapse(config['BLOG_DESCRIPTION'](lang)) for lang in translations},
            'blog_author': {lang: collapse(config['BLOG_AUTHOR'](lang)) for lang in translations},
            'gemini_site_url': config.get('GEMINI_SITE_URL') or capsule_url(config['SITE_URL']),
            'gemini_output_folder': config.get('GEMINI_OUTPUT_FOLDER', DEFAULT_OUTPUT_FOLDER),
            'gemini_include_pages': config.get('GEMINI_INCLUDE_PAGES', True),
            'gemini_exclude': tuple(config.get('GEMINI_EXCLUDE', ())),
            'gemini_copy_files': config.get('GEMINI_COPY_FILES', False),
            'gemini_index_limit': config.get('GEMINI_INDEX_LIMIT'),
            'gemini_index_pages': config.get('GEMINI_INDEX_PAGES', True),
            'gemini_index_pages_position': choice(
                'GEMINI_INDEX_PAGES_POSITION', config.get('GEMINI_INDEX_PAGES_POSITION', 'top'), INDEX_PAGES_POSITIONS
            ),
            'gemini_header': config.get('GEMINI_HEADER', ''),
            'gemini_header_position': choice(
                'GEMINI_HEADER_POSITION', config.get('GEMINI_HEADER_POSITION', 'before'), HEADER_POSITIONS
            ),
            'gemini_footer': config.get('GEMINI_FOOTER', ''),
            # Rebuild every document when the converter itself changes
            'converter': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        }

        site.scan_posts()
        yield self.group_task()

        copied = (
            frozenset(folder_files({**config['FILES_FOLDERS'], **config['IMAGE_FOLDERS']}))
            if kw['gemini_copy_files']
            else frozenset[str]()
        )
        yield from self.copy_tasks(sorted(copied), kw)

        roots = {lang: root_index(site, lang, kw['index_file']) for lang in translations}
        languages = {lang: build_lang_components(site, lang, roots, kw) for lang in translations}
        # Links between languages resolve too, so every language shares one set of documents
        documents = frozenset[str]().union(*(language.documents for language in languages.values()))
        # A new or removed document or copied file changes how links in every document are rewritten
        capsule_digest = hashlib.sha256('\n'.join(sorted(documents | copied)).encode()).hexdigest()

        for lang, language in languages.items():
            capsule = CapsuleComponents(
                site_url=kw['site_url'],
                index_file=kw['index_file'],
                documents=documents,
                copied=copied,
                header=translated(kw['gemini_header'], lang),
                header_position=kw['gemini_header_position'],
                footer=translated(kw['gemini_footer'], lang),
            )
            yield from self.language_tasks(lang, language, capsule, {**kw, 'capsule': capsule_digest})

    def copy_tasks(self, copied: Sequence[str], kw: dict[str, Any]) -> Iterator[dict[str, Any]]:
        """
        Yields a task per file copied from the HTML output into the capsule
        """

        for path in copied:
            source = str(Path(kw['output_folder']) / path)
            target = str(Path(kw['gemini_output_folder']) / path)

            yield {
                'basename': self.name,
                'name': target,
                'file_dep': [source],
                'targets': [target],
                'actions': [(utils.copy_file, (source, target))],
                'clean': True,
            }

    def text_task(self, target: str, text: str) -> dict[str, Any]:
        """
        Makes a task writing precomputed text, rerun only when the text changes
        """

        return {
            'basename': self.name,
            'name': target,
            'targets': [target],
            'actions': [(write_text, (target, text))],
            'uptodate': [utils.config_changed({'text': text}, 'render_gemini')],
            'clean': True,
        }

    def language_tasks(
        self, lang: str, language: LanguageComponents, capsule: CapsuleComponents, kw: dict[str, Any]
    ) -> Iterator[dict[str, Any]]:
        """
        Yields the document, index and feed tasks for one language
        """

        output = Path(kw['gemini_output_folder'])

        for post in language.posts:
            current = gemtext_path(cast('str', post.destination_path(lang, sep='/')))
            target = str(output / current)
            fragment_deps = [dep for dep in post.fragment_deps(lang) if not dep.startswith(MAGIC_PREFIX)]

            yield {
                'basename': self.name,
                'name': target,
                'file_dep': [*fragment_deps, post.translated_base_path(lang)],
                'targets': [target],
                'actions': [(write_gemtext, (post, lang, target, current, capsule))],
                'uptodate': [utils.config_changed(kw, 'render_gemini')],
                'clean': True,
            }

        for current, (title, lines) in language.indexes.items():
            yield self.text_task(str(output / current), build_document(title, '\n'.join(lines), capsule))

        if language.feed is not None:
            path, text = language.feed
            yield self.text_task(str(output / path), text)
