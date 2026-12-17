// Relationship previews and navigation never activate business actions.
window.installPrdInspector = function installPrdInspector(options) {
  'use strict';
  const {graph,read,select,preview,expandDetails,$,button,element,icon,changeFlag} = options;
  const {label} = graph;
  const panel = $('relations'), toggle = $('relToggle');
  const expanded = new Set(), expandedChildren = new Set();
  let selected;
  function tree(query, filter, changed) {
    const container = $('list');
    const all = graph.listControls();
    const search = !!query || filter !== 'all';
    const visible = search ? graph.listControls({query,status:filter === 'changes' ? 'all' : filter})
      .filter(row => filter !== 'changes' || changed(row.id)) : all;
    const nodes = new Map(all.map(row => [row.id,row]));
    const depths = new Map();
    for (const row of visible) {
      const parent = nodes.get(row.parentId);
      const depth = parent ? depths.get(parent.id) + 1 : 0;
      depths.set(row.id, depth);
      if (!search && parent && !expanded.has(parent.id)) {
        depths.set(row.id,Infinity);
        continue;
      }
      if (!search && !Number.isFinite(depth)) continue;
      const wrap = element('div','','treeLine');
      wrap.style.paddingLeft = (search ? 0 : Math.min(depth,5) * 13) + 'px';
      if (row.childCount && !search) {
        const fold = button('',() => {
          if (expanded.has(row.id)) expanded.delete(row.id);
          else expanded.add(row.id);
          const pos = container.scrollTop;
          container.replaceChildren();
          tree(query,filter,changed);
          container.scrollTop = pos;
        },'twisty');
        fold.innerHTML = icon('next');
        fold.setAttribute('aria-expanded',expanded.has(row.id));
        fold.setAttribute('aria-label',(expanded.has(row.id) ? '收起' : '展开') + row.title);
        wrap.append(fold);
      } else wrap.append(element('span','','twisty'));
      const link = button('',() => select(row.id,true),'item');
      const title = element('span',row.title);
      title.title = row.id;
      if (search && parent) title.append(element('small',parent.title,'treeParent'));
      link.append(title);
      if (changed(row.id)) link.append(changeFlag('改动'));
      else if (row.status === 'empty') link.append(element('small','未写','emptyNote'));
      link.append(element('small',label(row.kind)));
      wrap.append(link);
      container.append(wrap);
    }
    return visible.length;
  }

  function close() {
    if (panel.hidden) return;
    panel.hidden = true;
    preview('');
    toggle.textContent = '控件关系';
    toggle.setAttribute('aria-pressed',false);
  }
  function relationButton(key, text, cls) {
    const item = button(text, event => {
      if (event.detail > 1) return;
      panel.querySelector('[aria-pressed=true]')?.setAttribute('aria-pressed',false);
      item.setAttribute('aria-pressed',true);
      preview(key);
    },cls);
    item.title = key;
    item.setAttribute('aria-description','单击或按空格高亮，双击或按 Enter 查看说明');
    item.setAttribute('aria-pressed',false);
    item.ondblclick = () => select(key,false);
    item.onkeydown = event => {
      if (event.key !== 'Enter') return;
      event.preventDefault();
      select(key,false);
    };
    return item;
  }
  function render(id,title,kind) {
    selected = {id,title,kind};
    toggle.hidden = false;
    if (panel.hidden) return;
    const state = read(), data = graph.getControl(id);
    const node = data?.control || {id,title,kind:kind || 'unassigned',parentId:null,order:0};
    const nodes = new Map(state.structure.controls.map(row => [row.id,row]));
    const name = key => nodes.get(key)?.title || key;
    panel.replaceChildren();
    panel.scrollTop = 0;
    const line = element('div','','relationTop');
    line.append(element('small',label(node.kind) + ' · ' + id));
    panel.append(line);
    const section = text => panel.append(element('h3',text));
    const link = (key,caption,container = panel) => {
      const item = relationButton(key,'','relationLink');
      item.append(element('span',name(key)),element('small',caption || label(nodes.get(key)?.kind || '')));
      item.insertAdjacentHTML('beforeend',icon('next'));
      container.append(item);
    };
    if (data?.ancestors.length) {
      section('所属路径');
      const path = element('div','','ancestry');
      for (const parent of data.ancestors) {
        path.append(relationButton(parent.id,parent.title),element('small','/'));
      }
      path.append(element('span',node.title));
      panel.append(path);
    } else panel.append(element('p',nodes.has(id) ? '顶层控件' : '尚未记录此控件的所属页面。','quiet'));
    if (data?.children.length) {
      // listControls visits each parent before its children. Follow containment only.
      const family = new Set([id]), nested = [];
      for (const row of graph.listControls()) {
        if (!family.has(row.parentId)) continue;
        family.add(row.id);
        if (row.parentId !== id) nested.push(row);
      }
      const direct = data.children.length;
      section('包含控件 · ' + (nested.length ? '直接 ' + direct + ' 项，共 ' + (direct + nested.length) + ' 项' : direct));
      for (const child of data.children) link(child.id);
      if (nested.length) {
        const more = element('details','','nestedControls');
        more.append(element('summary','更深层的控件 · ' + nested.length));
        for (const row of nested) link(row.id,'属于 ' + name(row.parentId),more);
        more.open = expandedChildren.has(id);
        more.ontoggle = () => more.open ? expandedChildren.add(id) : expandedChildren.delete(id);
        panel.append(more);
      }
    }
    if (data?.incoming.length) {
      section('从哪里进入');
      for (const a of data.incoming) link(a.fromId,label(a.event) + ' · ' + label(a.action));
    }
    section('触发与数据流');
    if (!data?.interactions.length) panel.append(element('p','暂未记录触发动作。','quiet'));
    for (const a of data?.interactions || []) {
      const event = element('div','','reaction');
      event.append(element('strong',label(a.event) + ' → ' + label(a.action)));
      if (a.condition) event.append(element('p',a.condition));
      panel.append(event);
      if (a.toId) link(a.toId,'目标');
      for (const flow of data.flows.filter(f => f.interactionId === a.id)) {
        const info = element('dl','','flowInfo');
        for (const [key,caption] of [['inputs','输入'],['reads','读取'],['writes','写入'],['onError','异常']]) {
          const value = flow[key];
          if (value.length) info.append(element('dt',caption),element('dd',Array.isArray(value) ? value.join('、') : value));
        }
        panel.append(info);
        for (const out of flow.outputs) link(out.controlId,'影响 · ' + (out.fields.join('、') || '视图'));
      }
    }
    if (data?.upstream.length) {
      section('受哪些控件影响');
      for (const f of data.upstream) link(f.fromId,f.outputs.find(o => o.controlId === id).fields.join('、') || '视图');
    }
    section('修改记录');
    const history = state.history.filter(item => item.ids.includes(id) || ['基线','导入'].includes(item.action));
    if (!history.length) panel.append(element('p','暂无修改记录。','quiet'));
    for (const h of history.reverse()) {
      panel.append(element('p','r' + h.revision + ' · ' + h.action + '　' + new Date(h.time).toLocaleString('zh-CN'),'quiet'));
    }
  }
  toggle.onclick = () => {
    if (!panel.hidden) return expandDetails(true);
    $('detailBody').hidden = true;
    $('detailToggle').setAttribute('aria-expanded',false);
    $('detailToggle').title = '展开控件详情 · ' + selected.title;
    toggle.setAttribute('aria-pressed',true);
    toggle.textContent = '返回说明';
    panel.hidden = false;
    preview('');
    render(selected.id,selected.title,selected.kind);
  };

  return {tree,render,close};
};
