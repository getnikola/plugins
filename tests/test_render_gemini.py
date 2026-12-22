from __future__ import annotations

import sys
import weakref
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, cast
from urllib.parse import unquote, urlsplit

import blinker
import lxml.etree
import pytest
from nikola.__main__ import main as nikola_main
from nikola.plugin_categories import CATEGORIES, BasePlugin

from v8.render_gemini.render_gemini import (
    ATOM_NAMESPACE,
    CapsuleComponents,
    Entry,
    FeedElement,
    InvalidSettingError,
    RenderGemini,
    atom_feed,
    build_document,
    capsule_url,
    choice,
    html_to_gemtext,
    is_renderable,
    link_line,
    listing,
    matches_glob,
    output_path,
    resolve_link,
    sections,
    translated,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

    from nikola.post import Post

DATA_DIR = Path(__file__).parent / 'data' / 'render_gemini'
FIXTURES = sorted(path.stem for path in DATA_DIR.glob('*.html'))


@dataclass(frozen=True)
class SpoofedPost:
    """
    Spoofed sort of but not quite nikola.post.Post; only represents what is_renderable expected
    """

    source_path: str = 'posts/example.md'
    is_post: bool = True
    is_draft: bool = False
    publish_later: bool = False
    has_password: bool = False
    translated_to: frozenset[str] = frozenset({'en'})

    def meta(self, key: str) -> str:
        """
        Hands back a value for 'password' when has_password is set, as Post.meta() would
        """

        return 'set' if key == 'password' and self.has_password else ''

    def is_translation_available(self, lang: str) -> bool:
        """
        Checks lang against translated_to, as Post.is_translation_available() would
        """

        return lang in self.translated_to


@pytest.fixture(autouse=True)
def disconnect_signals() -> Iterator[None]:
    """
    Disconnects every blinker receiver after each test

    Each in-process Nikola build connects its plugins' bound methods to blinker's global signals through
    weakref.WeakMethod. When the garbage collector frees a plugin and its WeakMethod in the same pass,
    WeakMethod's callback reads a dead reference and raises AttributeError, which pytest reports as
    PytestUnraisableExceptionWarning. Disconnecting while the plugins are still alive frees each WeakMethod
    first, so its callback never runs.
    """

    yield

    for named_signal in blinker.default_namespace.values():
        for receiver in list(named_signal.receivers.values()):
            target = receiver() if isinstance(receiver, weakref.ref) else receiver
            if target is not None:
                named_signal.disconnect(target)


def test_single_plugin_class() -> None:
    """
    A module with more than one BasePlugin subclass (but not CATEGORIES) is skipped
    by Nikola's loader
    """

    category_types = set(CATEGORIES.values())
    plugin_classes = [
        value
        for value in vars(sys.modules[RenderGemini.__module__]).values()
        if isinstance(value, type) and issubclass(value, BasePlugin) and value not in category_types
    ]

    assert plugin_classes == [RenderGemini]


def check_post(
    post: SpoofedPost,
    *,
    exclude: tuple[str, ...] = (),
    include_pages: bool = True,
    show_untranslated: bool = False,
) -> bool:
    """
    Set up and call is_renderable for English
    """

    return is_renderable(
        cast('Post', post),
        'en',
        show_untranslated=show_untranslated,
        include_pages=include_pages,
        exclude=exclude,
    )


def test_renders_published_post() -> None:
    """
    An ordinary published post in the default language gets gemtext
    """

    assert check_post(SpoofedPost())


def test_skips_excluded_source() -> None:
    """
    A source matching a GEMINI_EXCLUDE glob is skipped
    """

    assert not check_post(
        SpoofedPost(source_path='microsite/microsite.html', is_post=False),
        exclude=('microsite/*.html',),
    )


def test_renders_nonexcluded_source() -> None:
    """
    A source outside the GEMINI_EXCLUDE globs still gets rendered
    """

    assert check_post(
        SpoofedPost(source_path='pages/about.md', is_post=False),
        exclude=('microsite/*.html',),
    )


def test_skips_excluded_pages() -> None:
    """
    Pages are skipped when GEMINI_INCLUDE_PAGES is False
    """

    assert not check_post(SpoofedPost(source_path='pages/about.md', is_post=False), include_pages=False)


def test_skips_draft() -> None:
    """
    Drafts are skipped, as Nikola keeps them off the live site too
    """

    assert not check_post(SpoofedPost(is_draft=True))


def test_skips_scheduled_post() -> None:
    """
    Posts dated in the future are held back until they're published
    """

    assert not check_post(SpoofedPost(publish_later=True))


def test_skips_password_post() -> None:
    """
    Password-protected posts are skipped, as a capsule has no way to protect them
    """

    assert not check_post(SpoofedPost(has_password=True))


def test_skips_untranslated_post() -> None:
    """
    A post with no translation for the language is skipped by default
    """

    assert not check_post(SpoofedPost(translated_to=frozenset({'fr'})))


def test_renders_untranslated_post() -> None:
    """
    SHOW_UNTRANSLATED_POSTS brings untranslated posts back in
    """

    assert check_post(SpoofedPost(translated_to=frozenset({'fr'})), show_untranslated=True)


def test_path_glob() -> None:
    """
    A glob has to match the whole source path, anchored at both ends
    """

    assert matches_glob('microsite/microsite.html', 'microsite/*.html')
    assert not matches_glob('posts/microsite/microsite.html', 'microsite/*.html')


def test_single_dir_glob() -> None:
    """
    A * in a glob stays within one directory, like the globs in Nikola's POSTS and PAGES
    """

    assert not matches_glob('microsite/sub/page.html', 'microsite/*.html')


@pytest.mark.parametrize('name', FIXTURES)
def test_file_path_conversion(name: str) -> None:
    """
    Each data/render_gemini/<name>.html converts to the matching <name>.gmi
    """

    html = (DATA_DIR / f'{name}.html').read_text(encoding='utf-8')
    expected = (DATA_DIR / f'{name}.gmi').read_text(encoding='utf-8')
    assert html_to_gemtext(html) == expected


def test_empty_fragment() -> None:
    """
    A fragment of nothing but whitespace converts to an empty string
    """

    assert html_to_gemtext('  \n') == ''


def test_rel_to_abs_urls() -> None:
    """
    Given a base URL, root-relative and relative links come out as absolute URLs
    """

    html = '<p><a href="/2024/01/01/post/">post</a> <img src="../images/x.png" alt="x"></p>'
    assert html_to_gemtext(html, 'https://example.org/2024/02/02/this/') == (
        'post[1]\n=> https://example.org/2024/01/01/post/ [1] post\n=> https://example.org/2024/02/02/images/x.png x\n'
    )


SITE_URL = 'https://example.org/'
CAPSULE = CapsuleComponents(
    site_url=SITE_URL,
    index_file='index.html',
    documents=frozenset({'index.html', '2024/01/02/first/index.html', 'tags/alpha/index.html'}),
    copied=frozenset({'files/notes.txt'}),
)


def test_output_path_has_index() -> None:
    """
    Directory URLs get the index file name, and queries and fragments are dropped
    """

    assert output_path('https://example.org/2024/01/02/first/?q=1#top', SITE_URL, 'index.html') == (
        '2024/01/02/first/index.html'
    )
    assert output_path(SITE_URL, SITE_URL, 'index.html') == 'index.html'


def test_output_path_decodes_escapes() -> None:
    """
    Percent escapes are decoded, to match the file names Nikola writes
    """

    assert output_path('https://example.org/images/a%20b.png', SITE_URL, 'index.html') == 'images/a b.png'


def test_empty_output_path() -> None:
    """
    A URL on another site has no output path
    """

    assert output_path('https://example.com/x/', SITE_URL, 'index.html') is None


def test_output_path_without_trailing_slash() -> None:
    """
    A SITE_URL without a trailing / matches only URLs on its own host and path
    """

    assert output_path('https://example.org/2024/post/', 'https://example.org', 'index.html') == (
        '2024/post/index.html'
    )
    assert output_path('https://example.org.evil.com/x/', 'https://example.org', 'index.html') is None
    assert output_path('https://example.organic/x/', 'https://example.org', 'index.html') is None
    assert output_path('https://example.org/blogroll/', 'https://example.org/blog', 'index.html') is None


def test_link_to_doc() -> None:
    """
    A link to a post becomes a relative link to its gemtext twin
    """

    assert resolve_link('https://example.org/2024/01/02/first/', CAPSULE, '2024/02/03/second/index.gmi') == (
        '../../../01/02/first/index.gmi'
    )


def test_link_to_idx() -> None:
    """
    Links to the site root and to a tag page become links to the capsule's own pages
    """

    assert resolve_link(SITE_URL, CAPSULE, 'tags/alpha/index.gmi') == '../../index.gmi'
    assert resolve_link('https://example.org/tags/alpha/', CAPSULE, 'index.gmi') == 'tags/alpha/index.gmi'


def test_link_to_copied_file() -> None:
    """
    A link to a file copied into the capsule points at the copy
    """

    assert resolve_link('https://example.org/files/notes.txt', CAPSULE, 'index.gmi') == 'files/notes.txt'


def test_non_capsule_link() -> None:
    """
    Links off the site, and site links with nothing in the capsule, keep their URL
    """

    assert resolve_link('https://example.com/', CAPSULE, 'index.gmi') == 'https://example.com/'
    assert resolve_link('https://example.org/images/x.png', CAPSULE, 'index.gmi') == (
        'https://example.org/images/x.png'
    )


def test_rewritten_links() -> None:
    """
    The resolver given to html_to_gemtext rewrites the URLs in link lines
    """

    html = '<p><a href="/2024/01/02/first/">first</a></p>'
    gemtext = html_to_gemtext(
        html, 'https://example.org/2024/02/03/second/', lambda url: resolve_link(url, CAPSULE, 'index.gmi')
    )
    assert gemtext == 'first[1]\n=> 2024/01/02/first/index.gmi [1] first\n'


def test_rewritten_figures() -> None:
    """
    Images in a figure point at their copies in the capsule
    """

    html = '<figure><img src="/files/notes.txt"><figcaption>Notes</figcaption></figure>'
    gemtext = html_to_gemtext(
        html, 'https://example.org/2024/02/03/second/', lambda url: resolve_link(url, CAPSULE, 'index.gmi')
    )
    assert gemtext == '=> files/notes.txt Notes\n'


def test_link_line_encodes_stray_percent() -> None:
    """
    A '%' that doesn't start a %XX escape becomes %25; existing escapes are kept
    """

    assert link_line('https://example.org/100%_done.png', '') == '=> https://example.org/100%25_done.png'
    assert link_line('https://example.org/a%20b%2', '') == '=> https://example.org/a%20b%252'


def test_link_has_fragment_query() -> None:
    """
    '#' and '?' in an external URL keep their meaning
    """

    assert link_line('https://example.com/a?b=1#c', 'x') == '=> https://example.com/a?b=1#c x'


def test_link_has_capsule_path() -> None:
    """
    '#', '?', '%' and spaces in a capsule file name are percent-encoded
    """

    capsule = CapsuleComponents(
        site_url=SITE_URL, index_file='index.html', copied=frozenset({'files/C# notes?100%.txt'})
    )
    link = resolve_link('https://example.org/files/C%23%20notes%3F100%25.txt', capsule, 'index.gmi')
    assert link == 'files/C%23%20notes%3F100%25.txt'
    assert link_line(link, 'notes') == '=> files/C%23%20notes%3F100%25.txt notes'


def test_listing_has_capsule_path() -> None:
    """
    Listing lines percent-encode '#' in a post's path
    """

    entry = Entry(path='tags/c#/index.gmi', date='2024-01-02', title='C#')
    assert listing([entry], 'index.gmi') == ['=> tags/c%23/index.gmi 2024-01-02 C#']


@pytest.mark.parametrize(
    ('start', 'first'),
    [('3', '3'), (' 3 ', '3'), ('3abc', '3'), ('-2', '-2'), ('+4', '4'), ('abc', '1'), ('', '1')],
)
def test_ordered_list_start(start: str, first: str) -> None:
    """
    An <ol> start attribute is read the way browsers read it, falling back to 1
    """

    assert html_to_gemtext(f'<ol start="{start}"><li>a</li><li>b</li></ol>').startswith(f'* {first}. a\n')


def test_translated() -> None:
    """
    A per-language dict gives the language's value; a plain string applies to every language
    """

    assert translated({'en': 'Hello', 'fr': 'Bonjour'}, 'fr') == 'Bonjour'
    assert translated({'en': 'Hello'}, 'fr') == ''
    assert translated('Hello', 'fr') == 'Hello'
    assert translated(None, 'en') == ''


def test_assemble() -> None:
    """
    The header goes before the title heading by default or after it, and the footer follows the body
    """

    capsule = CapsuleComponents(site_url=SITE_URL, index_file='index.html', header='Header\n', footer='Footer')
    assert build_document('Title', 'Body\n', capsule) == 'Header\n\n# Title\n\nBody\n\nFooter\n'
    after = CapsuleComponents(
        site_url=SITE_URL, index_file='index.html', header='Header\n', header_position='after', footer='Footer'
    )
    assert build_document('Title', 'Body\n', after) == '# Title\n\nHeader\n\nBody\n\nFooter\n'
    assert build_document('Title', '', CAPSULE) == '# Title\n'


def test_listing() -> None:
    """
    Listing lines use the Gemini subscription format, relative to the listing's own path
    """

    entries = [Entry(path='2024/01/02/first/index.gmi', date='2024-01-02', title='First')]
    assert listing(entries, 'tags/alpha/index.gmi') == ['=> ../../2024/01/02/first/index.gmi 2024-01-02 First']


PLUGIN_DIR = Path(cast('str', sys.modules[RenderGemini.__module__].__file__)).parent
CONF = """
BLOG_AUTHOR = 'Author'
BLOG_TITLE = 'Test Capsule'
SITE_URL = 'https://example.org/'
BLOG_EMAIL = 'author@example.org'
BLOG_DESCRIPTION = 'A test site'
DEFAULT_LANG = 'en'
TRANSLATIONS = %(translations)r
POSTS = (('posts/*.html', '', 'post.tmpl'),)
PAGES = (('pages/*.html', 'pages', 'page.tmpl'),)
THEME = 'bootblog4'
TIMEZONE = 'UTC'
PRETTY_URLS = True
EXTRA_PLUGINS_DIRS = [%(plugin_dir)r]
GEMINI_COPY_FILES = %(copy_files)r
GEMINI_FOOTER = 'Served over Gemini'
"""
SOURCES = {
    'posts/first.html': """<!--
.. title: First Post
.. slug: first
.. date: 2024-01-02 10:00:00 UTC
.. tags: alpha, beta
-->
<p>Read the <a href="/notes.txt">notes</a> and the <a href="/pages/about/">about page</a>.</p>
""",
    'posts/second.html': """<!--
.. title: Second Post
.. slug: second
.. date: 2024-02-03 10:00:00 UTC
.. tags: alpha
-->
<p>Follows on from the <a href="/first/">first post</a>; see <a href="/categories/alpha/">alpha</a>.</p>
""",
    'pages/about.html': """<!--
.. title: About
.. slug: about
-->
<p>Back to the <a href="/">home page</a>.</p>
""",
    'files/notes.txt': 'Some notes\n',
}
FRENCH_SOURCE = """<!--
.. title: Premier article
.. slug: first
.. date: 2024-01-02 10:00:00 UTC
.. tags: alpha
-->
<p>Voir le <a href="/second/">deuxième article</a>.</p>
"""


def build_site(
    site: Path, *, copy_files: bool, translations: dict[str, str] | None = None, extra_conf: str = ''
) -> Path:
    """
    Builds a two-post Nikola site in site with the plugin loaded, returning the capsule folder

    Any language besides English gets a French translation of the first post; extra_conf is
    appended to conf.py.
    """

    conf = CONF % {
        'plugin_dir': str(PLUGIN_DIR),
        'copy_files': copy_files,
        'translations': translations or {'en': ''},
    }
    (site / 'conf.py').write_text(conf + extra_conf, encoding='utf-8')
    sources = SOURCES if translations is None else {**SOURCES, 'posts/first.fr.html': FRENCH_SOURCE}

    for name, text in sources.items():
        path = site / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')

    assert nikola_main(['build']) == 0

    return site / 'gemini'


def capsule_links(capsule: Path) -> list[tuple[Path, str]]:
    """
    Gathers every link line in the capsule as (document, URL)
    """

    links: list[tuple[Path, str]] = []

    for path in sorted(capsule.rglob('*.gmi')):
        is_preformatted = False

        for line in path.read_text(encoding='utf-8').splitlines():
            if line.startswith('```'):
                is_preformatted = not is_preformatted
            elif not is_preformatted and line.startswith('=>'):
                links.append((path, line[2:].split()[0]))

    return links


def test_build(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """
    A real build writes the capsule's pages, and every relative link in it leads to a file
    """

    monkeypatch.chdir(tmp_path)
    capsule = build_site(tmp_path, copy_files=True)

    index = (capsule / 'index.gmi').read_text(encoding='utf-8')
    assert index.startswith('# Test Capsule\n\n=> pages/about/index.gmi About\n\n=> second/index.gmi 2024-02-03')
    assert index.index('2024-02-03 Second Post') < index.index('2024-01-02 First Post')
    assert index.endswith('Served over Gemini\n')
    assert '=> ../first/index.gmi [1] first post' in (capsule / 'second/index.gmi').read_text(encoding='utf-8')
    assert (capsule / 'categories/alpha/index.gmi').is_file()
    assert (capsule / '2024/index.gmi').is_file()
    assert (capsule / 'notes.txt').read_text(encoding='utf-8') == 'Some notes\n'
    assert '=> atom.xml Atom feed' in index

    feed = lxml.etree.parse(str(capsule / 'atom.xml'))
    links = feed.xpath('//atom:entry/atom:link/@href', namespaces={'atom': ATOM_NAMESPACE})
    assert links == ['gemini://example.org/second/index.gmi', 'gemini://example.org/first/index.gmi']

    relative = [(path, url) for path, url in capsule_links(capsule) if not urlsplit(url).scheme]
    assert relative
    assert [(path, url) for path, url in relative if not (path.parent / unquote(url)).is_file()] == []


def test_build_no_copied_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """
    With GEMINI_COPY_FILES off, links to site files keep their https URL
    """

    monkeypatch.chdir(tmp_path)
    capsule = build_site(tmp_path, copy_files=False)

    assert not (capsule / 'notes.txt').exists()
    assert '=> https://example.org/notes.txt [1] notes' in (capsule / 'first/index.gmi').read_text(encoding='utf-8')


def test_build_translated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """
    A second language gets its own documents, index pages and feed, with the theme's labels
    """

    monkeypatch.chdir(tmp_path)
    capsule = build_site(tmp_path, copy_files=False, translations={'en': '', 'fr': './fr'})

    index = (capsule / 'fr/index.gmi').read_text(encoding='utf-8')
    assert '=> archive.gmi Archives' in index
    assert '=> ../index.gmi English' in index
    assert '=> fr/index.gmi Français' in (capsule / 'index.gmi').read_text(encoding='utf-8')
    assert (capsule / 'fr/first/index.gmi').read_text(encoding='utf-8').startswith('# Premier article\n')
    assert (capsule / 'fr/atom.xml').is_file()

    relative = [(path, url) for path, url in capsule_links(capsule) if not urlsplit(url).scheme]
    assert [(path, url) for path, url in relative if not (path.parent / unquote(url)).is_file()] == []


def test_url() -> None:
    """
    The default capsule URL keeps SITE_URL's host and path but not its port
    """

    assert capsule_url('https://example.org:8443/blog/') == 'gemini://example.org/blog/'
    assert capsule_url('http://example.org') == 'gemini://example.org/'


def test_atom_feed() -> None:
    """
    Feed entries carry absolute, percent-encoded gemini URLs and the post's dates
    """

    entries = [
        Entry(
            path='a post/index.gmi',
            date='2024-01-02',
            title='A & B',
            published='2024-01-02T10:00:00+00:00',
            updated='2024-01-03T10:00:00+00:00',
        )
    ]
    feed = FeedElement(
        title='Capsule',
        subtitle='',
        author='Author',
        url='gemini://example.org/atom.xml',
        home='gemini://example.org/index.gmi',
        updated='2024-01-03T10:00:00+00:00',
    )
    root = lxml.etree.fromstring(atom_feed(feed, entries, 'gemini://example.org/').encode())
    namespaces = {'atom': ATOM_NAMESPACE}

    assert root.xpath('atom:entry/atom:link/@href', namespaces=namespaces) == [
        'gemini://example.org/a%20post/index.gmi'
    ]
    assert root.xpath('atom:entry/atom:title/text()', namespaces=namespaces) == ['A & B']
    assert root.xpath('atom:subtitle', namespaces=namespaces) == []


def test_build_no_indices(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """
    With GEMINI_INDEX_PAGES off, pages are still rendered but index.gmi leaves them out
    """

    monkeypatch.chdir(tmp_path)
    capsule = build_site(tmp_path, copy_files=False, extra_conf='GEMINI_INDEX_PAGES = False\n')

    assert (capsule / 'pages/about/index.gmi').is_file()
    assert 'pages/about' not in (capsule / 'index.gmi').read_text(encoding='utf-8')


def test_build_indices_at_bottom(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """
    GEMINI_INDEX_PAGES_POSITION = 'bottom' lists the pages after the archive, tag and feed links
    """

    monkeypatch.chdir(tmp_path)
    capsule = build_site(tmp_path, copy_files=False, extra_conf="GEMINI_INDEX_PAGES_POSITION = 'bottom'\n")
    index = (capsule / 'index.gmi').read_text(encoding='utf-8')

    assert index.startswith('# Test Capsule\n\n=> second/index.gmi 2024-02-03')
    assert '=> atom.xml Atom feed\n\n=> pages/about/index.gmi About\n' in index


def test_choice() -> None:
    """
    Only the accepted values are handed back; anything else raises
    """

    assert choice('GEMINI_INDEX_PAGES_POSITION', 'bottom', ('top', 'bottom')) == 'bottom'

    with pytest.raises(InvalidSettingError, match="GEMINI_INDEX_PAGES_POSITION is 'above'"):
        choice('GEMINI_INDEX_PAGES_POSITION', 'above', ('top', 'bottom'))


def test_build_hdr_position(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """
    GEMINI_HEADER goes before every title by default and after it with GEMINI_HEADER_POSITION = 'after'
    """

    monkeypatch.chdir(tmp_path)
    capsule = build_site(tmp_path, copy_files=False, extra_conf="GEMINI_HEADER = '=> /index.gmi Home'\n")

    assert (capsule / 'index.gmi').read_text(encoding='utf-8').startswith('=> /index.gmi Home\n\n# Test Capsule\n')
    assert (capsule / 'pages/about/index.gmi').read_text(encoding='utf-8').startswith('=> /index.gmi Home\n\n# About\n')


def test_build_hdr_after_title(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """
    With GEMINI_HEADER_POSITION = 'after' the header follows the title heading
    """

    monkeypatch.chdir(tmp_path)
    conf = "GEMINI_HEADER = '=> /index.gmi Home'\nGEMINI_HEADER_POSITION = 'after'\n"
    capsule = build_site(tmp_path, copy_files=False, extra_conf=conf)

    assert (capsule / 'index.gmi').read_text(encoding='utf-8').startswith('# Test Capsule\n\n=> /index.gmi Home\n')


def test_sections() -> None:
    """
    Empty blocks are dropped and the rest separated by one blank line
    """

    assert sections([['a'], [], ['b', 'c'], []]) == ['a', '', 'b', 'c']
