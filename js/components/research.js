// Publications: each row shows venue, title and summary,
// with an expandable abstract when the manifest has one.
import { html, mount } from "../lib/dom.js";
import { icons } from "../lib/icons.js";

function publication(pub) {
  const id = `pub-${pub.id}`;
  const hasDetail = Boolean(pub.abstract);
  return html`
    <li class="pub" id="${id}" data-reveal>
      <p class="pub-meta">
        <span class="label pub-venue">${pub.venue_short}</span>
        <span class="label">${pub.type}</span>
      </p>
      <h3 class="pub-title">${pub.title}</h3>
      ${pub.summary ? html`<p class="pub-summary">${pub.summary}</p>` : ""}
      ${pub.award ? html`<p class="pub-award"><span class="chip chip-accent">Award</span> ${pub.award}</p>` : ""}

      <div class="pub-actions">
        <a class="btn btn-sm btn-primary" href="${pub.links.paper}" target="_blank" rel="noopener">Paper ${icons.external}</a>
        ${pub.abstract
          ? html`
              <button class="btn btn-sm" type="button" data-toggle aria-expanded="false" aria-controls="${id}-detail">
                Abstract <span class="chev">${icons.chevron}</span>
              </button>
            `
          : ""}
      </div>

      ${hasDetail
        ? html`
            <div class="collapse" id="${id}-detail" data-open="false">
              <div class="collapse-inner">
                <div class="pub-detail">
                  ${pub.abstract ? html`<p class="label">Abstract</p><p class="pub-abstract">${pub.abstract}</p>` : ""}
                  ${pub.keywords?.length
                    ? html`<div class="chip-row">${pub.keywords.map((k) => html`<span class="chip">${k}</span>`)}</div>`
                    : ""}
                </div>
              </div>
            </div>
          `
        : ""}
    </li>
  `;
}

export function renderResearch(el, data) {
  const { publications } = data;
  mount(el, html`<ol class="pub-list">${publications.map((pub) => publication(pub))}</ol>`);
}
