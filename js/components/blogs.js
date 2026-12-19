// Blogs: one card per series with its parts in order, then a link to the blog's list page.
// The posts come from blog/posts.json, which blog/build.py writes on every build;
// main.js fetches it next to the manifest and passes it in as data.blog.
import { html, mount } from "../lib/dom.js";
import { icons } from "../lib/icons.js";

function postRow(post) {
  return html`
    <li class="blog-part">
      ${post.part ? html`<span class="blog-part-num mono" aria-hidden="true">${String(post.part).padStart(2, "0")}</span>` : ""}
      <h4 class="blog-part-title"><a href="${post.url}">${post.title}</a></h4>
      ${post.description ? html`<p class="blog-part-one">${post.description}</p>` : ""}
      <span class="blog-part-icon">${icons.arrow}</span>
    </li>
  `;
}

function seriesCard(title, posts, index) {
  return html`
    <article class="blog-series" data-reveal style="--i:${index}">
      <header class="blog-series-head">
        <p class="blog-series-meta">
          <span class="label blog-series-kind">${title ? "Series" : "Posts"}</span>
          <span class="label">${posts.length} ${title ? "part" : "post"}${posts.length === 1 ? "" : "s"}</span>
        </p>
        ${title ? html`<h3 class="blog-series-title">${title}</h3>` : ""}
      </header>
      <ol class="blog-parts">${posts.map(postRow)}</ol>
    </article>
  `;
}

export function renderBlogs(el, data) {
  const posts = data.blog?.posts ?? [];

  // Group by series, keeping the order of posts.json (series parts in order, loose posts last).
  const groups = new Map();
  for (const post of posts) {
    const key = post.series || "";
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(post);
  }

  mount(
    el,
    html`
      <div class="blog-cards">
        ${[...groups].map(([title, items], i) => seriesCard(title, items, i))}
        ${posts.length ? "" : html`<p class="blog-empty">The posts are listed on the blog page.</p>`}
      </div>
      <p class="blog-all" data-reveal><a class="btn btn-sm" href="blog/">All posts ${icons.arrow}</a></p>
    `
  );
}
