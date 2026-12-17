"""Read-only discovery and opt-in static page adapters for setup_prd."""
from datetime import datetime
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import runpy
import tempfile

HERE = Path(__file__).resolve().parent
SKIP = {'node_modules', 'dist', 'build', 'vendor', 'runtime', 'exports', 'versions', '__pycache__'}


def discover(project):
    sources, count = [], 0
    for folder, dirs, files in os.walk(project):
        base = Path(folder)
        dirs[:] = sorted(d for d in dirs if d not in SKIP and not d.startswith('.')
                         and (base / d).resolve() == base / d)
        for name in sorted(files):
            count += 1
            if count > 5000 or len(sources) >= 80:
                return dict(candidates=sources, truncated=True)
            file = base / name
            ext = file.suffix.lower()
            if name.startswith('.') or file.resolve() != file or not file.is_file():
                continue
            if ext in ('.pen', '.fig'):
                kind = '画板'
            elif ext in ('.html', '.htm') and name != 'prd.html':
                kind = '原型'
            elif ext in ('.md', '.txt', '.docx', '.pdf') and re.search(
                    '需求|产品|prd|spec|设计|requirement|readme', name, re.I):
                kind = '资料'
            else:
                continue
            entry = dict(path=file.relative_to(project).as_posix(), kind=kind)
            if ext in ('.md', '.txt'):
                with file.open('rb') as handle:
                    body = handle.read(32768).decode('utf-8-sig', 'replace')
                entry['headings'] = [line[:120] for line in body.splitlines() if line.startswith('#')][:8]
                entry['mentionsFigma'] = 'figma.com/' in body
            sources.append(entry)
    return dict(candidates=sources, truncated=False)


def starter(args):
    spec = json.loads(args.records.read_text(encoding='utf-8-sig'))
    states, rows = spec['states'], spec['rows']
    if not (isinstance(states, list) and len(states) >= 2 and
            all(isinstance(v, str) and v.strip() for v in states) and len(set(states)) == len(states)
            and isinstance(rows, list) and rows and all(isinstance(r, dict) and
            isinstance(r.get('name'), str) and 0 < len(r['name'].strip()) <= 96 and
            r.get('status') in states for r in rows)):
        raise ValueError('请提供至少两种不同状态和有效的示例记录')
    payload = dict(title=args.title, states=states, rows=[dict(name=r['name'].strip(), status=r['status']) for r in rows])
    page = (HERE / 'records.html').read_text(encoding='utf8').replace(
        '__RECORDS__', json.dumps(payload, ensure_ascii=False).replace('<', '\\u003c'))
    graph = dict(controls=[], interactions=[], flows=[])
    items = {}
    def node(key, title, kind, parent=None):
        graph['controls'].append(dict(id=key, title=title, kind=kind, parentId=parent,
                                      order=len(graph['controls'])))
    node('records', args.title, 'page')
    node('list', '记录列表', 'table', 'records')
    node('form', '编辑记录', 'dialog', 'records')
    def action(key, title, event, target, writes, check, kind='button', parent='records'):
        node(key, title, kind, parent)
        graph['interactions'].append(dict(id='do-'+key, fromId=key, event=event, toId=target,
                                          action=title, condition='编辑中' if parent == 'form' else ''))
        graph['flows'].append(dict(id='flow-'+key, interactionId='do-'+key, inputs=[key],
             reads=(['draft','rows','query','filter'] if key == 'save' else
                    ['rows','query','filter'] if parent == 'records' else ['draft']),
             writes=writes, outputs=[dict(controlId=target, fields=['rows' if target == 'list' else 'value'])],
             onError='名称为空时阻止提交' if key == 'save' else ''))
        items[key] = dict(title=title, group=args.title, status='draft', purpose=title, rule=check,
                          limits='仅示例数据，刷新后复原。', check=check, motion='更新'+('列表' if target=='list' else '编辑框'),
                          source=args.source + ' · 模板草稿')
    action('search','搜索名称','input','list',['query'],'输入名称片段，仅显示匹配项。没有匹配时展示空态。','input')
    action('filter','筛选状态','change','list',['filter'],'与名称条件一起筛选，切回全部时保留名称条件。','select')
    action('clear','清空筛选','click','list',['query','filter'],'清空两项条件，恢复完整列表。')
    action('edit','编辑记录','click','form',['draft'],'打开所选行的副本，列表保持原样。')
    action('name','编辑名称','input','form',['draft.name'],'名称不可全为空格。','input','form')
    action('status','选择状态','change','form',['draft.status'],'仅可从给定状态中选择。','select','form')
    action('cancel','取消','click','list',['draft'],'关闭编辑框，原记录不变。',parent='form')
    action('save','保存','click','list',['rows','draft'],'保存当前记录，关闭编辑框，按已有条件显示。',parent='form')
    seed = dict(id=args.id, version='0.1', items=items, structure=graph)
    return page, seed


