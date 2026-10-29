// @ts-check
/** @param {HTMLElement} root */
export function bindTrendCharts(root) {
  /** @param {Element|null} point */
  function show(point) {
    root.querySelectorAll('.trend-sample.is-active').forEach((active) => active.classList.remove('is-active'));
    point?.classList.add('is-active');
  }
  for (const type of ['pointerover', 'focusin', 'click']) {
    root.addEventListener(type, (event) => {
      const point = event.target instanceof Element ? event.target.closest('.trend-sample') : null;
      if (point) show(point);
      else if (type !== 'pointerover') show(null);
    });
  }
  for (const type of ['pointerout', 'focusout']) {
    root.addEventListener(type, (event) => {
      const point = event.target instanceof Element ? event.target.closest('.trend-sample') : null;
      if (!point) return;
      const next = /** @type {PointerEvent|FocusEvent} */ (event).relatedTarget;
      if (next instanceof Node && point.contains(next)) return;
      show(root.querySelector(type === 'pointerout' ? '.trend-sample:focus' : '.trend-sample:hover'));
    });
  }
  root.ownerDocument.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') show(null);
  });
}
