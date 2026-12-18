"""Build the blog: blog/src/*.md -> blog/<slug>/index.html, blog/index.html and blog/posts.json.

Usage (from anywhere):
    python blog/build.py            # build every post whose front matter has draft: false
    python blog/build.py --drafts   # also build drafts, marked noindex, to preview them

posts.json lists the published posts for the Blogs section of the home page
(js/components/blogs.js). Only index.html files and posts.json are written. Nothing is deleted, so each post's img/ folder
(and any page left over from a renamed slug) stays where it is. Running it twice
gives the same output.
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import math
import re
import struct
import sys
from dataclasses import dataclass, field
from pathlib import Path

import markdown

SITE = "https://iamsid44.github.io"
AUTHOR = "Siddarth Gottumukkula"
EMAIL = "siddarth.g@students.iiit.ac.in"
LINKEDIN = "https://www.linkedin.com/in/siddarth-gottumukkula/"
# Closing note on every post.
FEEDBACK = (
    "Have a question, spotted a mistake, or think a part could be explained more clearly? "
    f'I would be glad to hear from you, by <a href="mailto:{EMAIL}">email</a> '
    f'or on <a href="{LINKEDIN}" rel="noopener">LinkedIn</a>.'
)
WORDS_PER_MINUTE = 220

BLOG_DIR = Path(__file__).resolve().parent
SRC_DIR = BLOG_DIR / "src"

MD_EXTENSIONS = ["extra", "toc", "sane_lists", "fenced_code", "tables", "attr_list", "md_in_html"]
MD_CONFIG = {
    "toc": {
        "permalink": "#",
        "permalink_class": "heading-anchor",
        "permalink_title": "Link to this section",
    }
}

FIELDS = {"title", "slug", "date", "description", "series", "part", "og_image", "draft"}


# ---------------------------------------------------------------- posts

@dataclass
class Post:
    source: Path
    title: str
    slug: str
    date: dt.date
    description: str = ""
    series: str = ""
    part: int = 0
    og_image: str = ""
    draft: bool = False
    body_md: str = ""
    body_html: str = ""
    minutes: int = 1
    siblings: list["Post"] = field(default_factory=list)  # every published part of the series, in order

    @property
    def url(self) -> str:
        return f"{SITE}/blog/{self.slug}/"

    @property
    def out_dir(self) -> Path:
        return BLOG_DIR / self.slug


def parse_front_matter(text: str, path: Path) -> tuple[dict[str, str], str]:
    """Split '---\\nkey: value\\n---\\nbody' into (fields, body). No YAML: one key per line."""
    text = text.lstrip("﻿")
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise ValueError(f"{path.name}: must start with a '---' front-matter line")
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    except StopIteration:
        raise ValueError(f"{path.name}: front matter has no closing '---' line") from None

    meta: dict[str, str] = {}
    for n, line in enumerate(lines[1:end], start=2):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, sep, value = line.partition(":")
        key = key.strip().lower()
        if not sep or not key:
            raise ValueError(f"{path.name}:{n}: expected 'key: value', got {line!r}")
        if key not in FIELDS:
            print(f"  warning: {path.name}:{n}: unknown field {key!r} ignored", file=sys.stderr)
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        meta[key] = value
    return meta, "\n".join(lines[end + 1 :]).strip() + "\n"


def load_post(path: Path) -> Post:
    meta, body = parse_front_matter(path.read_text(encoding="utf-8"), path)
    for required in ("title", "slug", "date"):
        if not meta.get(required):
            raise ValueError(f"{path.name}: front matter needs '{required}'")
    slug = meta["slug"]
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
        raise ValueError(f"{path.name}: slug {slug!r} must be lowercase letters, digits and hyphens")
    try:
        date = dt.date.fromisoformat(meta["date"])
    except ValueError:
        raise ValueError(f"{path.name}: date {meta['date']!r} must be YYYY-MM-DD") from None
    part = meta.get("part", "")
    if part and not part.isdigit():
        raise ValueError(f"{path.name}: part {part!r} must be a whole number")
    draft = meta.get("draft", "false").lower()
    if draft not in ("true", "false", "yes", "no"):
        raise ValueError(f"{path.name}: draft must be true or false")
    return Post(
        source=path,
        title=meta["title"],
        slug=slug,
        date=date,
        description=meta.get("description", ""),
        series=meta.get("series", ""),
        part=int(part) if part else 0,
        og_image=meta.get("og_image", ""),
        draft=draft in ("true", "yes"),
        body_md=body,
    )


# ---------------------------------------------------------------- markdown -> html

def image_size(path: Path) -> tuple[int, int] | None:
    """Intrinsic width and height of a PNG or SVG, so the page does not jump as images load."""
    try:
        if path.suffix.lower() == ".png":
            with path.open("rb") as f:
                head = f.read(24)
            if head[:8] == b"\x89PNG\r\n\x1a\n":
                return struct.unpack(">II", head[16:24])
        elif path.suffix.lower() == ".svg":
            start = path.read_text(encoding="utf-8", errors="replace")[:2000]
            tag = re.search(r"<svg\b[^>]*>", start)
            if tag:
                w = re.search(r'\swidth="([\d.]+)(?:px)?"', tag.group(0))
                h = re.search(r'\sheight="([\d.]+)(?:px)?"', tag.group(0))
                if w and h:
                    return round(float(w.group(1))), round(float(h.group(1)))
                vb = re.search(r'viewBox="[\d.\-]+[\s,]+[\d.\-]+[\s,]+([\d.]+)[\s,]+([\d.]+)"', tag.group(0))
                if vb:
                    return round(float(vb.group(1))), round(float(vb.group(2)))
    except OSError:
        pass
    return None


IMG_TAG = re.compile(r"<img\b([^>]*?)\s*/?>")
ATTR = re.compile(r'(\w[\w-]*)="([^"]*)"')


def enhance_img(match: re.Match, post: Post) -> str:
    attrs = dict(ATTR.findall(match.group(1)))
    src = html.unescape(attrs.get("src", ""))
    if src and not re.match(r"[a-z]+:|/", src):
        size = image_size(post.out_dir / src)
        if size is None and not (post.out_dir / src).exists():
            print(f"  warning: {post.source.name}: image {src} not found in blog/{post.slug}/", file=sys.stderr)
        if size and "width" not in attrs:
            attrs["width"], attrs["height"] = str(size[0]), str(size[1])
    attrs.setdefault("loading", "lazy")
    attrs.setdefault("decoding", "async")
    return "<img " + " ".join(f'{k}="{v}"' for k, v in attrs.items()) + ">"


# A paragraph that holds only an image, optionally followed by an italic line: the caption.
FIGURE_P = re.compile(r"<p>\s*(<img\b[^>]*>)\s*(?:<em>(.*?)</em>\s*)?</p>", re.S)


def to_figure(match: re.Match) -> str:
    img, caption = match.group(1), match.group(2)
    if not caption:
        title = re.search(r'\stitle="([^"]*)"', img)
        if title:  # the title becomes the caption; no need for a tooltip that repeats it
            caption = title.group(1)
            img = img.replace(title.group(0), "")
    cap = f"\n<figcaption>{caption}</figcaption>" if caption else ""
    src = re.search(r'\ssrc="([^"]*)"', img)
    if src:  # tap or click the figure to open the image at full size
        img = f'<a class="figure-link" href="{src.group(1)}">{img}</a>'
    return f'<figure class="figure">\n{img}{cap}\n</figure>'


def render_body(post: Post) -> str:
    md = markdown.Markdown(extensions=MD_EXTENSIONS, extension_configs=MD_CONFIG, output_format="html")
    out = md.convert(post.body_md)
    out = IMG_TAG.sub(lambda m: enhance_img(m, post), out)
    out = FIGURE_P.sub(to_figure, out)
    # Tables scroll sideways inside their own box, never the page.
    out = re.sub(r"<table>", '<div class="table-wrap" tabindex="0" role="region" aria-label="Table">\n<table>', out)
    out = out.replace("</table>", "</table>\n</div>")
    # Expose the fence language so the CSS can label the block.
    out = re.sub(r'<pre><code class="language-([\w+#-]+)">', r'<pre data-lang="\1"><code class="language-\1">', out)
    return out


def reading_minutes(text: str) -> int:
    words = re.findall(r"[A-Za-z0-9][\w'’.-]*", re.sub(r"<[^>]+>|!\[[^\]]*\]\([^)]*\)", " ", text))
    return max(1, math.ceil(len(words) / WORDS_PER_MINUTE))


# ---------------------------------------------------------------- page chrome

e = lambda s: html.escape(str(s), quote=True)  # noqa: E731

BARS = (
    '<svg viewBox="0 0 16 16" width="16" height="16" fill="currentColor" aria-hidden="true">'
    '<rect x="1" y="8" width="2.5" height="6"/><rect x="5" y="4" width="2.5" height="10"/>'
    '<rect x="9" y="1" width="2.5" height="13"/><rect x="13" y="6" width="2.5" height="8"/></svg>'
)
FAVICON = (
    "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' "
    "height='32' rx='3' fill='%23131416'/%3E%3Cg fill='%23C2A56B'%3E%3Crect x='6' y='18' width='3' height='8'/%3E"
    "%3Crect x='11' y='12' width='3' height='14'/%3E%3Crect x='16' y='6' width='3' height='20'/%3E%3Crect x='21' "
    "y='15' width='3' height='11'/%3E%3C/g%3E%3C/svg%3E"
)


def fmt_date(d: dt.date) -> str:
    return f"{d.day} {d.strftime('%B %Y')}"


def head(*, title: str, description: str, canonical: str, root: str, og: dict[str, str], noindex: bool) -> str:
    og_tags = "\n".join(
        f'  <meta {"name" if k.startswith("twitter:") else "property"}="{k}" content="{e(v)}">' for k, v in og.items() if v
    )
    robots = '\n  <meta name="robots" content="noindex">' if noindex else ""
    return f"""<!doctype html>
