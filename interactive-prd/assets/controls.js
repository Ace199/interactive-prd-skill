// Kept self-contained so HTML exports can embed this function verbatim.
window.createPrdControls = function createPrdControls(book, read) {
  'use strict';
  const empty = { controls:[], interactions:[], flows:[] };
  const labels = {
    page:'页面', navigation:'导航', button:'按钮', panel:'面板', field:'字段', table:'表格',
    row:'表格行', select:'选择器', dialog:'弹窗', input:'输入', column:'列', tab:'页签',
    menu:'菜单', toolbar:'工具栏', list:'列表', unassigned:'待归类', area:'框选区域',
    click:'点击', change:'变更', dblclick:'双击', contextmenu:'右键', submit:'提交', drop:'拖放',
    open:'打开', refresh:'刷新', update:'更新', save:'保存', close:'关闭', toggle:'切换',
    navigate:'跳转', undo:'撤销', redo:'重做'
  };
  const label = type => Object.hasOwn(labels, type) ? labels[type] : type;
  const byId = (a, b) => a.id < b.id ? -1 : a.id > b.id ? 1 : 0;
  const validId = id => typeof id === 'string' && /^[a-z][a-z0-9-]{0,79}$/.test(id) &&
    !Object.hasOwn(Object.prototype, id);

  function invalid(path, message) {
    throw Object.assign(new Error(path + ' ' + message), { code:'INVALID_REFERENCE', path });
  }

  function text(value, path, limit, optional = false) {
    if (typeof value !== 'string' || value.length > limit || (!optional && !value.trim())) {
      invalid(path, '应为' + (optional ? '不超过 ' : '长度 1 至 ') + limit + ' 字的文本');
    }
    return value.trim();
  }

  function array(data, path, limit) {
    if (!Array.isArray(data) || data.length > limit) invalid(path, '应为不超过 ' + limit + ' 项的数组');
    return data;
  }

  function fields(data, path) {
    const names = new Set();
    return Array.from(array(data, path, 256), (value, index) => {
      const key = path + '[' + index + ']';
      const name = text(value, key, 300);
      if (names.has(name)) invalid(key, '字段重复');
      names.add(name);
      return name;
    });
  }

  function validate(structure) {
    const controlIds = new Set(), interactionIds = new Set();
    function rows(name, ids, clean) {
      return Array.from(array(structure?.[name], name, 10000), (row, index) => {
        const path = name + '[' + index + ']';
        if (!row || typeof row !== 'object' || Array.isArray(row)) invalid(path, '应为对象');
        if (!validId(row.id) || ids.has(row.id)) invalid(path + '.id', '编号非法或重复');
        ids.add(row.id);
        return { id:row.id, ...clean(row, path) };
      });
    }
    function ref(id, path, ids = controlIds) {
      if (!ids.has(id)) invalid(path, '引用的编号不存在');
      return id;
    }
    if (!structure || typeof structure !== 'object' || Array.isArray(structure)) invalid('structure', '应为对象');
    const controls = rows('controls', controlIds, (row, path) => {
      if (!Number.isSafeInteger(row.order) || row.order < 0) invalid(path + '.order', '应为非负整数');
      return {
        parentId:row.parentId, kind:text(row.kind, path + '.kind', 100),
        title:text(row.title, path + '.title', 300), order:row.order
      };
    });

    // Forward references are valid. Only containment must be acyclic.
    const parents = new Map(controls.map(({id, parentId}, i) => [
      id, parentId === null ? null : ref(parentId, 'controls[' + i + '].parentId')
    ]));
    const done = new Set();
    controls.forEach((control, i) => {
      const path = new Set();
      for (let id = control.id; id !== null && !done.has(id); id = parents.get(id)) {
        if (path.has(id)) invalid('controls[' + i + '].parentId', '存在循环归属');
        path.add(id);
      }
      for (const id of path) done.add(id);
    });

    const interactions = rows('interactions', interactionIds, (row, path) => ({
      fromId:ref(row.fromId, path + '.fromId'), event:text(row.event, path + '.event', 100),
      action:text(row.action, path + '.action', 300),
      toId:row.toId === null ? null : ref(row.toId, path + '.toId'),
      condition:text(row.condition, path + '.condition', 4000, true)
    }));
    const flows = rows('flows', new Set(), (row, path) => {
      const targets = new Set();
      return {
        interactionId:ref(row.interactionId, path + '.interactionId', interactionIds),
        inputs:fields(row.inputs, path + '.inputs'), reads:fields(row.reads, path + '.reads'),
        writes:fields(row.writes, path + '.writes'),
        outputs:Array.from(array(row.outputs, path + '.outputs', 256), (output, i) => {
          const key = path + '.outputs[' + i + ']';
          if (!output || typeof output !== 'object' || Array.isArray(output)) invalid(key, '应为对象');
          const controlId = ref(output.controlId, key + '.controlId');
          if (targets.has(controlId)) invalid(key + '.controlId', '输出控件重复');
          targets.add(controlId);
          return { controlId, fields:fields(output.fields, key + '.fields') };
        }),
        onError:text(row.onError, path + '.onError', 4000, true)
      };
    });
    return { controls, interactions, flows };
  }

  // The reader replaces a snapshot on save. Keep just one index for each side.
  const cache = new Map(), noItems = {};
  const copy = value => JSON.parse(JSON.stringify(value));
  function index(records, base) {
    const structure = (base ? records.baseStructure : records.structure) ?? book.structure ?? empty;
    const items = (base ? records.base : records.items) ?? noItems;
    const saved = cache.get(!!base);
    if (saved?.records === records && saved.structure === structure && saved.items === items &&
        saved.revision === records.revision) return saved;
    const graph = validate(structure);
    const nodes = new Map(), roots = [];
    function add(control) {
      nodes.set(control.id, { control, children:[], interactions:[], incoming:[], flows:[], upstream:[] });
    }
    graph.controls.forEach(add);
    const explicit = new Set(nodes.keys());
    for (const [id, item] of Object.entries(items)) {
      if (!nodes.has(id) && validId(id)) add({
        id, parentId:null, kind:id.startsWith('area-') ? 'area' : 'unassigned',
        title:item.title || id, order:Number.MAX_SAFE_INTEGER
      });
    }
    const siblings = parentId => parentId === null ? roots : nodes.get(parentId).children;
    for (const {control} of nodes.values()) siblings(control.parentId).push(control);
    const byOrder = (a, b) => a.order - b.order || byId(a, b);
    roots.sort(byOrder);
    for (const node of nodes.values()) node.children.sort(byOrder);

    const owners = new Map();
    for (const action of graph.interactions.sort(byId)) {
      owners.set(action.id, action.fromId);
      nodes.get(action.fromId).interactions.push(action);
      if (action.toId !== null) nodes.get(action.toId).incoming.push(action);
    }
    for (const flow of graph.flows.sort(byId)) {
      const fromId = owners.get(flow.interactionId);
      const linked = { ...flow, fromId };
      nodes.get(fromId).flows.push(linked);
      for (const {controlId} of flow.outputs) nodes.get(controlId).upstream.push(linked);
    }
    const value = { records, structure, revision:records.revision, items, nodes, roots, explicit };
    cache.set(!!base, value);
    return value;
  }

  function getControl(id, base = false) {
    const { nodes, items } = index(read(), base);
    const node = nodes.get(id);
    if (!node) return null;
    const ancestors = [];
    for (let p = node.control.parentId; p !== null; p = nodes.get(p).control.parentId) {
      ancestors.push(nodes.get(p).control);
    }
    // Sources always come from the project, even for imported notes.
    const sources = (book.sources || []).filter(s => s.controlId === id)
      .map(s => ({id:s.id, controlId:id, ref:s.ref, locator:s.locator || ''}));
    const source = book.items?.[id]?.source;
    if (!sources.length && source) sources.push({ id:'source-' + id, controlId:id, ref:source, locator:'' });
    const note = Object.hasOwn(items, id) ? { ...items[id], controlId:id, source:source || '' } : null;
    return copy({ ...node, ancestors:ancestors.reverse(), note, sources });
  }

  function listControls({ parentId, query = '', status } = {}, base = false) {
    const { nodes, roots, items } = index(read(), base);
    const start = parentId == null ? roots : nodes.get(parentId)?.children || [];
    const stack = start.slice().reverse(), result = [];
    const term = query.trim().toLowerCase();
    while (stack.length) {
      const control = stack.pop();
      const { children } = nodes.get(control.id);
      if (parentId === undefined) {
        for (let i = children.length - 1; i >= 0; i--) stack.push(children[i]);
      }
      const item = items[control.id];
      const state = item?.status || 'empty';
      if (status && status !== 'all' && state !== status) continue;
      if (term && ![control.id, control.title, control.kind, label(control.kind), ...Object.values(item || {})]
        .some(value => String(value).toLowerCase().includes(term))) continue;
      result.push({ ...control, childCount:children.length, status:state });
    }
    return result;
  }

  function diff() {
    const records = read();
    const previous = index(records, true);
    const current = index(records, false);
    function snapshot(side, id) {
      if (!side.explicit.has(id)) return null;
      const { control, interactions, flows } = side.nodes.get(id);
      return { control, interactions, flows };
    }
    const changes = [];
    for (const id of new Set([...previous.explicit, ...current.explicit])) {
      const before = snapshot(previous, id), after = snapshot(current, id);
      if (JSON.stringify(before) === JSON.stringify(after)) continue;
      const affected = new Set();
      for (const part of [before, after]) {
        if (!part) continue;
        if (before?.control.parentId !== after?.control.parentId) affected.add(part.control.parentId);
        for (const action of part.interactions) affected.add(action.toId);
        for (const flow of part.flows) for (const output of flow.outputs) affected.add(output.controlId);
      }
      affected.delete(null);
      affected.delete(id);
      const kind = !before ? 'added' : !after ? 'removed' : 'modified';
      changes.push({ id, kind, before, after, affectedIds:[...affected] });
    }
    return copy(changes);
  }

  const allIds = (base = false) => listControls({}, base).map(control => control.id);
  return { validate, getControl, listControls, diff, allIds, label };
};
