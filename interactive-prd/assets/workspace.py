"""Project-local SQLite store and portable read models for interactive PRDs (Python 3.9+)."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
from html import escape
import json
from pathlib import Path
import re
import runpy
import sqlite3
import tempfile

HERE = Path(__file__).resolve().parent
# Installed runtimes belong to their project. The standalone Skill runs against the
# caller's workspace, never a guessed ancestor of the Skill installation.
CWD = Path.cwd().resolve()
DEFAULT = HERE.parent if HERE.name == 'runtime' else next(
    (path for path in (CWD / 'prd', CWD, CWD.parent) if (path / 'project.json').is_file()
     and (path / 'requirements/prd.sqlite').is_file()), CWD / 'prd')
DATABASE = 'requirements/prd.sqlite'
ASSETS = ('reader.css', 'bridge.js', 'controls.js', 'inspector.js', 'bundle.js', 'regions.js',
          'versions.js', 'project-store.js', 'reader.js', 'workspace.py', 'pack.py', 'harness.py', 'check.mjs',
          'portable.py', 'version.json', 'review.py')
releases = runpy.run_path(str(HERE / 'portable.py'))
GRAPH = ('controls', 'interactions', 'flows')
SCHEMA = """
CREATE TABLE state (id INTEGER PRIMARY KEY CHECK(id=1), project TEXT, version TEXT,
                    revision INTEGER, extra TEXT);
CREATE TABLE controls (id TEXT PRIMARY KEY, parent_id TEXT REFERENCES controls DEFERRABLE INITIALLY DEFERRED,
                       kind TEXT, title TEXT, sort_order INTEGER);
CREATE INDEX by_parent ON controls(parent_id, sort_order);
CREATE TABLE notes (control_id TEXT PRIMARY KEY, content TEXT);
CREATE TABLE interactions (id TEXT PRIMARY KEY, from_id TEXT REFERENCES controls NOT NULL,
                           event TEXT, action TEXT, to_id TEXT REFERENCES controls, condition TEXT);
CREATE INDEX by_source ON interactions(from_id);
CREATE INDEX by_target ON interactions(to_id);
CREATE TABLE flows (id TEXT PRIMARY KEY, interaction_id TEXT REFERENCES interactions NOT NULL,
                    inputs TEXT, reads TEXT, writes TEXT, on_error TEXT);
CREATE INDEX by_interaction ON flows(interaction_id);
CREATE TABLE outputs (flow_id TEXT REFERENCES flows NOT NULL, control_id TEXT REFERENCES controls NOT NULL,
                      fields TEXT, PRIMARY KEY(flow_id,control_id));
CREATE INDEX by_output ON outputs(control_id);
CREATE TABLE versions (name TEXT PRIMARY KEY, next TEXT UNIQUE, archived_at TEXT, decided_at TEXT,
                       note TEXT, snapshot TEXT, document_json TEXT);
CREATE VIEW effects AS
 SELECT i.from_id, i.id AS interaction_id, i.to_id AS control_id, 'target' AS relation, NULL AS fields
 FROM interactions i WHERE i.to_id IS NOT NULL
 UNION ALL
 SELECT i.from_id, i.id, o.control_id, 'output', o.fields
 FROM interactions i JOIN flows f ON f.interaction_id=i.id JOIN outputs o ON o.flow_id=f.id;