<html lang="en" data-theme="dark">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{e(title)}</title>
  <meta name="description" content="{e(description)}">
  <meta name="author" content="{AUTHOR}">
  <link rel="canonical" href="{e(canonical)}">{robots}

{og_tags}

  <meta name="theme-color" content="#131416">
  <link rel="icon" href="{FAVICON}">

  <!-- Dark is the default. A theme chosen on the home page (stored by its toggle) is honoured here too. -->
  <script>try{{var t=localStorage.getItem("theme");if(t==="light"||t==="dark")document.documentElement.dataset.theme=t}}catch(e){{}}</script>

  <link rel="preload" href="{root}assets/fonts/geist-latin-wght-normal.woff2" as="font" type="font/woff2" crossorigin>
  <link rel="preload" href="{root}assets/fonts/geist-mono-latin-wght-normal.woff2" as="font" type="font/woff2" crossorigin>
  <link rel="stylesheet" href="{root}css/tokens.css">
  <link rel="stylesheet" href="{root}css/base.css">
  <link rel="stylesheet" href="{root}css/blog.css">
</head>"""


def header(root: str, blog: str, current: str) -> str:
    """current: 'page' on the list itself, 'true' on a post (inside Blogs, not the Blogs page)."""
    cur = lambda name: f' aria-current="{current}"' if name == "blogs" and current else ""  # noqa: E731
    return f"""<body>
  <a class="skip-link" href="#main">Skip to content</a>
  <header class="blog-header">
    <div class="blog-wrap blog-bar">
      <a class="blog-brand" href="{root}">
        <span class="blog-mark">{BARS}</span>
        <span>{AUTHOR}</span>
      </a>
      <nav class="blog-nav" aria-label="Site">
        <a href="{blog}"{cur("blogs")}>Blogs</a>
        <a href="{root}#projects">Projects</a>
      </nav>
    </div>
  </header>
