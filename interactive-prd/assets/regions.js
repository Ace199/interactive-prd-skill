// 图片画板没有可绑定的 DOM 控件。区域坐标以不含底部设置栏的画板为准。
window.installPrdRegions = function installPrdRegions({shell, toggle, footer = 0, notify, pick}) {
  const style = document.createElement('style');
  style.textContent = `
    #shell { position:relative }
    .prdRegions { position:absolute; inset:0; z-index:2; overflow:hidden; pointer-events:none }
    .prdRegions.drawing { cursor:crosshair; pointer-events:auto; touch-action:none; user-select:none;
      box-shadow:inset 0 0 0 2px #82baff; background:#518ce209 }
    .prdRegions.drawing button { visibility:hidden }
    .prdRegions .regionBox { position:absolute; border-radius:4px; pointer-events:none;
      box-shadow:inset 0 0 0 1px #8cbcff,0 0 0 1px #102d5730 }
    .prdRegions .selected { background:#599bff24; box-shadow:inset 0 0 0 2px #75b4ff; z-index:1 }
    .prdRegions .cited { border:2px dashed #92caff; color:white; background:#599bff1a;
      box-shadow:0 0 0 1px #153b6866; z-index:1 }
    .prdRegions .cited span { position:absolute; left:-2px; bottom:calc(100% + 3px); padding:0 5px; border-radius:3px;
      font:600 11px/18px "Segoe UI",sans-serif; background:var(--blue); white-space:nowrap }
    .prdRegions .cited.focused { background:#76bfff48; border-style:solid }
    .prdRegions button { position:absolute; z-index:2; display:block; pointer-events:auto;
      transform:translateY(-100%); height:21px; max-width:min(132px,100%); overflow:hidden;
      text-overflow:ellipsis; font-size:11px; line-height:19px; padding:0 6px; border-radius:4px;
      background:#162a47; color:#deebff; border:1px solid #8cbcff }
    .prdRegions button:hover,.prdRegions button[aria-pressed=true] { color:white; background:var(--blue); z-index:3 }
    #areaPick[aria-pressed=true] { color:white; background:var(--blue); border-color:var(--blue) }
  `;
  document.head.append(style);
  const layer = document.createElement('div');
  layer.className = 'prdRegions';
  layer.style.bottom = footer + 'px';
  layer.hidden = true;
  shell.append(layer);

  const scale = 10000;
  const percent = value => value / 100 + '%';
  let prefix, drag;
  function pagePrefix(page) {
    let hash = 0xcbf29ce484222325n;
    for (const byte of new TextEncoder().encode(page.trim().replace(/\s+/g, ' '))) {
      hash = BigInt.asUintN(64, (hash ^ BigInt(byte)) * 0x100000001b3n);
    }
    return 'area-' + hash.toString(36) + '-';
  }
  function bounds(id) {
    if (!id.startsWith(prefix)) return null;
    const coords = id.slice(prefix.length);
    if (!/^\d{1,5}(-\d{1,5}){3}$/.test(coords)) return null;
    const [x,y,w,h] = coords.split('-').map(Number);
    return w && h && x+w <= scale && y+h <= scale ? [x,y,w,h] : null;
  }
  function position(node, [x,y,w,h]) {
    Object.assign(node.style, {left:percent(x), top:percent(y), width:percent(w), height:percent(h)});
  }
  function box(selected) {
    const node = document.createElement('div');
    node.className = selected ? 'regionBox selected' : 'regionBox';
    layer.append(node);
    return node;
  }
  function choose(id, label, [x,y,w,h], drawn = false) {
    pick({id, label, kind:'框选区域', note:'画板左 ' + percent(x) + '，上 ' + percent(y) +
      '，宽 ' + percent(w) + '，高 ' + percent(h)}, drawn);
  }
  function draw(id, title, coords, selected) {
    position(box(selected), coords);
    if (!title) return;
    const [x,y,,h] = coords;
    const label = document.createElement('button');
    label.type = 'button';
    label.textContent = label.title = title;
    label.setAttribute('aria-pressed', selected);
    label.style.left = 'clamp(0px,' + percent(x) + ',100% - 132px)';
    const anchor = y < 600 ? percent(y+h) + ' + 23px' : percent(y) + ' - 2px';
    label.style.top = 'clamp(21px,' + anchor + ',100%)';
    label.onclick = () => choose(id, title, coords);
    layer.append(label);
  }

  function drawing(on) {
    if (drag) {
      if (layer.hasPointerCapture(drag.pointer)) layer.releasePointerCapture(drag.pointer);
      drag.node.remove();
      drag = null;
    }
    layer.classList.toggle('drawing', on);
    toggle.setAttribute('aria-pressed', on);
    toggle.textContent = on ? '取消框选' : '框选区域';
    toggle.title = on ? '按 Esc 取消框选' : '在画板上拖动矩形，加入引用';
  }
  toggle.onclick = () => {
    if (layer.hidden) return;
    const on = !layer.classList.contains('drawing');
    drawing(on);
    if (on) notify('在左侧画板拖出矩形，按 Esc 取消。');
  };
  window.addEventListener('keydown', e => {
    if (e.key === 'Escape' && layer.classList.contains('drawing') && !document.querySelector('dialog[open]')) {
      e.preventDefault();
      drawing(false);
    }
  });
  function point(e) {
    const r = layer.getBoundingClientRect();
    const unit = n => Math.round(Math.min(1, Math.max(0,n)) * scale);
    return [unit((e.clientX-r.left)/r.width), unit((e.clientY-r.top)/r.height)];
  }
  layer.onpointerdown = e => {
    if (drag || e.button !== 0 || !layer.classList.contains('drawing')) return;
    e.preventDefault();
    layer.setPointerCapture(e.pointerId);
    drag = {pointer:e.pointerId, start:point(e), node:box(true)};
    position(drag.node, [...drag.start,0,0]);
  };
  layer.onpointermove = layer.onpointerup = e => {
    if (drag?.pointer !== e.pointerId) return;
    const [a,b] = drag.start, [x,y] = point(e);
    const coords = [Math.min(a,x), Math.min(b,y), Math.abs(x-a), Math.abs(y-b)];
    position(drag.node, coords);
    if (e.type !== 'pointerup') return;
    if (coords[2]*layer.clientWidth < 3*scale || coords[3]*layer.clientHeight < 3*scale) {
      drawing(true);
      notify('框选范围太小，请重新拖动。');
      return;
    }
    drawing(false);
    choose(prefix + coords.join('-'), '框选区域', coords, true);
  };
  layer.onpointercancel = layer.onlostpointercapture = e => {
    if (drag?.pointer === e.pointerId) drawing(false);
  };

  return function render({inspecting, context, items, active, references = [], focusId}) {
    drawing(false);
    layer.replaceChildren();
    toggle.hidden = layer.hidden = !inspecting || !context?.page;
    if (layer.hidden) return false;
    prefix = pagePrefix(context.page);
    for (const [id,item] of Object.entries(items)) {
      const coords = bounds(id);
      if (coords) draw(id, item.title, coords, id === active);
    }
    const selected = active && bounds(active);
    if (selected && !items[active]) draw(active, '', selected, true);
    for (const ref of references) {
      const coords = bounds(ref.id);
      if (!coords || ref.page !== context.page) continue;
      const node = box(false);
      node.classList.add('cited');
      node.classList.toggle('focused',ref.id === focusId);
      const badge = document.createElement('span');
      badge.textContent = ref.label.split(' · ')[0];
      if (coords[1] * layer.clientHeight < 22 * scale) {
        badge.style.bottom = 'auto';
        badge.style.top = 'calc(100% + 3px)';
      }
      if ((scale - coords[0]) * layer.clientWidth < 56 * scale) {
        badge.style.left = 'auto';
        badge.style.right = '-2px';
      }
      node.append(badge);
      position(node,coords);
    }
    return !!selected;
  };
};
