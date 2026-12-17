// Use the local runtime catalog or explicitly supplied, trusted metadata scripts.
import { existsSync, readFileSync } from 'node:fs';
import { parseArgs } from 'node:util';
import vm from 'node:vm';

const { values, positionals } = parseArgs({
  options: { object:{type:'string',multiple:true}, baseline:{type:'string'}, json:{type:'boolean'} },
  allowPositionals:true
});
const catalog = new URL('project-data.js',import.meta.url);
const files = positionals.length ? positionals : [catalog, 'prd/runtime/project-data.js',
  'runtime/project-data.js', '../runtime/project-data.js'].filter(file => existsSync(file)).slice(0,1);
if (!files.length) throw Error('找不到项目资料，请从工作区运行 runtime/check.mjs 或显式指定资料脚本。');
const context = vm.createContext({window:{}});
for (const file of [new URL('controls.js',import.meta.url), ...files]) {
  vm.runInContext(readFileSync(file,'utf8'), context, {filename:String(file), timeout:5000});
}
const book = context.window.PRD_DATA;
if (!book?.id || !book.version || !book.items || !book.structure) throw Error('缺少项目、版本、说明或结构。');
const graph = context.window.createPrdControls(book, () => book);
const structure = graph.validate(book.structure);
const {controls, interactions, flows} = structure;
const nodes = new Map(controls.map(c => [c.id,c]));
const triggers = new Map(interactions.map(a => [a.id,a]));
const sources = new Set(interactions.map(a => a.fromId));
const notes = Object.keys(book.items);
const missing = controls.filter(c => !Object.hasOwn(book.items,c.id)).map(c => c.id);
const report = {
  project:book.id, version:book.version,
  counts:{controls:controls.length, interactions:interactions.length, flows:flows.length, notes:notes.length},
  unassignedNotes:notes.filter(id => !nodes.has(id)),
  triggersWithoutNote:missing.filter(id => sources.has(id)),
  otherNodesWithoutNote:missing.filter(id => !sources.has(id)),
  notesWithoutAcceptance:notes.filter(id => !book.items[id].check?.trim()),
  notesWithoutSource:notes.filter(id => !graph.getControl(id)?.sources.some(s => s.ref?.trim()))
};
if (values.baseline) {
  const old = JSON.parse(readFileSync(values.baseline,'utf8').replace(/^\uFEFF/,''));
  if (old.id !== book.id || old.schema !== 2 || !old.version || !old.structure || !old.items) {
    throw Error('请选择同项目的 schema 2 说明备份。');
  }
  const base = graph.validate(old.structure);
  report.baselineVersion = old.version;
  report.scope = {};
  for (const kind of ['controls','interactions','flows']) {
    const previous = new Map(base[kind].map(row => [row.id,JSON.stringify(row)]));
    const current = new Map(structure[kind].map(row => [row.id,JSON.stringify(row)]));
    report.scope[kind] = {
      added:[...current.keys()].filter(id => !previous.has(id)),
      removed:[...previous.keys()].filter(id => !current.has(id)),
      modified:[...current.keys()].filter(id => previous.has(id) && previous.get(id) !== current.get(id))
    };
  }
  const fields = ['title','group','purpose','rule','limits','motion','check','status','source'];
  report.changedNotes = [...new Set([...Object.keys(old.items),...notes])].filter(id =>
    fields.some(key => old.items[id]?.[key] !== book.items[id]?.[key]));
}
if (values.object !== undefined) {
  const terms = values.object.map(term => term.trim().toLowerCase());
  if (terms.includes('')) throw Error('请指定控件编号、名称或数据字段。');
  const matches = value => terms.some(term => value?.toLowerCase().includes(term));
  const related = id => matches(id) || matches(nodes.get(id)?.title);
  report.matchingNodes = controls.filter(c => related(c.id)).map(c => c.id);
  report.matches = [];
  for (const flow of flows) {
    const action = triggers.get(flow.interactionId);
    const fields = [...flow.inputs,...flow.reads,...flow.writes];
    if (![action.fromId,action.toId].some(related) && !fields.some(matches) &&
        !flow.outputs.some(o => related(o.controlId) || o.fields.some(matches))) continue;
    report.matches.push({from:action.fromId, event:action.event, to:action.toId, ...flow});
  }
}
if (values.json) {
  console.log(JSON.stringify(report,null,2));
} else {
  const join = rows => rows.join('、') || '—';
  console.log(book.id,book.version,'· 结构有效 · 控件',controls.length,'· 交互',interactions.length,
    '· 数据流',flows.length,'· 说明',notes.length);
  console.log('待归类说明',join(report.unassignedNotes));
  console.log('触发交互但无独立说明',join(report.triggersWithoutNote));
  console.log('其余无说明节点',report.otherNodesWithoutNote.length,'· 缺验收',join(report.notesWithoutAcceptance),
    '· 缺来源',join(report.notesWithoutSource));
  if (report.scope) {
    console.log('与备份版本比较',report.baselineVersion);
    for (const [kind,d] of Object.entries(report.scope))
      console.log(kind,'新增',join(d.added),'移除',join(d.removed),'调整',join(d.modified));
    console.log('说明差异',join(report.changedNotes));
  }
  if (report.matches) {
    console.log('匹配控件',join(report.matchingNodes),'· 相关数据流',report.matches.length);
    for (const f of report.matches) {
      console.log(f.id, '·', f.from, f.event, '→', f.to || '—');
      console.log('  输入',join(f.inputs),'· 读',join(f.reads),'· 写',join(f.writes),
        '· 输出',join(f.outputs.map(o=>o.controlId+'('+join(o.fields)+')')));
    }
  }
  console.log('仅核对登记资料。请另验实际画面、身份和操作结果。');
}