"""


def page_end(root: str) -> str:
    """No footer: the page ends with its content. The back-to-top button is shared with the home page."""
    return f"""  <script type="module">import {{ initToTop }} from "{root}js/lib/totop.js"; initToTop();</script>
</body>
</html>
"""


# ---------------------------------------------------------------- post page

def series_banner(post: Post) -> str:
    if not post.series or not post.siblings:
        return ""
    items = []
    for p in post.siblings:
        label = f'<span class="series-num mono">{p.part:02d}</span> <span>{e(p.title)}</span>'
        if p is post:
            items.append(f'<li><span aria-current="page">{label}</span></li>')
        else:
            items.append(f'<li><a href="../{p.slug}/">{label}</a></li>')
    return f"""
      <nav class="series" aria-label="Series: {e(post.series)}">
        <p class="label">Part {post.part} of {len(post.siblings)} · {e(post.series)}</p>
        <ol>
          {"".join(items)}
        </ol>
      </nav>"""


def pager(post: Post) -> str:
    if not post.siblings:
        return ""
    i = post.siblings.index(post)
    prev = post.siblings[i - 1] if i > 0 else None
    nxt = post.siblings[i + 1] if i + 1 < len(post.siblings) else None
    if not prev and not nxt:
        return ""
    cell = lambda p, rel, word: (  # noqa: E731
        f'<a class="pager-{rel}" href="../{p.slug}/" rel="{rel}"><span class="label">{word} · Part {p.part}</span>'
        f"<span>{e(p.title)}</span></a>"
        if p
        else ""
    )
    return f"""
      <nav class="pager" aria-label="More in this series">
        {cell(prev, "prev", "Previous")}
        {cell(nxt, "next", "Next")}
      </nav>"""


def render_post(post: Post) -> str:
    root, blog = "../../", "../"
    og_image = f"{post.url}{post.og_image}" if post.og_image else f"{SITE}/assets/portrait-600.jpg"
    og = {
        "og:type": "article",
        "og:site_name": AUTHOR,
        "og:title": post.title,
        "og:description": post.description,
        "og:url": post.url,
        "og:image": og_image,
        "og:image:alt": post.title,
        "article:published_time": post.date.isoformat(),
        "article:author": AUTHOR,
        "twitter:card": "summary_large_image" if post.og_image else "summary",
        "twitter:title": post.title,
        "twitter:description": post.description,
        "twitter:image": og_image,
    }
    if post.og_image:
        size = image_size(post.out_dir / post.og_image)
        if size:
            og["og:image:width"], og["og:image:height"] = map(str, size)
        elif not (post.out_dir / post.og_image).exists():
            print(f"  warning: {post.source.name}: og_image {post.og_image} not found", file=sys.stderr)

    draft_note = '<p class="draft-note label">Draft: not listed and not indexed</p>' if post.draft else ""
    return (
        head(
            title=f"{post.title} · {AUTHOR}",
            description=post.description,
            canonical=post.url,
            root=root,
            og=og,
            noindex=post.draft,
        )
        + "\n"
        + header(root, blog, "true")
        + f"""
  <main id="main" class="blog-wrap">
    <article class="post">
      <header class="post-head">{draft_note}
        <p class="label post-meta"><time datetime="{post.date.isoformat()}">{fmt_date(post.date)}</time> · {post.minutes} min read</p>
        <h1 class="post-title">{e(post.title)}</h1>
        {f'<p class="post-dek">{e(post.description)}</p>' if post.description else ""}{series_banner(post)}
      </header>

      <div class="post-body">
{post.body_html}
      </div>
      <aside class="post-feedback" aria-label="Feedback">
        <p>{FEEDBACK}</p>
      </aside>
{pager(post)}
    </article>
  </main>