PRAGMA user_version=1;
"""


class Conflict(Exception):
    """The caller must reload before writing."""


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def pretty(obj):
    return json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + '\n'


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def require(ok, message):
    if not ok:
        raise ValueError(message)


def safe(root, name):
    path = root / name
    require(path.resolve() == path and path.is_relative_to(root), '禁止链接或跨目录访问')
    return path


def write(path, content):
    raw = content.encode('utf-8') if isinstance(content, str) else content
    if path.exists() and path.read_bytes() == raw:
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        temp.write(raw)
    Path(temp.name).replace(path)


def validate_graph(graph):
    def index(name):
        rows = graph[name]
        require(isinstance(rows, list) and len(rows) <= 10000, '控件图格式错误')
        ids = {r['id'] for r in rows}
        require(len(ids) == len(rows) and all(re.fullmatch('[a-z][a-z0-9-]{0,79}', i) and
                i != 'constructor' for i in ids), '编号非法或重复')
        return ids

    def text(s, limit, allow_blank=False):
        require(isinstance(s, str) and len(s) <= limit and (allow_blank or s.strip()), '控件字段格式错误')

    def fields(arr):
        require(isinstance(arr, list) and len(set(arr)) == len(arr) <= 256, '数据流字段错误')
        for s in arr:
            text(s, 300)

    nodes = index('controls')
    parents = {c['id']: c['parentId'] for c in graph['controls']}
    done = set()
    for c in graph['controls']:
        text(c['title'], 300)
        text(c['kind'], 100)
        require(type(c['order']) is int and 0 <= c['order'] < 2**53, '排序值错误')
        current, path = c['id'], set()
        while current is not None and current not in done:
            require(current in nodes and current not in path, '父控件不存在或有循环归属')
            path.add(current)
            current = parents[current]
        done.update(path)
    triggers = index('interactions')
    for i in graph['interactions']:
        require(i['fromId'] in nodes and (i['toId'] is None or i['toId'] in nodes), '交互引用不存在')
        text(i['event'], 100)
        text(i['action'], 300)
        text(i['condition'], 4000, True)
    index('flows')
    for f in graph['flows']:
        require(f['interactionId'] in triggers, '数据流缺少交互')
        for k in ('inputs', 'reads', 'writes'):
            fields(f[k])
        text(f['onError'], 4000, True)
        targets = [o['controlId'] for o in f['outputs']]
        require(len(set(targets)) == len(targets) <= 256 and set(targets) <= nodes, '输出控件非法')
        for o in f['outputs']:
            fields(o['fields'])


def validate_notes(items):
    for control, note in items.items():
        require(re.fullmatch('[a-z][a-z0-9-]{0,79}', control) and control != 'constructor' and
                note['status'] in ('draft', 'updated', 'confirmed') and
                all(isinstance(note[k], str) and len(note[k]) <= 12000
                    for k in ('title', 'group', 'purpose', 'rule', 'limits', 'motion', 'check')),
                '说明格式错误')


def validate(data, cfg):
    require(data['schema'] == 2 and data['id'] == cfg['id'] and data['version'] == cfg['version'],
            '项目或资料版本不匹配')
    require(type(data['revision']) is int and 0 <= data['revision'] < 2**53, '资料修订号错误')
    require(isinstance(data['baseName'], str), '基线名称错误')
    for key in ('history', 'activities', 'editions'):
        require(isinstance(data[key], list), '历史格式错误')
    validate_notes(data['items'])
    validate_notes(data['base'])
    validate_graph(data['structure'])
    validate_graph(data['baseStructure'])
    name = data['version']
    seen = {name.lower()}
    previous = previous_graph = None
    for row in data['editions']:
        require(row['name'] == name and row['next'].strip() and len(row['next']) <= 32 and
                row['next'].lower() not in seen and isinstance(row['note'], str) and
                isinstance(row['time'], str) and isinstance(row['logs'], list) and
                isinstance(row['controls'], list), '版本链不完整')
        for change in row['controls'] + row['logs']:
            require(all(isinstance(change[k], str) for k in ('title','summary','detail','time')), '版本摘要错误')
        doc = row.get('document')
        if doc is not None:
            base = doc.get('base', previous)
            base_graph = doc.get('baseStructure', previous_graph if previous is not None else None)
            require(isinstance(base, dict) and isinstance(doc['baseName'], str) and base_graph, '历史文档缺少基线')
            if 'baseStructure' in doc:
                validate_graph(base_graph)
            if 'structure' in doc:
                validate_graph(doc['structure'])
            previous_graph = doc.get('structure', base_graph)
            previous = dict(base)
            for key, value in doc['updates'].items():
                if value is None:
                    previous.pop(key, None)
                else:
                    previous[key] = value
            validate_notes(base)
            validate_notes(previous)
        else:
            previous = None
        if 'snapshot' in row:
            require(re.fullmatch('[a-f0-9]{32}', row['snapshot']), '快照编号错误')
        name = row['next']
        seen.add(name.lower())


def store(db, data):
    for table in ('outputs', 'flows', 'interactions', 'controls', 'notes', 'versions', 'state'):
        db.execute('DELETE FROM ' + table)
    extra = {k: data.get(k) for k in ('base', 'baseName', 'baseStructure', 'history', 'activities', 'versionBase')}
    db.execute('INSERT INTO state VALUES(1,?,?,?,?)',
               (data['id'], data['version'], data['revision'], encode(extra)))
    db.executemany('INSERT INTO notes VALUES(?,?)', ((k, encode(n)) for k, n in data['items'].items()))
    g = data['structure']
    db.executemany('INSERT INTO controls VALUES(:id,:parentId,:kind,:title,:order)', g['controls'])
    db.executemany('INSERT INTO interactions VALUES(:id,:fromId,:event,:action,:toId,:condition)', g['interactions'])
    for f in g['flows']:
        db.execute('INSERT INTO flows VALUES(?,?,?,?,?,?)', (f['id'], f['interactionId'],
                   encode(f['inputs']), encode(f['reads']), encode(f['writes']), f['onError']))
        db.executemany('INSERT INTO outputs VALUES(?,?,?)',
                       ((f['id'], o['controlId'], encode(o['fields'])) for o in f['outputs']))
    for e in data['editions']:
        db.execute('INSERT INTO versions VALUES(?,?,?,?,?,?,?)', (e['name'], e['next'], e['time'],
                   e.get('decidedAt'), e['note'], e.get('snapshot'),
                   encode({k: v for k, v in e.items() if k in ('controls', 'logs', 'document')})))


def load(db):
    project, version, revision, extra = db.execute('SELECT project,version,revision,extra FROM state').fetchone()
    def rows(table):
        return db.execute('SELECT * FROM ' + table + ' ORDER BY rowid')

    nodes = [dict(id=i, parentId=p, kind=k, title=t, order=o) for i, p, k, t, o in rows('controls')]
    triggers = [dict(id=i, fromId=a, event=e, action=x, toId=b, condition=c)
                for i, a, e, x, b, c in rows('interactions')]
    outputs = {}
    for f, c, fields in rows('outputs'):
        outputs.setdefault(f, []).append(dict(controlId=c, fields=json.loads(fields)))
    flows = [dict(id=i, interactionId=a, inputs=json.loads(x), reads=json.loads(r), writes=json.loads(w),
                  outputs=outputs.get(i, []), onError=e) for i, a, x, r, w, e in rows('flows')]
    editions = []
    for name, nxt, t, decided, note, snap, payload in rows('versions'):
        row = dict(name=name, next=nxt, time=t, note=note, **json.loads(payload))
        if decided:
            row['decidedAt'] = decided
        if snap:
            row['snapshot'] = snap
        editions.append(row)
    return dict(schema=2, id=project, version=version, revision=revision,
                items={k: json.loads(n) for k, n in rows('notes')}, editions=editions,
                structure=dict(controls=nodes, interactions=triggers, flows=flows), **json.loads(extra))


def digest(cfg, data):
    return sha256(json.dumps([cfg, data], sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def inspect_control(db, control):
    # Only containment recurses. Effects may legitimately form cycles.
    db.row_factory = sqlite3.Row
    def result(sql):
        return [dict(r) for r in db.execute(sql, (control,))]
    node = result('SELECT * FROM controls WHERE id=?')
    require(node, '找不到控件')
    descendants = result("""
      WITH RECURSIVE tree(id, depth) AS (
        SELECT id,1 FROM controls WHERE parent_id=?
        UNION ALL SELECT c.id,tree.depth+1 FROM controls c JOIN tree ON c.parent_id=tree.id
      ) SELECT c.id,c.title,c.parent_id,depth FROM tree JOIN controls c ON tree.id=c.id
        ORDER BY depth,c.parent_id,c.sort_order,c.id""")
    return dict(control=node[0], directCount=sum(d['depth'] == 1 for d in descendants),
                totalCount=len(descendants), descendants=descendants,
                outgoing=result('SELECT * FROM effects WHERE from_id=?'),
                incoming=result('SELECT * FROM effects WHERE control_id=?'))


def split_objects(cfg, data):
    groups = cfg['objects']
    result = {}
    for name in [*groups, 'other']:
        require(re.fullmatch('[a-z][a-z0-9-]{0,49}', name), '对象名非法')
        result[name] = dict(items={}, controls=[], interactions=[], flows=[])

    def owner(control):
        for group, prefixes in groups.items():
            if any(control == prefix or control.startswith(prefix + '-') for prefix in prefixes):
                return result[group]
        return result['other']

    for control, note in data['items'].items():
        owner(control)['items'][control] = note
    g = data['structure']
    for row in g['controls']:
        owner(row['id'])['controls'].append(row)
    actions = {}
    for row in g['interactions']:
        actions[row['id']] = owner(row['fromId'])
        actions[row['id']]['interactions'].append(row)
    for row in g['flows']:
        actions[row['interactionId']]['flows'].append(row)
    return result


def snapshot_ids(data):
    return {e['snapshot'] for e in data['editions'] if e.get('snapshot')}


def reader_data(cfg, data, root=None):
    info = dict(etag=digest(cfg, data), snapshots=sorted(snapshot_ids(data)))
    book = {k: cfg[k] for k in ('title', 'ratio', 'footer', 'viewLabels', 'legacyControlIds') if k in cfg}
    if root is not None and (root / 'runtime/review.py').is_file() and (root / 'decisions/domain.json').is_file():
        book['domain'] = runpy.run_path(str(HERE / 'review.py'))['load_model'](root, data['id'])
    book.update(src='./prototype/index.html', pack='./prototype/data/prd-pack.js', **data)
    return 'window.PRD_WORKSPACE=' + encode(info) + ';\nwindow.PRD_DATA=' + encode(book) + ';\n'


def projections(root, cfg, data):
    for name, obj in split_objects(cfg, data).items():
        yield 'requirements/' + name + '.json', pretty(obj)
    entries = runpy.run_path(str(HERE / 'pack.py'), init_globals={'PROJECT_ROOT': root})['change_log']()
    decisions = [dict(version=r['name'], time=r.get('decidedAt', r['time']), note=r['note'])
                 for r in data['editions'] if r['note']]
    yield 'decisions/index.json', pretty(dict(logRoot='../prototype/doc/开发日志/', entries=entries,
                                              decisions=decisions))
    yield 'versions/history.json', pretty(dict(current=data['editions'][-1]['next'] if data['editions']
                                               else cfg['version'], editions=data['editions']))
    yield 'runtime/project-data.js', reader_data(cfg, data, root)


def connect(root):
    path = safe(root, DATABASE)
    require(path.is_file(), '找不到项目数据库')
    db = sqlite3.connect(path.as_uri() + '?mode=rw', uri=True)
    db.execute('PRAGMA foreign_keys=ON')
    db.execute('PRAGMA trusted_schema=OFF')
    require(db.execute('PRAGMA user_version').fetchone()[0] == 1, '不支持的数据库格式')
    return db


def transaction(root, incoming=None, check=False):
    """Serialize writers. If publication fails, roll back SQLite and restore the previous views."""
    with closing(connect(root)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        cfg = read_json(safe(root, 'project.json'))
        original = load(db)
        data = original
        files = {}
        if incoming is not None:
            if incoming['expected'] != digest(cfg, original):
                raise Conflict('项目已被其他窗口或 Codex 更新，请先备份当前说明再重新打开。')
            data = incoming['records']
            files = incoming.get('files', {})
            require(data['revision'] > original['revision'], '修订号未增加')
            validate(data, cfg)
            store(db, data)
            saved = load(db)
            require(saved == data, '数据不能无损保存')
            data = saved
        else:
            validate(data, cfg)
        require(db.execute('PRAGMA foreign_key_check').fetchone() is None, '控件引用不完整')
        require(db.execute('PRAGMA quick_check').fetchone() == ('ok',), '数据库检查失败')
        for key in snapshot_ids(data):
            path = safe(root, 'versions/' + key + '.html')
            if not path.is_file():
                page = files.get(key, '')
                require(page.startswith('<!doctype html>') and 'window.PRD_PACK=' in page and
                        'window.PRD_DATA=' in page, '缺少原型快照，请在保存过该快照的浏览器操作。')
                write(path, page)
            elif key in files:
                require(files[key].encode() == path.read_bytes(), '快照编号冲突')
        previous = {}
        try:
            for name, content in projections(root, cfg, data):
                output = safe(root, name)
                if check:
                    require(output.is_file() and output.read_text(encoding='utf-8') == content,
                            name + ' 与数据库不一致，请运行 build')
                else:
                    if output.exists():
                        previous[output] = output.read_bytes()
                    write(output, content)
            db.commit()
        except Exception:
            for path, raw in previous.items():
                write(path, raw)
            raise
    return dict(etag=digest(cfg, data), snapshots=sorted(snapshot_ids(data)), revision=data['revision'])



MANIFEST = 'runtime/manifest.json'
MANAGED = ['runtime/' + name for name in ASSETS] + ['prd.html', '启动交互式PRD.cmd']
PACKS = ['prototype/data/prd-pack.js', 'prototype/data/prd-versions.js']


def hashes(root):
    return {name: sha256(safe(root, name).read_bytes().replace(b'\r\n', b'\n')).hexdigest()
            for name in MANAGED if safe(root, name).is_file()}


def portable(root):
    """Rebuild the pack in memory. Never execute prototype scripts."""
    for name in MANAGED + [MANIFEST, DATABASE, 'project.json', 'prototype/index.html', *PACKS]:
        require(safe(root, name).is_file(), f'缺少 {name}')
    for base in ('runtime', 'prototype', 'decisions', 'requirements', 'versions'):
        for path in safe(root, base).rglob('*'):
            require(path.resolve() == path, f'迁移前请将链接改为项目文件 {path}')
    manifest = read_json(safe(root, MANIFEST))
    require(manifest == hashes(root), '运行文件与安装记录不一致，请先核对本地修改')
    cfg = read_json(root / 'project.json')
    require(cfg.get('database', DATABASE) == DATABASE and
            cfg.get('prototype', 'prototype/index.html') == 'prototype/index.html',
            '数据库或原型入口指向其他位置')
    pack = runpy.run_path(str(HERE / 'pack.py'), init_globals={'PROJECT_ROOT': root})
    data = pack['pack_data']()
    require((root / PACKS[0]).read_text(encoding='utf8') == pack['build_pack'](data),
            '离线包未同步，请运行 runtime/pack.py')
    index = 'window.PRD_BUILD=' + encode(dict(**data['build'], entries=pack['change_log']())) + ';\n'
    require((root / PACKS[1]).read_text(encoding='utf8') == index, '原型索引未同步，请重新打包')
    for entry in pack['change_log']():
        log = safe(root, 'prototype/doc/开发日志/' + entry['key'])
        require(log.is_file(), f'缺少决定依据 {log}')
    result = transaction(root, check=True)
    return dict(result, portable=True, runtime=read_json(root / 'runtime/version.json')['version'])


def change_runtime(root, archive=None):
    """Keep a reversible backup of managed files only, never the user's database."""
    from zipfile import ZipFile, ZIP_DEFLATED
    require(HERE.name == 'assets', '请从维护 Skill 的 assets/workspace.py 执行基座切换')
    transaction(root, check=True)
    state = releases['status'](root)
    manifest = safe(root, MANIFEST)
    if manifest.exists():
        require(hashes(root) == read_json(manifest), '本地基座有改动，请先核对差异')
    if archive is None:
        target = releases['version'](read_json(HERE / 'version.json')['version'])
        require(target and all((HERE / name).is_file() for name in ASSETS), 'Skill 基座不完整')
        if state['current']:
            require(releases['number'](target) >= releases['number'](state['current']),
                    '不能用旧版 Skill 覆盖新版基座')
        if target == state['current'] and manifest.is_file():
            return dict(portable(root), changed=False)
    names = MANAGED + [MANIFEST]
    restored_files = names + PACKS + ['runtime/project-data.js']
    previous = {name: safe(root, name).read_bytes() for name in restored_files
                if safe(root, name).is_file()}
    if archive is not None:
        with ZipFile(archive) as saved:
            files = saved.namelist()
            require(set(files) <= set(names) and len(files) == len(set(files))
                    and set(names) - {MANIFEST, 'runtime/version.json', 'runtime/portable.py', 'runtime/review.py'} <= set(files)
                    and sum(f.file_size for f in saved.infolist()) < 32 * 1024 * 1024, '无效的基座备份')
            require(saved.comment == ('interactive-prd/' + read_json(root / 'project.json')['id']).encode(),
                    '备份属于其他项目')
            restored = {name: saved.read(name) for name in files}
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    backup = safe(root, 'versions/runtime-' + stamp + '.zip')
    with ZipFile(backup, 'x', compression=ZIP_DEFLATED) as saved:
        saved.comment = ('interactive-prd/' + read_json(root / 'project.json')['id']).encode()
        for name in names:
            if name in previous:
                saved.writestr(name, previous[name])

    def replace(content, keys):
        for name in keys:
            output = safe(root, name)
            if name in content:
                write(output, content[name])
            else:
                output.unlink(missing_ok=True)
    try:
        if archive is None:
            install(root)
        else:
            replace(restored, names)
        runpy.run_path(str(HERE / 'pack.py'), init_globals={'PROJECT_ROOT': root})['publish']()
        # Rollback to a pre-review reader also restores its original projection format.
        with closing(connect(root)) as db:
            write(safe(root, 'runtime/project-data.js'), reader_data(read_json(root / 'project.json'), load(db), root))
        if manifest.exists() and (root / 'runtime/review.py').is_file():
            portable(root)
        else:
            if manifest.exists():
                require(hashes(root) == read_json(manifest), '基座备份校验失败')
            transaction(root, check=True)
    except BaseException:
        replace(previous, restored_files)
        raise
    return dict(changed=True, backup=str(backup), previous=state['current'],
                current=releases['status'](root)['current'])


