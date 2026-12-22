Renders a Nikola site's posts and pages as gemtext (`text/gemini`) in addition to the standard HTML build, so a Nikola site can also be served as a Gemini capsule.

The plugin converts each post's compiled HTML, allowing it to work with all supported Nikola input formats, running as part of `nikola build` and needing no extra commands beyond installation and configuration.

## Installation

From the Plugin Index:

```sh
nikola plugin -i render_gemini
```

Or as a Python package from PyPI, adding its plugin folder to `EXTRA_PLUGINS_DIRS` in `conf.py`:

```sh
uv add nikola-gemini-renderer
```

```python
from nikola_gemini_renderer import RENDER_GEMINI_PLUGIN_DIR

EXTRA_PLUGINS_DIRS = [str(RENDER_GEMINI_PLUGIN_DIR)]
```

Use one or the other installation method; with both, Nikola will log that a duplicate plugin has been found and will then load the first instance it finds.

## Settings

All settings are optional and can be added to your site's `conf.py`. The plugin's `conf.py.sample` provides a complete set of commented out sample settings.

| Setting | Default | Purpose |
|---|---|---|
| `GEMINI_OUTPUT_FOLDER` | `'gemini'` | Output directory the capsule is written to |
| `GEMINI_SITE_URL` | `SITE_URL` but with scheme `gemini`, port dropped | Capsule base URL, used in the Atom feed |
| `GEMINI_COPY_FILES` | `False` | Copy files and images into the capsule |
| `GEMINI_HEADER` | `''` | Gemtext added before or after the title of every document |
| `GEMINI_HEADER_POSITION` | `'before'` | Whether the header goes before or after the title |
| `GEMINI_FOOTER` | `''` | Gemtext at the end of every document |
| `GEMINI_INCLUDE_PAGES` | `True` | Render `PAGES` as well as `POSTS` |
| `GEMINI_EXCLUDE` | `()` | Source path globs excluded/never rendered |
| `GEMINI_INDEX_LIMIT` | `None` | Maximum posts listed on `index.gmi` |
| `GEMINI_INDEX_PAGES` | `True` | Add pages to `index.gmi` |
| `GEMINI_INDEX_PAGES_POSITION` | `'top'` | Where pages are listed in `index.gmi` |

### `GEMINI_OUTPUT_FOLDER`

The capsule's root directory, relative to the site directory. It is separate from `OUTPUT_FOLDER`, so that the HTTP site and the Gemini capsule can be hosted independently of each other.

```python
GEMINI_OUTPUT_FOLDER = 'gemini'
```

### `GEMINI_SITE_URL`

The capsule's base URL. Links inside the capsule are relative, so only the Atom feed uses it. The default swaps `SITE_URL`'s scheme for `gemini` and drops any port, so `https://www.example.org:8443/blog/` becomes `gemini://www.example.org/blog/`. Set this when the capsule is served from a different host.

```python
GEMINI_SITE_URL = 'gemini://example.org/'
```

### `GEMINI_COPY_FILES`

If `True`, every file Nikola publishes from `FILES_FOLDERS` and `IMAGE_FOLDERS` is copied into the capsule at the same output path. Links to those files then become relative capsule links, and Gemini clients fetch images and downloads over Gemini.

If `False`, links to those files keep their HTTP URL, and Gemini client specific behaviour is used to handle them.
```python
GEMINI_COPY_FILES = True
```

Note that copying can make your capsule large; it will contain every file and every scaled image. `GEMINI_EXCLUDE` doesn't apply to copied files.

### `GEMINI_HEADER` and `GEMINI_FOOTER`

Gemtext added to every document and index page. The header goes before or after the `# <title>` line, as `GEMINI_HEADER_POSITION` sets, and the footer at the end. Each takes a string, or a `{lang: text}` dict for a multilingual site. The text is written verbatim: links in it are not rewritten.

