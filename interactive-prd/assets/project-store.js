// The reader always opens the project's committed data first. Browser records are optional drafts.
window.createPrdStore = function createPrdStore({button,notify,ask,book,read,archive,restore,refresh,legacyKey}) {
  const info = window.PRD_WORKSPACE;
  const online = location.protocol === 'http:' && location.hostname === '127.0.0.1';
  let pending, busy = false, dirty = false;
  const key = () => legacyKey + '/draft/' + info.etag;
  const disk = id => info.snapshots.includes(id);
  const cache = () => {
    try { return localStorage.getItem(key()); } catch { return null; }
  };
  let last = cache();
  try {
    const old = last || (!book.revision && localStorage.getItem(legacyKey));
    if (old) pending = restore(JSON.parse(old));
  } catch { notify('本机记录未通过校验，已保留项目资料。'); }

  function update() {
    button.hidden = false;
    button.disabled = busy;
    button.classList.toggle('pending',!!pending || dirty);
    button.textContent = busy ? '保存中…' : pending ? (last ? '恢复草稿' : '迁移本机资料') :
      dirty ? (online ? '保存到项目' : '本机草稿') : online ? '项目已保存' : '离线阅读';
    button.title = online ? '项目数据库 · requirements/prd.sqlite · r' + info.revision :
      '双击打开时只读项目文件，修改留在本机。点击查看如何保存。';
  }
  info.revision = book.revision;
  update();
  function guard() {
    if (busy) throw Error('正在保存到项目，请稍后重试。');
    if (last !== cache()) throw Error('其他窗口已修改本机草稿，请备份后刷新。');
    if (pending) throw Error('请先处理顶部的本机资料。');
  }
  function stage(records) {
    dirty = true;
    update();
    try {
      const json = JSON.stringify(records);
      localStorage.setItem(key(),json);
      last = json;
      return true;
    } catch { return false; }
  }
  async function files(records, supplied = {}) {
    const pages = {};
    for (const {snapshot:id} of records.editions) {
      if (!id || disk(id)) continue;
      const html = supplied[id] || await (await archive(id))?.text();
      if (!html) throw Error('缺少原型快照。请在原浏览器导出包含快照的 JSON 再导入。');
      pages[id] = html;
    }
    return pages;
  }
  async function save(records = read(), supplied) {
    guard();
    if (!online) throw Error('请通过本机服务保存项目。');
    if (records === read() && !dirty) return true;
    busy = true;
    update();
    try {
      const body = JSON.stringify({expected:info.etag,records,files:await files(records,supplied)});
      const response = await fetch('/api/save',{method:'POST',body,
        headers:{'Content-Type':'application/json','X-PRD-Project':'1'}});
      if (!response.ok) throw Error(response.status === 413 ? '快照过大，请减少本次导入的快照。' :
        (await response.text()).slice(0,150) || '项目未保存，请检查本机服务。');
      const saved = await response.json();
      if (last && last === cache()) {
        try { localStorage.removeItem(key()); } catch { /* previous revision has a separate key */ }
      }
      Object.assign(info,saved);
      last = cache();
      dirty = false;
      return true;
    } finally { busy = false; update(); }
  }
  async function mirror(format,content,quiet = false) {
    if (!online) return;
    try {
      const response = await fetch('/api/export',{method:'POST',body:content,
        headers:{'X-PRD-Project':'1','X-PRD-Format':format}});
      if (!response.ok) throw Error();
      const {path} = await response.json();
      if (!path) throw Error();
      if (!quiet) notify('交付副本已保存到 ' + path);
      return path;
    } catch {
      if (!quiet) notify('已请求浏览器下载，未能保存到项目的 exports 文件夹。');
    }
  }
  button.onclick = () => {
    if (pending) {
      const draft = pending;
      ask('恢复本机资料 r' + draft.revision + '？',
        '包含 ' + Object.keys(draft.items).length + ' 条说明和 ' + draft.editions.length +
        ' 个历史版本。先在页面核对，点击「保存到项目」后才会替换项目资料。旧浏览器记录会保留。',
        '预览本机资料',() => {
          pending = null;
          dirty = true;
          draft.revision = Math.max(draft.revision,info.revision + 1);
          refresh(draft);
          update();
        });
      // The user can keep the disk version without deleting the original browser record.
      document.getElementById('no').addEventListener('click',() => {
        pending = null;
        update();
      },{once:true});
    } else if (!online) {
      notify('双击启动交互式PRD.cmd 可写回项目。离线修改请先导出 JSON，再到服务页导入。');
    } else if (dirty) {
      save().then(() => notify('已保存到项目数据库，离线阅读页已更新。')).catch(e => notify(e.message));
    } else notify('项目资料 r' + info.revision + ' · requirements/prd.sqlite');
  };
  return {online,stage,guard,save,files,disk,mirror};
};
