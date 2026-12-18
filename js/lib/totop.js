// Back-to-top button, shared by the home page (js/main.js) and every blog page
// (the template in blog/build.py). It is created here, so pages need no markup,
// and styled by .to-top in css/base.css. It appears once the reader has scrolled
// about one screen and goes back to the top: smoothly, or at once under reduced motion.

const ICON =
  '<svg viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="square" aria-hidden="true"><path d="M8 13V3M4 7l4-4 4 4"/></svg>';

// hideNear: optional selector for an element with its own way back up (the home page
// footer's "Back to top" link). While it is on screen the button steps aside.
export function initToTop({ hideNear } = {}) {
  if (document.querySelector(".to-top")) return;

  const button = document.createElement("button");
  button.type = "button";
  button.className = "to-top";
  button.setAttribute("aria-label", "Back to top");
  button.title = "Back to top";
  button.innerHTML = ICON;
  document.body.append(button);

  let scrolled = false;
  let near = false;
  const paint = () => button.classList.toggle("is-visible", scrolled && !near);

  let frame = 0;
  const update = () => {
    frame = 0;
    scrolled = window.scrollY > window.innerHeight * 0.9;
    paint();
  };
  const onScroll = () => {
    if (!frame) frame = requestAnimationFrame(update);
  };
  update();
  window.addEventListener("scroll", onScroll, { passive: true });
  window.addEventListener("resize", onScroll, { passive: true });

  const other = hideNear && document.querySelector(hideNear);
  if (other && "IntersectionObserver" in window) {
    new IntersectionObserver(([entry]) => {
      near = entry.isIntersecting;
      paint();
    }).observe(other);
  }

  button.addEventListener("click", () => {
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    window.scrollTo({ top: 0, behavior: reduce ? "auto" : "smooth" });
    // The button hides at the top, so hand focus to the first link in the header
    // rather than leave it on a control that is about to disappear.
    document.querySelector("header a[href]")?.focus({ preventScroll: true });
  });
}