class Bind(HTMLParser):
    """Only rewrite real markup, never JS strings, comments, or event handlers."""
    def __init__(self, html):
        super().__init__()
        self.html, self.changes, self.nodes, self.keys = html, [], [], set()
        self.offsets = [0] + [m.end() for m in re.finditer('\n', html)]
        self.entry = None
        self.has_build = False
        self.caption = None
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, pairs):
        attrs = dict(pairs)
        line, col = self.getpos()
        offset = self.offsets[line-1] + col
        if tag == 'body':
            self.entry = offset + len(self.get_starttag_text())
        if tag == 'script' and ('data-prd-build' in attrs or
                                (attrs.get('src') or '').split('?')[0].endswith('prd-versions.js')):
            if (self.has_build or 'data-prd-build' not in attrs or 'async' in attrs
                    or attrs.get('src') not in ('./data/prd-versions.js', 'data/prd-versions.js')
                    or (attrs.get('type') or '').lower() not in ('', 'text/javascript', 'application/javascript')):
                raise ValueError('原型的版本脚本冲突，请先核对 data-prd-build')
            self.has_build = True
        if tag == 'script' and 'bridge.js' in (attrs.get('src') or ''):
            raise ValueError('已有桥接脚本，请核对现有绑定，勿重复接入')
        if tag not in ('button','input','select','textarea','summary','a') and 'data-prd' not in attrs:
            return
        if attrs.get('type') == 'hidden':
            return
        explicit = attrs.get('data-prd')
        key = explicit or attrs.get('id') or ''
        if key in {'constructor','page'} or not re.fullmatch('[a-z][a-z0-9-]{0,79}', key):
            if 'data-prd' in attrs:
                raise ValueError('原型已有无效或保留的 data-prd 编号')
            normalized = re.sub(r'[^a-z0-9-]+','-', re.sub('([a-z])([A-Z])', r'\1-\2', key).lower()).strip('-')
            key = ('legacy-' + normalized[:70]) if normalized else ('legacy-' + str(len(self.nodes)+1))
        if key in self.keys:
            if explicit:
                return
            raise ValueError('控件编号冲突，请先设置独立的 data-prd')
        if not explicit:
            self.changes.append((offset+1+len(tag), ' data-prd="' + key + '"'))
        self.keys.add(key)
        label = attrs.get('aria-label') or attrs.get('placeholder') or attrs.get('title') or key
        self.nodes.append(dict(id=key, parentId='page', title=label[:150], kind=tag, order=len(self.nodes)))

        if label == key and tag in ('a', 'button', 'summary'):
            self.caption = (tag, self.nodes[-1], [])

    def handle_data(self, text):
        if self.caption:
            self.caption[2].append(text)

    def handle_endtag(self, tag):
        if self.caption and self.caption[0] == tag:
            _, node, parts = self.caption
            node['title'] = ' '.join(''.join(parts).split())[:150] or node['title']
            self.caption = None

    def result(self, args):
        if self.entry is None or re.search(r'\bconnectPrd\s*\(', self.html):
            raise ValueError('需要带 body 且尚未接入的静态 HTML 页面')
        build = '' if self.has_build else '<script defer src="./data/prd-versions.js" data-prd-build></script>'
        self.changes.append((self.entry, '\n' + build + '<script src="../runtime/bridge.js"></script>'
                             "<script>connectPrd({context: () => ({page: document.title.trim() || 'page'})})</script>\n"))
        html = self.html
        for pos, content in sorted(self.changes, reverse=True):
            html = html[:pos] + content + html[pos:]
        root = dict(id='page', title=args.title, parentId=None, kind='page', order=0)
        return html, dict(id=args.id, version='0.1', items={},
                          structure=dict(controls=[root, *self.nodes], interactions=[], flows=[]))