```python
GEMINI_HEADER = '=> /index.gmi Home'
GEMINI_FOOTER = {
    'en': '=> https://example.org/ This capsule on the web',
    'fr': '=> https://example.org/fr/ Cette capsule sur le web',
}
```

### `GEMINI_HEADER_POSITION`

Where `GEMINI_HEADER` is located:

- `'before'` (default) puts it above the `# <title>` line, e.g. as a navigation bar.
- `'after'` puts it between the title and the body.

Clients take the first `#` line as the title of a document and of a subscribed `index.gmi`. With `'before'`, keep `#` headings out of the header, or the header's heading may be incorrectly interpreted as the title. Any other value will stop the build with `InvalidSettingError`.

```python
GEMINI_HEADER_POSITION = 'after'
```

### `GEMINI_INCLUDE_PAGES`

If `False`, only `POSTS` are rendered; `PAGES` are omitted from the capsule and not listed in `index.gmi`.

```python
GEMINI_INCLUDE_PAGES = False
```

### `GEMINI_EXCLUDE`

Source path globs for posts and pages that should never be rendered as gemtext. The globs use the `POSTS` and `PAGES` syntax, relative to the site folder, and must match the whole path: `'microsite/*.html'` matches `microsite/home.html` and not `microsite/old/home.html`.

```python
GEMINI_EXCLUDE = ['microsite/*.html', 'pages/private-*.md']
```

Note that `nikola clean` only removes the outputs of current tasks. After excluding a post or page, delete its old `.gmi` file, or the whole of `GEMINI_OUTPUT_FOLDER`, yourself.

### `GEMINI_INDEX_LIMIT`

The maximum number of posts listed in `index.gmi`. `None` will list every post. Archive and tag pages always list every post.

```python
GEMINI_INDEX_LIMIT = 25
```

### `GEMINI_INDEX_PAGES`

If `True`, `index.gmi` lists every rendered page as `=> path Title`, sorted by title. Themes often link pages from their templates, which the capsule never sees, so without this list a capsule's pages can only be reached from links in posts. The page lines carry no date, so clients subscribed to `index.gmi` don't mistake them for posts.

```python
GEMINI_INDEX_PAGES = False
```

### `GEMINI_INDEX_PAGES_POSITION`

Where the page list is located in `index.gmi`:

- `'top'` lists the pages above the posts.
- `'bottom'` lists them after the archive, tag and feed links.

Any other value will stop the build with `InvalidSettingError`.

```python
GEMINI_INDEX_PAGES_POSITION = 'bottom'
```

### Nikola settings

The plugin will also read these standard Nikola settings. A change to any of them will rebuild the affected capsule documents.

| Setting | Use |
|---|---|
| `SITE_URL` | Recognises links to the site itself, and gives the default `GEMINI_SITE_URL` |
| `TRANSLATIONS`, `SHOW_UNTRANSLATED_POSTS` | One set of capsule documents per language; untranslated posts follow the HTML site |
| `BLOG_TITLE` | Title of `index.gmi` and the Atom feed |
| `BLOG_DESCRIPTION`, `BLOG_AUTHOR` | Atom feed subtitle and author |
| `FEED_LENGTH` | Number of posts in the Atom feed |
| `HIDDEN_TAGS` | Tags left off the tag pages |
| `INDEX_FILE`, `PRETTY_URLS`, `TAG_PATH`, archive paths | Capsule paths, which mirror the HTML output paths |
| `FILES_FOLDERS`, `IMAGE_FOLDERS`, `OUTPUT_FOLDER` | Files copied by `GEMINI_COPY_FILES` |

## Output

Every capsule document is emitted at the path equivalent to its corresponding HTML document as a `.gmi` file.

