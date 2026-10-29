// @ts-check
/** Bind once to the application root so chart interactions survive page renders.
 * Only the chart's display changes; review decisions remain untouched.
 * @param {HTMLElement} root
 */
export function bindReviewCharts(root) {
  /** @param {Element} chart @param {Element|null} segment */
  function show(chart, segment) {
    const count = chart.querySelector('.donut-total');
    const caption = chart.querySelector('.donut-caption');
    if (count) count.textContent = segment?.getAttribute('data-review-count') ?? chart.getAttribute('data-review-total');
    if (caption) caption.textContent = segment?.getAttribute('data-review-label') ?? 'expense lines';
  }

  for (const type of ['pointerover', 'focusin', 'click']) {
    root.addEventListener(type, (event) => {
      const segment = event.target instanceof Element ? event.target.closest('[data-review-count]') : null;
      const chart = segment?.closest('.review-chart');
      if (chart) show(chart, segment);
    });
  }
  for (const type of ['pointerout', 'focusout']) {
    root.addEventListener(type, (event) => {
      const segment = event.target instanceof Element ? event.target.closest('[data-review-count]') : null;
      const chart = segment?.closest('.review-chart');
      if (!chart) return;
      const next = /** @type {PointerEvent|FocusEvent} */ (event).relatedTarget;
      if (next instanceof Node && segment?.contains(next)) return;
      show(chart, chart.querySelector(type === 'pointerout' ? '[data-review-count]:focus' : '[data-review-count]:hover'));
    });
  }
}
