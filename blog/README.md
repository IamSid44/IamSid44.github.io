# Blog

Posts are Markdown files in `blog/src/`. `build.py` turns each one into `blog/<slug>/index.html` and rebuilds the list at `blog/index.html`, plus `blog/posts.json`, which feeds the Blogs section of the home page. The generated files are committed; GitHub Pages serves it as is.

## Add a post

1. Create `blog/src/<slug>.md` starting with front matter (one `key: value` per line):

   ```
   ---
   title: Post title
   slug: post-slug
   date: 2026-11-17
   description: One or two sentences, used for the page, search and LinkedIn previews.
   series: Series title        (optional)
   part: 1                     (optional, orders the series)
   og_image: img/preview.png   (optional, relative to blog/<slug>/; a PNG about 1200 px wide works best)
   draft: false
   ---
   ```

2. Put images in `blog/<slug>/img/` and reference them as `img/name.svg`. An image on its own line becomes a figure; an `*italic line*` straight after it becomes the caption.
3. Callouts and collapsible sections are HTML with a `markdown` attribute so their insides are parsed:
   `<div class="callout callout-tip" markdown>` (also `callout-credit`, `callout-warn`, `callout-watch`) and `<details markdown="1"><summary>Title</summary> ... </details>`.
4. Build (needs `pip install markdown`) and preview:

   ```
   python blog/build.py
   python -m http.server 8765    # from the site root, then open http://localhost:8765/blog/
   ```

Drafts (`draft: true`) are skipped; `python blog/build.py --drafts` builds them too, marked noindex and left out of the list. The script never deletes anything: after renaming a slug, remove the old `blog/<old-slug>/` folder yourself.