"""
        + page_end(root)
    )


# ---------------------------------------------------------------- index page

def render_index(posts: list[Post]) -> str:
    root, blog = "../", "./"
    groups: dict[str, list[Post]] = {}
    for p in posts:
        groups.setdefault(p.series, []).append(p)
    # Series first, newest first by their first part; loose posts last, newest first.
    named = sorted((s for s in groups if s), key=lambda s: min(p.date for p in groups[s]), reverse=True)

    def entry(p: Post) -> str:
        num = f'<span class="series-num mono">{p.part:02d}</span>' if p.series else ""
        dek = f'<p class="index-dek">{e(p.description)}</p>' if p.description else ""
        return f"""
          <li class="index-post">
            <a href="{p.slug}/">{num}<span class="index-title">{e(p.title)}</span></a>
            {dek}
            <p class="label"><time datetime="{p.date.isoformat()}">{fmt_date(p.date)}</time> · {p.minutes} min read</p>
          </li>"""

    sections = []
    for s in named:
        items = sorted(groups[s], key=lambda p: (p.part, p.date))
        sections.append(f"""
      <section class="index-series">
        <h2><span class="label">Series · {len(items)} parts</span>{e(s)}</h2>
        <ol class="index-list">{"".join(entry(p) for p in items)}
        </ol>
      </section>""")
    if groups.get(""):
        items = sorted(groups[""], key=lambda p: p.date, reverse=True)
        sections.append(f"""
      <section class="index-series">
        <h2>{"Other posts" if named else "Posts"}</h2>
        <ul class="index-list">{"".join(entry(p) for p in items)}
        </ul>
      </section>""")
    if not sections:
        sections.append('\n      <p class="index-empty">Nothing published yet.</p>')

    description = "Long-form notes on processors, caches, accelerators and the systems around them."
    og = {
        "og:type": "website",
        "og:site_name": AUTHOR,
        "og:title": f"Blogs · {AUTHOR}",
        "og:description": description,
        "og:url": f"{SITE}/blog/",
        "og:image": f"{SITE}/assets/portrait-600.jpg",
        "twitter:card": "summary",
    }
    return (
        head(title=f"Blogs · {AUTHOR}", description=description, canonical=f"{SITE}/blog/", root=root, og=og, noindex=False)
        + "\n"
        + header(root, blog, "page")
        + f"""
  <main id="main" class="blog-wrap">
    <header class="post-head">
      <p class="label">Blogs</p>
      <h1 class="post-title">Notes from the bench</h1>
      <p class="post-dek">{e(description)}</p>
    </header>
{"".join(sections)}
  </main>