def prepare(args, root, base):
    """Check all adapter inputs before creating the target or replacing an entry."""
    entry = root / 'prototype/index.html'
    if not (args.records or args.attach):
        return None
    if args.seed:
        raise ValueError('模板或接入模式自动登记控件，请在接入后合并额外的说明')
    if args.records:
        if entry.exists():
            raise ValueError('已有入口，不用模板覆盖')
        html, seed = starter(args)
    else:
        source = args.attach.resolve()
        if not source.is_relative_to(root.parent) or source.suffix.lower() not in ('.html','.htm'):
            raise ValueError('仅接入项目内指定的静态 HTML 文件')
        if entry.exists() and source != entry:
            raise ValueError('标准入口已有内容，不能覆盖')
        if source == entry and entry.with_suffix('.html.bak').exists():
            raise ValueError('已有原始入口备份，请先核对')
        raw = source.read_text(encoding='utf-8-sig')
        if source != entry:
            # Bundle linked local resources in memory, leaving the source tree intact.
            pack = runpy.run_path(str(base.with_name('pack.py')), init_globals={'PROJECT_ROOT': root,
                                  'PROTOTYPE_ROOT': source.parent})
            html = pack['Page'](raw).build()
            html = html.replace(' data-prd-offline', '', 1)
        else:
            html = raw
        html, seed = Bind(html).result(args)
    # Preflight the transformed page in memory before touching the target.
    pack = runpy.run_path(str(base.with_name('pack.py')), init_globals={'PROJECT_ROOT': root})
    pack['Page'](html.replace('<script src="../runtime/bridge.js"></script>', '')).build()
    ws = runpy.run_path(str(base))
    ws['validate_graph'](seed['structure'])
    ws['validate_notes'](seed['items'])
    return html, seed


def init_files(root, args, prepared, publish, execute):
    entry = root / 'prototype/index.html'
    index = root / 'prototype/doc/开发日志/每日需求改动记录.md'
    domain = root / 'decisions/domain.json'
    if args.records and (domain.resolve()!=domain or domain.exists()):
        raise ValueError('已有对象资料，不能覆盖')
    if index.resolve() != index or (index.exists() and not index.is_file()):
        raise ValueError('项目日志路径存在冲突')
    if index.parent.exists() and not index.parent.is_dir():
        raise ValueError('日志位置不可用')
    now = datetime.now()
    path = index.parent / now.strftime('%Y-%m-%d') / '01-首次接入.md'
    if not index.exists() and (path.resolve() != path or path.exists()):
        raise ValueError('首条项目记录路径冲突')
    with tempfile.TemporaryDirectory() as tmp:
        seed = args.seed
        if prepared:
            page, data = prepared
            seed = Path(tmp) / 'start.json'
            seed.write_text(json.dumps(data, ensure_ascii=False), encoding='utf8')
            entry.parent.mkdir(parents=True, exist_ok=True)
            before = entry.read_bytes() if entry.exists() else None
            if before is not None:
                with entry.with_suffix('.html.bak').open('xb') as backup:
                    backup.write(before)
            publish(entry, before, page.encode('utf8'))
        if not index.exists():
            index.parent.mkdir(parents=True, exist_ok=True)
            path.parent.mkdir(exist_ok=True)
            stamp = now.strftime('%Y-%m-%d %H:%M')
            detail = (f'# 首次接入\n\n[返回总表](../{index.name})\n\n{stamp}\n\n'
                      f'依据 {args.source}\n\n首轮范围 {args.scope}\n\n只记录接入范围，需求与实际操作待验收。\n')
            with path.open('x', encoding='utf8') as f:
                f.write(detail)
            with index.open('x', encoding='utf8') as f:
                f.write('# 项目需求变更\n\n## 首次接入\n\n| 时间 | 范围 | 详情 |\n| --- | --- | --- |\n'
                        f'| {stamp} | 建立首轮需求核对范围，待验收。 | [首次接入]({path.parent.name}/{path.name}) |\n')
        if args.records:
            model = dict(project=args.id, objects=[dict(id='record', title=args.title,
                         fields=['名称','状态'], aliases=['rows'], controls=[c['id'] for c in data['structure']['controls']],
                         permissions='待核对', lifecycle='待核对')],
                         relations=[], rules=[dict(id='rule-'+key, title=note['title'], objects=['record'],
                         controls=[key], decision='pending', expected=note['check'], steps=[note['purpose']],
                         source=note['source']) for key,note in data['items'].items()])
            domain.parent.mkdir(parents=True, exist_ok=True)
            with domain.open('x', encoding='utf8') as f:
                json.dump(model,f,indent=2,ensure_ascii=False)
                f.write('\n')
        execute(seed)
