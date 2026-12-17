// A review version closes only on an explicit user action. The project ID and import key stay fixed.
window.installPrdVersions = function installPrdVersions(options) {
  'use strict';
  const {$,element,button,icon,notify,book,embedded,download,read,getBuild,currentVersion,delta,
    versionControls,snapshot,commit,project} = options;

  // Large standalone HTML files stay outside localStorage and never come from imported JSON.
  function archiveFile(action,key,blob) {
    return new Promise((resolve,reject) => {
      const fail = () => reject(Error('无法访问原型快照，请检查浏览器存储空间和权限。'));
      const request = indexedDB.open('interactive-prd/snapshots/' + book.id + '/' + book.version,1);
      request.onupgradeneeded = () => request.result.createObjectStore('pages');
      request.onerror = fail;
      request.onsuccess = () => {
        const db = request.result;
        try {
          const tx = db.transaction('pages', action === 'get' ? 'readonly' : 'readwrite');
          const pages = tx.objectStore('pages');
          const op = action === 'add' ? pages.add(blob,key) : pages[action](key);
          tx.oncomplete = () => resolve(op.result);
          tx.onabort = fail;
        } catch { fail(); }
        finally { db.close(); }
      };
    });
  }

  const dialog = document.createElement('dialog');
  dialog.id = 'versions';
  dialog.setAttribute('aria-labelledby','versionTitle');
  dialog.innerHTML = `
    <div class="title"><h2 id="versionTitle">原型版本</h2>
      <button id="closeVersions" aria-label="关闭版本记录">${icon('close')}</button></div>
    <section id="versionOverview">
      <div class="versionHeader">
        <div><small>当前版本</small><h3 id="currentEdition"></h3></div>
        <button id="newVersion" class="primary">新建版本</button>
      </div>
      <div id="currentSummary"></div>
      <h3 class="historyTitle">历史版本 <small id="historyCount"></small></h3>
      <div id="versionHistory"></div>
      <details id="projectLogs" hidden><summary></summary><div></div></details>
    </section>
    <form id="versionForm" hidden>
      <p id="closingSummary"></p>
      <label>新版本号<input id="nextVersion" maxlength="32" autocomplete="off" required /></label>
      <label>本版决定与原因 <small>选填，随当前版归档</small>
        <textarea id="versionNote" maxlength="1200" rows="3" placeholder="例如，保留右键入口，去掉重复的底部按钮。"></textarea>
      </label>
      <label id="decisionWhen" hidden>决定时间 <small>留空使用创建版本的时间</small>
        <input type="datetime-local" id="decisionTime" />
      </label>
      <label class="snapshotChoice"><input type="checkbox" id="keepSnapshot" /> 保存本版可交互原型快照</label>
      <small id="snapshotHelp">快照保存在当前浏览器。JSON 备份包含版本记录，快照需单独下载。</small>
      <div class="end"><button type="button" id="cancelVersion">取消</button>
        <button type="submit" id="createVersion" class="primary">创建版本</button></div>
    </form>
    <p id="versionError" role="alert" hidden></p>`;
  document.body.append(dialog);
  if (project) $('snapshotHelp').textContent = project.online ?
    '创建后自动写入项目。快照随 versions 文件夹一起迁移。' :
    '离线改动只保存在本机。请导出 JSON 并在本机服务中导入，或直接使用本机服务新建版本。';
  const versionButton = $('version');
  versionButton.hidden = false;
  $('newVersion').hidden = embedded;
  const label = name => /^\d/.test(name) ? 'V' + name : name;
  const time = text => text ? new Date(text).toLocaleString('zh-CN',{hour12:false}) : '';
  const total = row => [row.controls.length && row.controls.length + ' 个控件有改动',
    row.logs.length && row.logs.length + ' 条原型变更'].filter(Boolean).join(' · ') || '0 项改动';
  const normalize = text => text.trim().toLowerCase().replace(/^v(?=\d)/,'');
  const used = name => [book.version,...read().editions.map(row => row.next)].some(s => normalize(s) === normalize(name));
  function suggest() {
    const name = currentVersion();
    const suffix = name.match(/\d+$/);
    if (!suffix || suffix[0].length > 12) return '';
    let number = Number(suffix[0]), next;
    do {
      next = name.slice(0,suffix.index) + String(++number).padStart(suffix[0].length,'0');
    } while (used(next));
    return next.length <= 32 ? next : '';
  }
  function logChanges() {
    if (embedded) return book.currentLogs || [];
    const build = getBuild(), base = read().versionBase;
    if (!base || !build) return [];
    const seen = new Set(base.seen);
    const logs = build.entries.filter(e => !seen.has(e.signature)).map(e => ({title:e.key.split('/').pop().replace(/\.md$/,''),summary:e.summary,time:e.time,detail:e.key}));
    if (!logs.length && base.hash !== build.hash) {
      logs.push({title:'原型文件已更新',summary:'没有对应的新日志，请在新建版本时补充决定。',time:'',detail:''});
    }
    return logs;
  }
  function update() {
    const name = label(currentVersion()), count = delta().length, logs = logChanges().length;
    $('versionName').textContent = name;
    $('versionCount').textContent = logs ? count + ' 控件 · ' + logs + ' 记录' : count + ' 项';
    versionButton.title = '当前版本 ' + name + ' · 查看改动、新建版本和历史记录';
  }
  function error(message = '') {
    $('versionError').textContent = message;
    $('versionError').hidden = !message;
  }
  function formatChange(c,log) {
    const stamp = log ? c.time : time(c.time);
    return c.title + (stamp ? ' · ' + (log ? '日志更新 ' : '修改 ') + stamp : '');
  }
  function summary(row) {
    const lines = [book.title + ' · ' + label(row.name) + ' · ' + total(row)];
    if (row.time) lines.push('归档时间　' + time(row.time));
    if (row.note) lines.push('决定时间　' + time(row.decidedAt || row.time),'决定与原因　' + row.note);
    for (const [entries,log] of [[row.logs,true],[row.controls,false]]) {
      for (const c of entries) lines.push('- ' + formatChange(c,log) + '　' + c.summary);
    }
    return lines.join('\n');
  }
  async function copy(row,action) {
    const content = summary(row);
    try {
      await navigator.clipboard.writeText(content);
      action.textContent = '已复制';
      setTimeout(() => action.textContent = '复制摘要',1800);
    } catch {
      $('copyTitle').textContent = '复制版本摘要';
      $('copyText').value = content;
      $('manualCopy').showModal();
      $('copyText').select();
    }
  }
  function renderSummary(target,row) {
    if (row.note) target.append(element('p','决定时间　' + time(row.decidedAt || row.time) + '\n' + row.note,'decision'));
    if (!row.controls.length && !row.logs.length && !row.note)
      target.append(element('p',row.time ? '本版没有记录到改动。' : '本版暂无改动。新建版本时会保存当前内容，下一版从 0 项开始。'));
    for (const [entries,log] of [[row.logs,true],[row.controls,false]]) {
      for (const c of entries) {
        const item = document.createElement('details');
        item.className = 'versionChange';
        const head = element('summary',formatChange(c,log));
        head.append(element('span',c.summary));
        item.append(head,element('p',c.detail || c.summary));
        target.append(item);
      }
    }
    const rest = [...target.querySelectorAll('.versionChange')].slice(4);
    if (rest.length) {
      const more = element('details','','moreChanges');
      more.append(element('summary','其余 ' + rest.length + ' 项改动'),...rest);
      target.append(more);
    }
    const actions = element('div','','versionActions');
    if (row.controls.length || row.logs.length || row.note)
      actions.append(button('复制摘要',e => copy(row,e.currentTarget)));
    if (row.document) actions.append(button('导出此版文档',() => {
      dialog.close();
      options.exportVersion(row.name);
    }));
    const offlineFile = project?.disk(row.snapshot) && location.protocol === 'file:';
    if (row.snapshot && !embedded) actions.append(button(offlineFile ? '打开当时的原型' : '下载当时的原型',async () => {
      error();
      try {
        if (project?.disk(row.snapshot)) {
          const link = document.createElement('a');
          link.href = './versions/' + row.snapshot + '.html';
          if (offlineFile) {
            link.target = '_blank';
            link.rel = 'noopener';
          } else link.download = 'prototype-' + row.name.replace(/[^\p{L}\p{N}._-]/gu,'_') + '.html';
          link.click();
          return;
        }
        const file = await archiveFile('get',row.snapshot);
        if (!file) return error('当前浏览器没有这份快照，请在创建版本的浏览器下载。');
        download(file,'prototype-' + row.name.replace(/[^\p{L}\p{N}._-]/gu,'_') + '.html','text/html');
      } catch (err) { error(err.message); }
    }));
    if (actions.childElementCount) target.append(actions);
  }

  let current, expectedRevision, expectedBuild, saving = false;
  function form(on) {
    error();
    $('versionTitle').textContent = on ? '新建版本' : '原型版本';
    $('versionOverview').hidden = on;
    $('versionForm').hidden = !on;
    dialog.scrollTop = 0;
    if (!on) return;
    $('closingSummary').textContent = '将 ' + label(current.name) + '（' + total(current) +
      '）存入历史版本。新版本沿用当前原型和 PRD，改动从 0 项开始。';
    $('nextVersion').value = suggest();
    $('versionNote').value = '';
    $('decisionTime').value = '';
    $('decisionWhen').hidden = true;
    $('keepSnapshot').checked = !!book.pack;
    $('keepSnapshot').disabled = !book.pack;
    $('nextVersion').focus();
    $('nextVersion').select();
  }
  function open(create = false) {
    const state = read();
    expectedRevision = state.revision;
    expectedBuild = getBuild();
    current = {name:currentVersion(),controls:versionControls(),logs:logChanges()};
    $('currentEdition').textContent = label(current.name) + ' · ' + total(current);
    const started = state.editions.at(-1)?.time;
    if (started) $('currentEdition').append(element('small','开始于 ' + time(started)));
    $('currentSummary').replaceChildren();
    renderSummary($('currentSummary'),current);
    const history = $('versionHistory');
    history.replaceChildren();
    $('historyCount').textContent = state.editions.length;
    if (!state.editions.length) history.append(element('p','新建版本后，上一版的改动和决定会保留在这里。'));
    for (const row of [...state.editions].reverse()) {
      const item = document.createElement('details');
      item.className = 'edition';
      const head = element('summary',label(row.name) + ' · ' + total(row));
      head.append(element('small','归档于 ' + time(row.time)));
      item.append(head);
      item.ontoggle = () => {
        if (!item.open || item.childElementCount > 1) return;
        const body = element('div');
        renderSummary(body,row);
        item.append(body);
      };
      history.append(item);
    }
    const logs = $('projectLogs'), entries = !embedded && getBuild()?.entries;
    logs.hidden = !entries?.length;
    if (entries?.length) {
      logs.querySelector('summary').textContent = '开发日志 · ' + entries.length;
      const list = logs.querySelector('div');
      list.replaceChildren();
      for (const row of entries) {
        const link = element('a',row.summary);
        if (/^\d{4}-\d\d-\d\d\/[\w\u4e00-\u9fff-]+\.md$/.test(row.key)) {
          link.href = './prototype/doc/开发日志/' + row.key;
          link.target = '_blank';
          link.rel = 'noopener';
        }
        list.append(element('small',row.time),link);
      }
    }
    dialog.showModal();
    form(create);
  }
  versionButton.onclick = () => open();
  $('closeVersions').onclick = () => dialog.close();
  $('newVersion').onclick = () => form(true);
  $('versionNote').oninput = () => { $('decisionWhen').hidden = !$('versionNote').value.trim(); };
  $('cancelVersion').onclick = () => form(false);
  dialog.oncancel = e => { if (saving) e.preventDefault(); };
  $('versionForm').onsubmit = async event => {
    event.preventDefault();
    if (saving || embedded) return;
    const next = $('nextVersion').value.trim();
    if (!next || used(next)) return error('请填写尚未使用的新版本号。');
    const row = {...current,next,note:$('versionNote').value.trim(),time:new Date().toISOString()};
    if (row.note) {
      const chosen = $('decisionTime').value;
      if (chosen && new Date(chosen) > new Date(row.time)) return error('决定时间不能晚于当前时间。');
      row.decidedAt = chosen ? new Date(chosen).toISOString() : row.time;
    }
    const keep = $('keepSnapshot').checked;
    error();
    saving = true;
    $('closeVersions').disabled = true;
    for (const input of event.target.elements) input.disabled = true;
    $('createVersion').textContent = '正在保存…';
    try {
      if (keep) {
        const file = await snapshot();
        const id = Array.from(crypto.getRandomValues(new Uint8Array(16)),n => n.toString(16).padStart(2,'0')).join('');
        if (project?.online) row.page = await file.text();
        else await archiveFile('add',id,file);
        row.snapshot = id;
      }
      const pages = row.page ? {[row.snapshot]:row.page} : {};
      delete row.page;
      await commit(row,expectedRevision,expectedBuild,pages);
      dialog.close();
      notify('已归档 ' + label(row.name) + '，当前版本 ' + label(next) + ' · 0 项改动');
    } catch (err) {
      if (row.snapshot && !project?.online) archiveFile('delete',row.snapshot).catch(() => {});
      error(err.message || '未保存版本，当前改动仍保留。');
    } finally {
      saving = false;
      $('closeVersions').disabled = false;
      for (const input of $('versionForm').elements) input.disabled = false;
      $('keepSnapshot').disabled = !book.pack;
      $('createVersion').textContent = '创建版本';
    }
  };
  update();
  return {update,open,logChanges,archive:id => archiveFile('get',id)};
};
