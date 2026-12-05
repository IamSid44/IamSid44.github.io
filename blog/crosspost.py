"""Write cross-post copies of the blog posts for dev.to and Hashnode.

    python blog/crosspost.py OUT_DIR

For each non-draft post in blog/src/ this writes OUT_DIR/<slug>.md:
front matter that dev.to accepts (Hashnode ignores it and has its own
canonical-URL field), a line saying where the post first appeared, callouts
turned into blockquotes, <details> blocks turned into plain sections, and
every link and image made absolute. Figures point to the PNG next to each
SVG, because not every platform shows SVG images.
"""
import re
import sys
from pathlib import Path

SITE = "https://iamsid44.github.io"
BLOG = Path(__file__).resolve().parent
TAGS = "riscv, computerarchitecture, hardware, beginners"


def front_matter(text):
    head, body = re.match(r"---\n(.*?)\n---\n(.*)", text, re.S).groups()
    meta = dict(line.split(":", 1) for line in head.splitlines() if ":" in line)
    return {k.strip(): v.strip() for k, v in meta.items()}, body


def convert(meta, body):
    slug = meta["slug"]
    base = f"{SITE}/blog/{slug}/"

    def callout(m):
        inner = m.group(1).strip("\n")
        return "\n".join("> " + line if line.strip() else ">" for line in inner.splitlines())

    body = re.sub(r'<div class="callout[^"]*"[^>]*>\n(.*?)\n</div>', callout, body, flags=re.S)
    body = re.sub(r"<details[^>]*>\s*<summary>(.*?)</summary>", r"#### \1", body)
    body = body.replace("</details>", "")
    body = re.sub(r"\]\(img/([\w-]+)\.svg", lambda m: f"]({base}img/{m.group(1)}.png", body)
    body = re.sub(r"\]\(img/", f"]({base}img/", body)
    body = re.sub(r"\]\(\.\./([\w-]+)/\)", lambda m: f"]({SITE}/blog/{m.group(1)}/)", body)
    body = re.sub(r"\n{3,}", "\n\n", body)

    title = meta["title"]
    if meta.get("part"):
        title = f"Cache-22, Part {meta['part']}: {title}"
    head = [
        "---",
        f"title: \"{title}\"",
        "published: false",
        f"description: \"{meta['description']}\"",
        f"tags: {TAGS}",
        f"canonical_url: {base}",
        f"cover_image: {base}{meta['og_image']}",
    ]
    if meta.get("series"):
        head.append(f"series: \"{meta['series']}\"")
    head.append("---")
    note = f"*This post first appeared on [my site]({base}), where the figures and callouts look their best.*"
    return "\n".join(head) + "\n\n" + note + "\n\n" + body.strip() + "\n"


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    for src in sorted((BLOG / "src").glob("*.md")):
        meta, body = front_matter(src.read_text(encoding="utf-8"))
        if meta.get("draft", "false").lower() == "true":
            continue
        post_img = BLOG / meta["slug"] / "img"
        for svg in re.findall(r"\]\(img/([\w-]+)\.svg", body):
            if not (post_img / f"{svg}.png").exists():
                print(f"  warning: {meta['slug']}/img/{svg}.png is missing (cross-posts use PNGs)")
        dest = out / f"{meta['slug']}.md"
        dest.write_text(convert(meta, body), encoding="utf-8")
        print(f"  wrote {dest}")


if __name__ == "__main__":
    main()