"""
        + page_end(root)
    )


# ---------------------------------------------------------------- posts.json

def posts_json(posts: list[Post]) -> str:
    """Published posts for the home page, series parts in order. url is relative to the site root."""
    ordered = sorted(posts, key=lambda p: (p.series == "", p.series, p.part, p.date))
    items = [
        {
            "title": p.title,
            "url": f"blog/{p.slug}/",
            "date": p.date.isoformat(),
            "description": p.description,
            "series": p.series,
            "part": p.part,
            "minutes": p.minutes,
        }
        for p in ordered
    ]
    return json.dumps({"posts": items}, ensure_ascii=False, indent=2) + "\n"


# ---------------------------------------------------------------- main

def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    old = path.read_text(encoding="utf-8") if path.exists() else None
    if old == text:
        print(f"  {'unchanged':<10}{path.relative_to(BLOG_DIR.parent).as_posix()}")
        return
    with path.open("w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print(f"  {'wrote' if old is None else 'updated':<10}{path.relative_to(BLOG_DIR.parent).as_posix()}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the blog from blog/src/*.md.")
    parser.add_argument("--drafts", action="store_true", help="also build drafts (marked noindex, never listed)")
    args = parser.parse_args()

    sources = sorted(SRC_DIR.glob("*.md"))
    try:
        posts = [load_post(p) for p in sources]
    except ValueError as err:
        print(f"error: {err}", file=sys.stderr)
        return 1

    slugs: dict[str, Path] = {}
    for p in posts:
        if p.slug in slugs:
            print(f"error: slug {p.slug!r} is used by both {slugs[p.slug].name} and {p.source.name}", file=sys.stderr)
            return 1
        slugs[p.slug] = p.source

    published = [p for p in posts if not p.draft]
    skipped = [p for p in posts if p.draft and not args.drafts]
    build = published + [p for p in posts if p.draft and args.drafts]

    # Series navigation only ever links published parts.
    series: dict[str, list[Post]] = {}
    for p in published:
        if p.series:
            series.setdefault(p.series, []).append(p)
    for parts in series.values():
        parts.sort(key=lambda p: (p.part, p.date))
        for p in parts:
            p.siblings = parts
    for p in build:
        if p.draft and p.series:
            p.siblings = sorted(series.get(p.series, []) + [p], key=lambda q: (q.part, q.date))

    print(f"Building {len(build)} post(s) from blog/src/")
    for p in build:
        p.body_html = render_body(p)
        p.minutes = reading_minutes(p.body_md)
        write(p.out_dir / "index.html", render_post(p))
    write(BLOG_DIR / "index.html", render_index(published))
    write(BLOG_DIR / "posts.json", posts_json(published))
    for p in skipped:
        print(f"  {'skipped':<10}blog/src/{p.source.name} (draft: true; --drafts builds it)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