def install(root):
    for name in ASSETS:
        write(safe(root, 'runtime/' + name), (HERE / name).read_bytes())
    launcher = '@echo off\nsetlocal\npushd "%~dp0"\npython -I -B -X utf8 "runtime\\harness.py"\nif errorlevel 1 pause\npopd\nendlocal\n'
    write(safe(root, '启动交互式PRD.cmd'), launcher.replace('\n', '\r\n'))
    scripts = ['project-data.js', 'controls.js', 'inspector.js', 'bundle.js', 'regions.js',
               'versions.js', 'project-store.js', 'reader.js']
    title = escape(read_json(root / 'project.json')['title'])
    tags = '\n'.join(f'  <script defer src="./runtime/{s}"></script>' for s in scripts)
    write(safe(root, 'prd.html'), f'''<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{title} · 交互式 PRD</title>
  <link rel="stylesheet" href="./runtime/reader.css">
{tags}
</head>
<body><noscript>请启用 JavaScript 以加载交互式 PRD。</noscript></body>
</html>
''')
    write(safe(root, MANIFEST), pretty(hashes(root)))


def initialize(root, cfg, seed):
    require(not any((root / n).exists() for n in ('project.json', 'prd.html', DATABASE,
                'runtime', 'decisions/index.json', 'versions/history.json', '启动交互式PRD.cmd')) and
            not any((root / 'requirements').glob('*.json')),
            '目标已有项目，初始化不会覆盖原资料')
    require(re.fullmatch('[a-z][a-z0-9-]{0,79}', cfg['id']) and cfg['version'].strip(), '项目编号或版本无效')
    if seed:
        require(not any(seed.get(k) for k in ('editions','base','history','revision','activities')),
                '请使用初始资料初始化。已有备份请通过阅读页导入以保留历史和基线。')
        require((seed['id'], seed['version']) == (cfg['id'], cfg['version']), '项目不匹配')
    graph = seed.get('structure', dict(controls=[], interactions=[], flows=[]))
    items = seed.get('items', {})
    initial = dict(id=cfg['id'], version=cfg['version'], schema=2, revision=0, items=items, structure=graph,
                   base=items, baseStructure=graph, baseName='初始稿 ' + cfg['version'],
                   history=[], activities=[], editions=[], versionBase=None)
    validate(initial, cfg)
    split_objects(cfg, initial)
    for name in ('runtime', 'prototype', 'requirements', 'versions', 'decisions', 'exports',
                 'prototype/js', 'prototype/css', 'prototype/assets', 'prototype/data'):
        safe(root, name).mkdir(parents=True, exist_ok=True)
    for name in ('viewLabels', 'legacyControlIds'):
        if name in seed:
            cfg[name] = seed[name]
    write(root / 'project.json', pretty(cfg))
    install(root)
    prototype = safe(root, 'prototype/index.html')
    if not prototype.exists():
        write(prototype, f'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>{escape(cfg['title'])}</title>
<script defer src="./data/prd-versions.js" data-prd-build></script>
</head>
<body><main>{escape(cfg['title'])}</main>
<script src="../runtime/bridge.js"></script>
<script>connectPrd({{context: () => ({{page: document.title.trim() || 'page'}})}})</script></body></html>
''')
    guidance = safe(root, 'exports/README.md')
    if not guidance.exists():
        write(guidance, '# 交付文档\n\n本机服务导出的 PRD 和 Spec 副本保存在这里。直接打开阅读页时，文件由浏览器下载。\n')
    with closing(sqlite3.connect(safe(root, DATABASE))) as db, db:
        db.executescript(SCHEMA)
        db.execute('PRAGMA foreign_keys=ON')
        store(db, initial)
        require(load(db) == initial, '初次导入无法无损往返')
    runpy.run_path(str(HERE / 'pack.py'), init_globals={'PROJECT_ROOT': root})['publish']()
    transaction(root)
    return transaction(root, check=True)


def apply_edit(root, edit):
    """An agent edit changes current records only. Baselines and editions belong to the reader."""
    with closing(connect(root)) as db, db:
        db.execute('BEGIN')
        old = load(db)
        cfg = read_json(root / 'project.json')
        if edit['expected'] != digest(cfg, old):
            raise Conflict('资料已经变化，请重新导出并核对差异')
    data = edit['records']
    allowed = {'items', 'structure'}
    require(set(data) == set(old) and all(data[k] == old[k] for k in old.keys() - allowed),
            '只可修改当前说明和控件图，其他字段由项目管理')
    validate(data, cfg)
    if data == old:
        return transaction(root, check=True)
    changed = {k for k in old['items'].keys() | data['items'].keys()
               if old['items'].get(k) != data['items'].get(k)}

    def owned(graph):
        sources = {i['id']: i['fromId'] for i in graph['interactions']}
        groups = {c['id']: [c] for c in graph['controls']}
        for i in graph['interactions']:
            groups[i['fromId']].append(i)
        for f in graph['flows']:
            groups[sources[f['interactionId']]].append(f)
        return groups

    before, after = owned(old['structure']), owned(data['structure'])
    require(not ((before.keys() - after.keys()) & data['items'].keys()), '被移除的控件仍有说明')
    changed.update(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))
    data['revision'] += 1
    stamp = datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')
    entry = dict(revision=data['revision'], time=stamp, action='需求', ids=sorted(changed))
    data['history'] = (old['history'] + [entry])[-100:]
    return transaction(root, edit)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=DEFAULT, help='prd 文件夹')
    commands = parser.add_subparsers(dest='action', required=True)
    start = commands.add_parser('init')
    start.add_argument('folder', type=Path, help='项目目录，在其中创建 prd/')
    start.add_argument('--id', required=True)
    start.add_argument('--title', required=True)
    start.add_argument('--seed', type=Path, help='初始 PRD_DATA JSON')
    start.add_argument('--objects', type=json.loads, default={})
    commands.add_parser('dump').add_argument('--out', type=Path)
    status = commands.add_parser('status')
    status.add_argument('--refresh', action='store_true', help='手动检查，不使用本周缓存')
    status.add_argument('--offline', action='store_true')
    commands.add_parser('rollback').add_argument('archive', type=Path)
    for name in ('build', 'check', 'upgrade', 'portable'):
        commands.add_parser(name)
    commands.add_parser('show').add_argument('control')
    commands.add_parser('apply').add_argument('file', type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    if args.action == 'init':
        seed = read_json(args.seed) if args.seed else {}
        cfg = dict(schema=1, id=args.id, title=args.title, version=seed.get('version', '0.1'),
                   ratio=seed.get('ratio', 1.5), footer=seed.get('footer', 0), objects=args.objects,
                   database=DATABASE, prototype='prototype/index.html')
        result = initialize(args.folder.resolve() / 'prd', cfg, seed)
    elif args.action in ('dump', 'show'):
        with closing(connect(root)) as db:
            data = load(db)
            cfg = read_json(root / 'project.json')
            validate(data, cfg)
            result = (inspect_control(db, args.control) if args.action == 'show' else
                      dict(expected=digest(cfg, data), records=data))
    elif args.action == 'apply':
        result = apply_edit(root, read_json(args.file))
    elif args.action == 'status':
        result = releases['status'](root, online=not args.offline, refresh=args.refresh)
    elif args.action == 'portable':
        result = portable(root)
    elif args.action in ('upgrade', 'rollback'):
        result = change_runtime(root, getattr(args, 'archive', None))
    else:
        result = transaction(root, check=args.action == 'check')
        if args.action == 'check':
            result['runtime'] = releases['status'](root)
    if args.action == 'dump' and args.out:
        with args.out.open('x', encoding='utf-8') as f:
            f.write(pretty(result))
    else:
        print(pretty(result))


if __name__ == '__main__':
    main()