| Path | Content |
|---|---|
| `<post path>.gmi` | One document per post or page, e.g. `2024/01/02/my-post/index.gmi` with `PRETTY_URLS = True` |
| `index.gmi` | The capsule's home page; see below |
| `archive.gmi` | Years with post counts |
| `<year>/index.gmi` | The posts for one year |
| `<TAG_PATH>/index.gmi` | Tags with post counts, sorted by name |
| `<TAG_PATH>/<tag>/index.gmi` | The posts for one tag |
| `atom.xml` | Atom feed of the newest `FEED_LENGTH` posts, with `gemini://` links |
| Copied files | At their `OUTPUT_FOLDER` path, when `GEMINI_COPY_FILES` is `True` |

Drafts, posts scheduled for later and posts with `password` metadata are skipped, as with standard Nikola behaviour.

### `index.gmi`

With the default settings:

```
# Example Blog

=> pages/about/index.gmi About
=> pages/now/index.gmi Now

=> 2024/02/03/second-post/index.gmi 2024-02-03 Second Post
=> 2024/01/02/first-post/index.gmi 2024-01-02 First Post

=> archive.gmi Archive
=> categories/index.gmi Tags
=> atom.xml Atom feed
```

The post lines use the Gemini subscription format (`=> path YYYY-MM-DD Title`), so clients such as Lagrange or Mariner can subscribe to `index.gmi` directly. A multilingual site adds links to the other languages' `index.gmi` at the end.

### Translations

Each language in `TRANSLATIONS` gets its own documents, index pages and feed under its translation path, e.g. `fr/index.gmi` and `fr/atom.xml`. The labels (`Archive`, `Tags`, `Posts about %s`, `Posts for year %s`, `Atom feed`) come from the theme's messages, so they follow the HTML site's translations.

### Links

A link to a post, page, `index.gmi`, archive or tag page on the site becomes a relative link to its `.gmi` document, including links between languages. A link to a copied file becomes a relative link to the copy. Every other link, including links to pages missing from the build, keeps its URL.

## HTML to Gemtext Conversion Rules

| HTML | Gemtext |
|---|---|
| `h1`, `h2`, `h3` to `h6` | `#`, `##` and `###` headings; gemtext has three levels |
| `p` | One text line. Links are marked `[n]` in the text and listed as `=> url [n] label` lines after the paragraph |
| `ul`, `ol` | `* ` items; ordered items as `* 1. item`; nested lists are flattened |
| `blockquote` | `> ` lines |
| `pre`, code blocks | Preformatted block, with the code language as alt text |
| `img` | `=> src alt`; the alt text falls back to the file name |
| `figure` | `=> src caption` |
| `iframe`, `video`, `audio` | `=> src` labelled `Embedded content`, `Video` or `Audio`, plus the title |
| `table` | Preformatted block with padded columns, alt text `Table` |
| Footnotes | `[^n]` markers and `* [^n] text` lines |
| `hr` | Blank line |
| `br` | Line break |
| `em`, `strong`, `code`, `span` and other inline tags | Text kept, tags dropped |
| `script`, `style` | Dropped |

A text line starting with a gemtext marker (`=>`, `#`, `* `, `>` or a preformat toggle) gets a leading space, so clients show it as text. Link URLs are percent-encoded.

## Rebuilds

The plugin's tasks follow Nikola's: a second `nikola build` with no changes won't re-render anything. A document is rebuilt when its post changes, when a plugin setting changes, when the plugin itself changes, or when a document is added to or removed from the capsule. Index pages and the feed are rebuilt only when their text changes.

## Serving the capsule

Point a Gemini server, such as [`agate`](https://github.com/mbrubeck/agate) or [`jetforce`](https://github.com/michael-lazar/jetforce), at `GEMINI_OUTPUT_FOLDER`, and deploy that directory alongside `OUTPUT_FOLDER`. Gemini servers serve `index.gmi` for a directory request.

For local testing, `jetforce` runs through `uvx` without installation and makes its own self-signed certificate. From the site folder:

```sh
uvx jetforce --host 127.0.0.1 --port 1965 --hostname localhost --dir gemini
```

The capsule is then available at `gemini://localhost/` (`jetforce` only responds to the requests for the `--hostname` it was configured to use).
