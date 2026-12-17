// Load before the prototype's event listeners. Standalone pages do not enter review mode.
window.connectPrd = function connectPrd({ resolve, locateRegion, settings, onReady, context, readView, applyView, hasUnsavedChanges } = {}) {
  const offline = document.documentElement.hasAttribute('data-prd-offline');
  if (window === parent || (!offline && new URLSearchParams(location.search).get('prd') !== '1')) return;
  const origin = window.origin;
  // Opaque origins cannot authenticate a parent. Keep offline inspection available without view access.
  const allowViews = !offline && /^https?:\/\//.test(origin);
  const send = (type, data = {}) => {
    // Only read layout when reporting context, never for each node scanned during reverse lookup.
    if (data.context && readView) data.context = { ...data.context, view:allowViews ? readView() : null };
    parent.postMessage({ channel: 'interactive-prd/1', type, ...data }, origin === 'null' ? '*' : origin);
  };
  const report = () => send('context', { context: context?.() || {} });
  let inspecting = false;
  let selected = null;
  let preview = null;
  let hovered = null;
  let lastPick = null;
  let disabledPress = null;
  function marker(color, style) {
    const el = document.createElement('div');
    el.setAttribute('aria-hidden', 'true');
    el.style.cssText = 'position:fixed;pointer-events:none;z-index:2147483647;display:none;' +
      'border-radius:4px;box-sizing:border-box;outline:2px ' + style + ' ' + color +
      ';background:' + color + '1a';
    document.body.append(el);
    return el;
  }
  const focus = marker('#68a5ff', 'solid');
  const hover = marker('#9ed5ff', 'dashed');
  const highlight = marker('#ff8a1c', 'solid');
  highlight.style.outlineOffset = '-2px';
  function place(node, target) {
    const elements = Array.isArray(target) ? target : [target];
    if (!elements.length || elements.some(el => !el?.isConnected || !el.getClientRects().length)) {
      node.style.display = 'none';
      return;
    }
    const rects = elements.map(el => el.getBoundingClientRect());
    const left = Math.min(...rects.map(r => r.left)), top = Math.min(...rects.map(r => r.top));
    const right = Math.max(...rects.map(r => r.right)), bottom = Math.max(...rects.map(r => r.bottom));
    Object.assign(node.style, { display:'block', left:left+'px', top:top+'px',
      width:(right-left)+'px', height:(bottom-top)+'px' });
  }
  function refresh() {
    place(focus, preview ? null : selected);
    place(highlight, preview);
    place(hover, hovered === selected ? null : hovered);
  }
  function clear() {
    hovered = selected = preview = null;
    refresh();
  }
  // Resolve the actual control before considering its text or icon, even when disabled.
  const controls = [
    '[data-prd]', 'button', 'select', 'input', 'textarea', 'a', 'summary', '[data-field]',
    '[tabindex]:not([role="dialog"]):not([role="alertdialog"])', '[contenteditable="true"]',
    ...['button','option','menuitem','tab','checkbox','radio','switch','combobox','textbox',
      'searchbox','slider','spinbutton','scrollbar','treeitem','link'].map(role => '[role="' + role + '"]')
  ].join(',');
  const types = {
    button:'按钮', a:'链接', link:'链接', select:'下拉框', combobox:'下拉框', option:'选项',
    menuitem:'菜单项', tab:'选项卡', checkbox:'复选框', radio:'单选框', switch:'开关',
    textarea:'多行文本框', textbox:'输入框', search:'搜索框', searchbox:'搜索框',
    range:'滑块', slider:'滑块', date:'日期输入框', number:'数字输入框', spinbutton:'数字输入框',
    scrollbar:'滚动条', treeitem:'树节点', label:'标签', li:'列表项', listitem:'列表项',
    columnheader:'表头', rowheader:'行标题', th:'表头', td:'单元格', cell:'单元格',
    gridcell:'单元格', row:'表格行', tr:'表格行', svg:'图标', img:'图片',
    progressbar:'进度条', progress:'进度条', status:'状态提示', alert:'提示', heading:'标题'
  };
  const text = el => el?.textContent?.replace(/\s+/g, ' ').trim().slice(0,70);
  const directText = el => [...el.childNodes].filter(n => n.nodeType === 3)
    .map(n => n.textContent.trim()).filter(Boolean).join(' ').slice(0,70);
  function describe(el) {
    const role = el.getAttribute('role');
    const kind = types[role] || types[el.localName] ||
      (el.matches('input') ? types[el.type] || '输入框' : el.matches('h1,h2,h3,h4,h5,h6') ? '标题' : '文本');
    const labelled = el.getAttribute('aria-labelledby')?.split(/\s+/).map(id => text(document.getElementById(id))).join(' ');
    const formLabel = el.labels?.[0];
    const label = el.getAttribute('aria-label') || labelled || (formLabel && (directText(formLabel) || text(formLabel.querySelector('span')))) ||
      el.placeholder || el.alt || el.title || (el.matches('select,textarea,input') ? '' : directText(el) || text(el)) || el.name || kind;
    const note = el.matches(':disabled,[aria-disabled="true"]') ? '当前不可用' + (el.title ? ' · ' + el.title : '') : '';
    return { kind, label, note };
  }
  function identify(target) {
    if (!(target instanceof Element) || target === focus || target === hover ||
        (settings && target.closest(settings)) || target.closest('script,style,template,[inert]')) return null;
    const control = target.closest(controls);
    const hit = resolve?.(target, control);
    if (hit) return hit;
    if (control) return { el:control, id:control.dataset.prd };
    // An unlabelled backdrop is not a control. Plain text is selectable at its own node,
    // never by climbing to a panel that aggregates the text of all its descendants.
    const el = target.closest('svg,th,td,[role="columnheader"],[role="rowheader"],[role="cell"],[role="gridcell"]') || target;
    if (el.matches('body,html,main,form,dialog,[role="dialog"],[role="alertdialog"],[data-board]')) return null;
    const semantic = el.matches('th,td,label,li,progress,meter,output,summary,img[alt]:not([alt=""]),[title],[role="img"],[role="progressbar"],[role="cell"],[role="gridcell"],[role="columnheader"],[role="rowheader"],[role="listitem"]');
    const icon = el.matches('svg') && (el.getAttribute('aria-label') || el.parentElement?.title || directText(el.parentElement));
    if (!semantic && !icon && !directText(el)) return null;
    return { el, label: icon ? '图标 · ' + icon : '', passive:true };
  }
  const explicit = id => id && /^[a-z][a-z0-9-]{0,79}$/.test(id) && !Object.hasOwn(Object.prototype,id);
  // Pick and reverse lookup must agree even before a control has a written note.
  function binding(hit) {
    const { el, id } = hit;
    if (explicit(id)) return id;
    const container = el.closest('dialog,[role="dialog"],form,[role="menu"]');
    const scope = container && (container.id || container.getAttribute('aria-label') ||
      container.querySelector('h1,h2,h3,legend')?.textContent || container.className);
    const name = node => node.id || node.name || node.getAttribute('aria-label') || node.placeholder ||
      node.title || node.textContent.trim();
    const label = name(el);
    let index = 0;
    for (let prev = el.previousElementSibling; prev; prev = prev.previousElementSibling) {
      if (prev.tagName === el.tagName && name(prev) === label) index++;
    }
    const parts = [context?.().page, scope, el.parentElement?.id, el.tagName, el.type, id, label, index];
    // Preserve previous hashes for existing controls. Include row ownership for newly
    // selectable text and the source field for options in a shared popup.
    if (hit.passive) {
      const owner = el.closest('[data-id],[data-key],[data-prd]');
      parts.push(owner?.dataset.id || owner?.dataset.key || owner?.dataset.prd,
        el.parentElement?.classList[0], el.classList[0], hit.kind, hit.owner);
    }
    const list = el.closest('[role="listbox"]');
    if (list) parts.push(list.getAttribute('aria-label'), text(el));
    // Keep an opaque, portable key in the same format as the original note IDs.
    let hash = 0xcbf29ce484222325n;
    for (const byte of new TextEncoder().encode(JSON.stringify(parts))) {
      hash = BigInt.asUintN(64, (hash ^ BigInt(byte)) * 0x100000001b3n);
    }
    return 'control-' + hash.toString(36);
  }
  // A repeated caption inside different anonymous containers can have the same
  // legacy hash. Keep the first key and disambiguate later matches in DOM order.
  function* identifiedControls(target) {
    const counts = new Map();
    for (const item of document.querySelectorAll('body *')) {
      if (target && item.tagName !== target.tagName) continue;
      if (!item.getClientRects().length || getComputedStyle(item).visibility === 'hidden') continue;
      const hit = identify(item);
      if (!hit || item !== hit.el) continue;
      let key = binding(hit);
      if (!explicit(hit.id)) {
        const count = counts.get(key) || 0;
        counts.set(key, count + 1);
        if (count) key += '-' + count;
      }
      yield { ...hit, id:key };
    }
  }
  // On-demand inventory for a reviewer in this frame. Never collect field values or send a report.
  window.connectPrd.scanBindings = () => {
    const counts = new Map();
    for (const {el,id,passive} of identifiedControls()) {
      if (passive || !el.matches(controls)) continue;
      counts.set(id,(counts.get(id) || 0) + 1);
    }
    return Array.from(counts, ([id,instances]) => ({id,instances}));
  };
  function citationLabel(hit) {
    const {el} = hit;
    const select = el.matches('select') ? el : el.querySelector('select');
    const selectedText = select?.selectedOptions?.[0]?.textContent.trim();
    const label = select?.getAttribute('aria-label') || hit.label || describe(el).label;
    const caption = hit.citationLabel || [label, selectedText].filter(Boolean).join(' · ');
    return Array.from(caption.trim().replace(/\s+/g,' ')).slice(0,100).join('');
  }
  function findControl(id, target, referenceLabel) {
    const matches = hit => hit?.id === id && (!referenceLabel || citationLabel(hit) === referenceLabel);
    // Containers may span several hotspots and must not intercept real clicks on their children.
    if (explicit(id) && locateRegion) {
      const region = locateRegion(id, lastPick?.el, referenceLabel);
      const elements = region?.elements?.filter(el => el?.isConnected && el.getClientRects().length &&
        getComputedStyle(el).visibility !== 'hidden');
      if (elements?.length && (!referenceLabel || region.label === referenceLabel))
        return {id, el:elements[0], elements, label:region.label, citationLabel:region.label};
    }
    // A logical operation can occur in many rows. Never silently point at a different instance.
    if (id && lastPick?.id === id && lastPick.el.isConnected && lastPick.el.getClientRects().length &&
        getComputedStyle(lastPick.el).visibility !== 'hidden') {
      const prior = identify(lastPick.el);
      if (matches(prior)) return prior;
    }
    for (const hit of identifiedControls(target)) {
      if (target ? hit.el === target : matches(hit)) return hit;
    }
    return null;
  }
  function details(hit) {
    const fallback = describe(hit.el);
    return { id:hit.id, citationLabel:citationLabel(hit), kind:hit.kind || fallback.kind, label:hit.label || fallback.label,
      note:hit.note || fallback.note, context:context?.() || {} };
  }
  let canPan = false, panHeld = false;
  function releasePan() {
    if (!panHeld) return;
    panHeld = false;
    send('pan',{active:false});
  }
  function intercept(e) {
    if (e.type === 'blur' && e.target === window) releasePan();
    if (e.type === 'keyup' && e.key === ' ' && panHeld) {
      releasePan();
      e.preventDefault();
      e.stopImmediatePropagation();
      return;
    }
    // Key events stay in the iframe. Forward only recognized actions, never typed text.
    const pan = canPan && e.key === ' ' && !document.querySelector('dialog[open]');
    if (e.type === 'keydown' && (pan || /^a$/i.test(e.key) || (inspecting && /^s$/i.test(e.key))) &&
        !e.ctrlKey && !e.metaKey && !e.altKey && !e.shiftKey &&
        !e.defaultPrevented && !e.isComposing && e.keyCode !== 229) {
      const target = e.composedPath()[0];
      if (!target.isContentEditable && !target.closest?.('input, textarea, select, [role="textbox"], [role="combobox"], [role="searchbox"]')) {
        e.preventDefault();
        e.stopImmediatePropagation();
        if (e.repeat) return;
        if (pan) {
          panHeld = true;
          send('pan',{active:true});
        } else if (e.key.toLowerCase() === 'a') send('toggle-mode');
        else citeHovered();
        return;
      }
    }
    if (!inspecting) {
      // Capture the activating control before a handler removes the menu, row or whole page.
      // No preventDefault, highlight, focus change or synthetic click in live mode.
      if (e.type === 'click' && e.button === 0 && !panHeld) {
        let hit = identify(e.target);
        if (!hit || hit.passive || hit.el.closest(':disabled,[aria-disabled="true"],[hidden]')) return;
        if (!explicit(hit.id)) hit = findControl(null, hit.el);
        if (hit) send('activate', details(hit));
      }
      return;
    }
    const key = e.type.startsWith('key');
    const shortcut = key && (e.ctrlKey || e.metaKey) && /^[syz]$/i.test(e.key);
    if (!shortcut && settings && e.target.closest?.(settings)) return;
    if (key && e.key === 'Tab') {
      e.stopImmediatePropagation();
      return;
    }
    e.stopImmediatePropagation();
    if (e.cancelable) e.preventDefault();
    if (e.type === 'pointermove') {
      const target = identify(e.target)?.el || null;
      if (hovered !== target) { hovered = target; refresh(); }
      return;
    }
    if (e.type === 'pointerout' && !e.relatedTarget) {
      hovered = null;
      refresh();
    }
    const cite = e.type === 'dblclick' && e.button === 0;
    if (cite || e.type === 'pointerdown' || (e.type === 'click' && e.detail === 0) ||
        (e.type === 'keydown' && !e.repeat && ['Enter',' '].includes(e.key))) {
      pickControl(e.target,cite,e);
    }
  }
  function pickControl(target,cite,e) {
    let hit = identify(target);
    if (!hit) return false;
    if (!explicit(hit.id)) hit = findControl(null, hit.el);
    if (!hit) return false;
    preview = null;
    selected = hit.el;
    lastPick = hit;
    hovered = null;
    refresh();
    // Native disabled form controls receive pointerdown but can suppress dblclick.
    if (e?.type === 'pointerdown') {
      const prior = disabledPress;
      disabledPress = e.button === 0 && e.target.closest(':disabled') ?
        {el:hit.el, time:e.timeStamp, x:e.clientX, y:e.clientY} : null;
      if (disabledPress && prior?.el === hit.el && e.timeStamp - prior.time < 450 &&
          Math.hypot(e.clientX - prior.x, e.clientY - prior.y) <= 5) {
        cite = true;
        disabledPress = null;
      }
    }
    const info = details(hit);
    send(cite ? 'cite-control' : 'pick', info);
    return true;
  }
  function citeHovered() {
    // A keypress targets the focused element, which can differ from the control under the pointer.
    const path = document.querySelectorAll(':hover');
    if (!pickControl(path[path.length-1],true)) send('cite-current');
  }
  function describeArea(left, top, right, bottom) {
    const cx = (left + right) / 2, cy = (top + bottom) / 2;
    const privateFields = 'input,textarea,[contenteditable],[role="textbox"],[role="searchbox"]';
    const safe = el => !el.closest(privateFields) && !el.querySelector(privateFields) &&
      !el.matches('img,canvas,[data-board]');
    const center = identify(document.elementFromPoint(cx, cy));
    let label = center && safe(center.el) ? citationLabel(center) : '';
    const table = [], other = [], empty = [];
    let column, rowName, value, middle;
    for (const hit of identifiedControls()) {
      const {el, id} = hit;
      const r = el.getBoundingClientRect();
      const x1 = Math.max(r.left, left), x2 = Math.min(r.right, right);
      const y1 = Math.max(r.top, top), y2 = Math.min(r.bottom, bottom);
      if (x1 >= x2 || y1 >= y2 || !safe(el)) continue;
      const header = el.matches('th,[role="columnheader"]');
      const name = el.matches('[role="rowheader"],th[scope="row"],[role="row"] button[aria-pressed]');
      const cell = el.matches('td,[role="cell"],[role="gridcell"],[data-field]');
      if (!header && !name && !cell && !el.matches(controls)) continue;
      const atColumn = header && el.hasAttribute('data-column') && x1 <= cx && cx < x2;
      // Use the painted element to exclude scrolled columns behind frozen cells and dialogs.
      const visible = document.elementFromPoint(atColumn ? cx : (x1+x2)/2, (y1+y2)/2);
      if (!el.contains(visible)) continue;
      const caption = header ? text(el) || el.getAttribute('aria-label') : citationLabel(hit);
      if (!caption) continue;
      const item = {id, label:caption};
      if (atColumn) { column = item; label = caption; }
      if (name) rowName ??= item;
      if (cell && /(?:^|·\s*)[—–-]$/.test(caption)) {
        empty.push(item);
        continue;
      }
      if (cell) value ??= item;
      if (el === center?.el) middle = item;
      (header || name || cell ? table : other).push(item);
    }
    // Retain a row, a value and the center even in a wide table. The same operation
    // can represent distinct columns or records, so deduplicate by both ID and label.
    const hits = [];
    for (const item of [column, rowName, value, middle, ...table, ...other, ...empty]) {
      if (!item || hits.some(h => h.id === item.id && h.label === item.label)) continue;
      hits.push(item);
      if (hits.length === 8) break;
    }
    return {label:label || hits[0]?.label || '', hits};
  }
  const events = [
    'pointerdown','pointerup','pointermove','pointerover','pointerout','pointerenter','pointerleave',
    'mousedown','mouseup','mousemove','mouseover','mouseout','mouseenter','mouseleave',
    'click','dblclick','contextmenu','auxclick','dragstart','dragover','drop','selectstart',
    'keydown','keyup','keypress','beforeinput','input','change','submit','reset',
    'paste','cut','focusin','focusout','focus','blur'
  ];
  for (const type of events) window.addEventListener(type, intercept, true);
  window.addEventListener('scroll', refresh, true);
  window.addEventListener('resize', () => requestAnimationFrame(refresh));
  window.addEventListener('message', (e) => {
    if (e.source !== parent || e.origin !== origin || e.data?.channel !== 'interactive-prd/1') return;
    if (e.data.type === 'pan-enabled') {
      canPan = e.data.enabled === true;
      if (!canPan) releasePan();
      return;
    }
    if (e.data.type === 'check-refresh') {
      send('refresh-state', { dirty:hasUnsavedChanges?.() !== false });
      return;
    }
    if (e.data.type === 'apply-view') {
      const { requestId, view } = e.data;
      if (!Number.isSafeInteger(requestId) && !(typeof requestId === 'string' && requestId.trim())) return;
      const reply = (ok, message) => send('view-result', { requestId, ok, message });
      if (!allowViews) return reply(false, '离线页面无法应用视图，请从「启动交互式PRD.cmd」打开后再试。');
      if (!applyView) return reply(false, '当前原型不支持应用表格视图。');
      if (!view || typeof view !== 'object' || Array.isArray(view)) return reply(false, '表格视图格式无效。');
      let result;
      try {
        result = applyView(view);
      } catch {
        return reply(false, '应用表格视图失败，请检查当前项目和表格状态。');
      }
      if (typeof result?.ok !== 'boolean' || typeof result.message !== 'string')
        return reply(false, '当前原型不支持应用表格视图。');
      reply(result.ok, result.message);
      if (result.ok) report();
      return;
    }
    if (e.data.type === 'mode') {
      inspecting = e.data.inspect === true;
      document.documentElement.toggleAttribute('data-prd-inspect', inspecting);
      clear();
      send('mode', { inspect:inspecting });
    }
    if (e.data.type === 'clear') clear();
    if (e.data.type === 'cite-hover' && inspecting) return citeHovered();
    if (e.data.type === 'preview' && inspecting) {
      const {id} = e.data;
      const hit = explicit(id) && findControl(id);
      preview = hit ? hit.elements || hit.el : null;
      if (hit) hit.el.scrollIntoView({block:'nearest',inline:'nearest'});
      else if (id) send('preview-missing',{id});
      refresh();
      return;
    }
    if (e.data.type === 'describe-area' && inspecting && typeof e.data.id === 'string') {
      const {id,footer} = e.data;
      if (!/^area-[a-z0-9]+(?:-[0-9]{1,5}){4}$/.test(id)) return;
      const [x,y,w,h] = id.split('-').slice(-4).map(Number);
      const height = innerHeight - (Number.isFinite(footer) ? footer : 0);
      if (!w || !h || x+w > 10000 || y+h > 10000 || height <= 0) return;
      const area = describeArea(x*innerWidth/10000, y*height/10000, (x+w)*innerWidth/10000, (y+h)*height/10000);
      send('area-description',{id,...area,context:context?.() || {}});
    }
    if (e.data.type === 'locate' && inspecting) {
      clear();
      const hit = findControl(e.data.id, null, e.data.referenceLabel);
      if (hit) {
        selected = hit.elements || hit.el;
        if (e.data.referenceLabel) lastPick = hit;
        hit.el.scrollIntoView({ block:'nearest', inline:'nearest' });
        refresh();
        send('located', details(hit));
        return;
      }
      send('missing', { id:e.data.id });
    }
  });
  document.addEventListener('DOMContentLoaded', () => {
    const style = document.createElement('style');
    style.textContent = 'html[data-prd-inspect] body * { cursor:crosshair !important; }';
    document.head.append(style);
    onReady?.(() => { clear(); report(); });
    send('ready', { context:context?.() || {}, build:window.PRD_BUILD });
  }, {once:true});
};
