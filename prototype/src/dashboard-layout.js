// @ts-check
const KEY = "profit-centres-dashboard-layout-v1";

/** Ignore obsolete, duplicate and unrecognised widget identifiers.
 * @param {string[]} defaults @param {unknown} saved */
export function widgetOrder(defaults, saved) {
  const valid = Array.isArray(saved) ? saved.filter((id) => defaults.includes(id)) : [];
  return [...new Set([...valid, ...defaults])];
}

/** Initialise after each dashboard render. Only widget order is saved in this tab.
 * @param {HTMLElement} root */
export function setupDashboardLayout(root) {
  const dashboard = root.querySelector('.dashboard');
  if (!dashboard) return;
  const widgets = [...dashboard.querySelectorAll(':scope > div > section, :scope > section')];
  const defaults = widgets.map((widget) => widget.getAttribute('aria-labelledby') ?? '');
  let order = defaults;
  try { order = widgetOrder(defaults, JSON.parse(window.sessionStorage.getItem(KEY) ?? 'null')); } catch { /* Use the default layout when storage is unavailable. */ }
  const toolbar = document.createElement('div');
  toolbar.className = 'dashboard-layout-toolbar';
  toolbar.innerHTML = '<p>Drag a widget handle to rearrange, or use its arrow buttons.</p><button type="button" class="secondary">Reset layout</button><span class="sr-only" role="status" aria-live="polite"></span>';
  dashboard.before(toolbar);
  const status = toolbar.querySelector('[role="status"]');
  for (const widget of widgets) {
    const id = widget.getAttribute('aria-labelledby') ?? '';
    widget.setAttribute('data-widget', id);
    widget.classList.add('dashboard-widget');
    const title = widget.querySelector('h2')?.textContent ?? 'Widget';
    const controls = document.createElement('div');
    controls.className = 'widget-controls';
    const handle = document.createElement('button');
    handle.type = 'button';
    handle.className = 'widget-handle';
    handle.textContent = '⠿';
    handle.setAttribute('aria-label', `Drag ${title}; use arrow keys to move`);
    handle.title = `Drag ${title}`;
    controls.append(handle);
    for (const [label, direction] of [['Move earlier', -1], ['Move later', 1]]) {
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = direction === -1 ? '←' : '→';
      button.setAttribute('aria-label', `${label}: ${title}`);
      button.onclick = () => move(id, Number(direction));
      controls.append(button);
    }
    handle.onkeydown = (event) => {
      if (['ArrowLeft', 'ArrowUp', 'ArrowRight', 'ArrowDown'].includes(event.key)) {
        event.preventDefault();
        move(id, ['ArrowLeft', 'ArrowUp'].includes(event.key) ? -1 : 1);
      }
    };
    handle.onpointerdown = (event) => {
      if (event.button !== 0) return;
      event.preventDefault();
      handle.focus();
      handle.setPointerCapture(event.pointerId);
      widget.classList.add('widget-dragging');
      let targetId = '';
      handle.onpointermove = (next) => {
        root.querySelectorAll('.widget-drop-target').forEach((el) => el.classList.remove('widget-drop-target'));
        const target = document.elementFromPoint(next.clientX, next.clientY)?.closest('[data-widget]');
        targetId = target && dashboard.contains(target) ? target.getAttribute('data-widget') ?? '' : '';
        if (targetId && targetId !== id) target?.classList.add('widget-drop-target');
        if (next.clientY < 80) window.scrollBy(0, -16);
        else if (next.clientY > window.innerHeight - 80) window.scrollBy(0, 16);
      };
      const finish = (cancelled) => {
        widget.classList.remove('widget-dragging');
        root.querySelectorAll('.widget-drop-target').forEach((el) => el.classList.remove('widget-drop-target'));
        handle.onpointermove = null;
        handle.onpointerup = null;
        handle.onpointercancel = null;
        if (!cancelled && targetId && targetId !== id) {
          const index = order.indexOf(targetId);
          order = order.filter((key) => key !== id);
          order.splice(index, 0, id);
          apply();
          handle.focus();
        }
      };
      handle.onpointerup = () => finish(false);
      handle.onpointercancel = () => finish(true);
    };
    widget.prepend(controls);
  }
  dashboard.querySelectorAll(':scope > div').forEach((group) => group.remove());
  dashboard.classList.add('dashboard-widget-grid');
  function apply() {
    for (const id of order) {
      const widget = widgets.find((el) => el.getAttribute('data-widget') === id);
      if (widget) dashboard.append(widget);
    }
    try { window.sessionStorage.setItem(KEY, JSON.stringify(order)); } catch { /* Layout remains usable for this render. */ }
    if (status) status.textContent = 'Dashboard layout updated.';
  }
  function move(id, delta) {
    const index = order.indexOf(id);
    const next = index + delta;
    if (next < 0 || next >= order.length) return;
    [order[index], order[next]] = [order[next], order[index]];
    const focused = document.activeElement;
    apply();
    if (focused instanceof HTMLElement) focused.focus();
  }
  toolbar.querySelector('button').onclick = () => { order = [...defaults]; apply(); };
  apply();
}
