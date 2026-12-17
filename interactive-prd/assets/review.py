"""Read-only, version-specific handoff for a project. No project scripts are executed."""
import argparse
from collections import deque
from contextlib import closing
from hashlib import sha256
from html import escape
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import runpy
import sqlite3


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def fingerprint(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def load_model(root, project):
    file = root / 'decisions/domain.json'
    if not file.exists():
        return None
    require(file.resolve() == file, '对象资料须位于工作区内')
    model = json.loads(file.read_text(encoding='utf-8-sig'))
    validate(model, project)
    return model


def validate(model, project):
    require(isinstance(model, dict) and model.get('project') == project, '对象资料的项目编号不符')
    def rows(key):
        entries = model.get(key, [])
        require(isinstance(entries, list), key + ' 应为数组')
        seen = set()
        for entry in entries:
            require(isinstance(entry, dict) and isinstance(entry.get('id'), str)
                    and re.fullmatch('[a-z][a-z0-9-]{0,79}', entry['id'])
                    and entry['id'] not in seen, key + ' 编号冲突或不合法')
            seen.add(entry['id'])
            for field in ('controls', 'objects', 'fields', 'aliases', 'terms', 'writes', 'steps'):
                values = entry.get(field, [])
                require(isinstance(values, list) and all(isinstance(v, str) and v.strip() for v in values)
                        and len(set(values)) == len(values), entry['id']+' 的 '+field+' 格式有误')
            for field in ('title','decision','source','expected','permissions','lifecycle','description',
                          'tool','node','file','label','cardinality','question'):
                require(isinstance(entry.get(field, ''), str), entry['id']+' 的 '+field+' 应为文字')
            require(isinstance(entry.get('verification', {}), dict), '验收记录格式有误')
            yield entry
    require(isinstance(model.get('acceptance', {}), dict), '验收记录必须是对象')
    objects = {o['id']: o for o in rows('objects')}
    require(all(o.get('title','').strip() for o in objects.values()), '对象缺少名称')
    for edge in rows('relations'):
        require(edge.get('from') in objects and edge.get('to') in objects and edge.get('title')
                and edge.get('cardinality'), '关系须指向已声明对象并说明数量关系')
    for rule in rows('rules'):
        require(rule.get('objects') and set(rule['objects']) <= objects.keys()
                and rule.get('expected') and rule.get('decision') in ('confirmed','pending'),
                rule['id']+' 缺少对象、预期结果或决定状态')
    for board in rows('boards'):
        require(board.get('controls') and board.get('tool') in ('Pencil','Figma')
                and board.get('node') and board.get('file') and board.get('label'), '画板映射不完整')


def archived(data, target):
    # Reconstruct only the selected edition. Never use today's graph or rules as fallback.
    items = graph = None
    for row in data['editions']:
        doc = row.get('document')
        if doc:
            items = dict(doc.get('base', items))
            graph = doc.get('structure', doc.get('baseStructure', graph))
            for key, note in doc['updates'].items():
                if note is None:
                    items.pop(key, None)
                else:
                    items[key] = note
        else:
            items = graph = None
        if row['name'] == target:
            require(doc and doc.get('domain'), '该历史版没有冻结的对象资料，不能混入当前决定')
            return doc['domain'], items, graph, doc.get('buildHash'), doc['revision']
    raise ValueError('找不到指定版本')


class Markup(HTMLParser):
    def __init__(self):
        super().__init__()
        self.keys, self.bridge = set(), False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if attrs.get('data-prd'):
            self.keys.add(attrs['data-prd'])
        if tag == 'script' and (attrs.get('src') or '').split('?')[0].endswith('/runtime/bridge.js'):
            self.bridge = True


def current_inputs(root, runtime, ws):
    require((root / 'prototype/index.html').resolve() == root / 'prototype/index.html', '原型入口不在项目内')
    html = (root / 'prototype/index.html').read_text(encoding='utf-8-sig')
    markup = Markup()
    markup.feed(html)
    pack = runpy.run_path(str(runtime / 'pack.py'), init_globals={'PROJECT_ROOT':root})
    build = pack['pack_data']()
    blockers = []
    if not markup.bridge or not re.search(r'\bconnectPrd\s*\(', build['page']):
        blockers.append('缺少桥接脚本或初始化调用')
    if not pack['change_log']():
        blockers.append('未找到可索引的首条项目记录')
    try:
        ws['portable'](root)
    except (ValueError, OSError, sqlite3.Error) as error:
        blockers.append('工作区未同步 · ' + str(error))
    return build['build']['hash'], markup.keys, blockers


def assess(root, ws, version=None, focus=None, control=None, scan=None):
    cfg = ws['read_json'](ws['safe'](root,'project.json'))
    dbfile = ws['safe'](root, ws['DATABASE'])
    with closing(sqlite3.connect(dbfile.as_uri()+'?mode=ro', uri=True)) as db:
        db.execute('BEGIN')
        data = ws['load'](db)
    ws['validate'](data, cfg)
    current = data['editions'][-1]['next'] if data['editions'] else data['version']
    version = current if version is None else version
    historical = version != current
    if historical:
        require(scan is None, '不可把当前画面用于历史验收')
        model, notes, graph, build, revision = archived(data, version)
        validate(model, data['id'])
        observed, issues = set(), []
    else:
        model = load_model(root, data['id']) or {}
        notes, graph, revision = data['items'], data['structure'], data['revision']
        build, observed, issues = current_inputs(root, Path(__file__).resolve().parent, ws)
    controls = {c['id']: c for c in graph['controls']}
    actions = {a['id']:a for a in graph['interactions']}
    objects = {o['id']:o for o in model.get('objects', [])}
    edges = model.get('relations', [])
    rules = model.get('rules', [])
    if scan is not None:
        require(isinstance(scan, list) and all(isinstance(r,dict) and isinstance(r.get('id'),str) for r in scan),
                '请传入 scanBindings() 的 JSON 数组')
        observed.update(r['id'] for r in scan)
    for name, value in [('控件',controls),('交互',actions),('数据流',graph['flows']),('控件说明',notes),
                        ('业务对象',objects),('业务规则',rules)]:
        if not value:
            issues.append('缺少'+name)
    # Object aliases identify exact field names. A text match alone never establishes a relationship.
    def field_owner(key, fields):
        return any(alias == field for alias in objects[key].get('aliases', []) for field in fields)
    flows = []
    for flow in graph['flows']:
        action = actions[flow['interactionId']]
        outputs = [o['controlId'] for o in flow['outputs']]
        touched = {action['fromId'],action['toId'],*outputs} - {None}
        owners = [k for k,o in objects.items() if touched.intersection(o.get('controls',[]))
                  or field_owner(k, flow['reads']+flow['writes'])]
        flows.append(dict(id=flow['id'], source=action['fromId'], event=action['event'], target=action['toId'],
                          outputs=outputs, reads=flow['reads'], writes=flow['writes'], owners=owners))
    def path(key):
        result = []
        while key in controls:
            result.append(controls[key]['title'])
            key = controls[key]['parentId']
        return ' / '.join(reversed(result))
    def note_for(key):
        while key in controls:
            if key in notes and (notes[key].get('rule','').strip() or notes[key].get('purpose','').strip()):
                return key
            key = controls[key]['parentId']
        return None

    selected = set(objects)
    if focus:
        matched = {k for k,o in objects.items() if focus in (k,o['title'],*o.get('aliases',[]))}
        require(len(matched)==1, '对象不存在或名称不唯一，请使用准确编号')
        selected = matched
    if control:
        require(control in controls, '控件编号不存在')
        mapped = {k for k,o in objects.items() if control in o.get('controls',[])}
        mapped.update(k for r in rules if control in r.get('controls',[]) for k in r['objects'])
        mapped.update(k for f in flows if control in (f['source'],f['target'],*f['outputs']) for k in f['owners'])
        selected &= mapped
        require(selected, '该控件尚未映射到业务对象')
    reachable = set(selected)
    queue = deque(selected)
    while queue:
        item = queue.popleft()
        for edge in edges:
            ends = {edge['from'],edge['to']}
            if item in ends:
                queue.extend(ends-reachable)
                reachable.update(ends)
    scoped = bool(focus or control)
    relevant = [r for r in rules if selected.intersection(r['objects'])]
    relevant_flows = [f for f in flows if not scoped or selected.intersection(f['owners'])]
    scope = {key for k in selected for key in objects[k].get('controls',[])}
    scope.update(key for r in relevant for key in r.get('controls',[]))
    scope.update(f['source'] for f in relevant_flows)
    if not scoped:
        scope.update(controls)
    if scoped and not relevant:
        issues.append('所选范围尚未登记验收规则')
    unknown = sorted(scope-controls.keys())
    if unknown:
        issues.append('映射指向未登记控件 · '+', '.join(unknown))
    extra = sorted(observed-controls.keys())
    if extra:
        issues.append('发现未登记操作 · '+', '.join(extra))
    triggers = {act['fromId'] for act in actions.values()} & scope
    missing = sorted(k for k in triggers if note_for(k) is None)
    if missing:
        issues.append('无独立或父级说明 · '+', '.join(missing))
    documented = {note_for(k) for k in triggers} - {None}
    for field, label in [('check','验收要点'),('source','依据')]:
        absent = sorted(k for k in documented if not notes[k].get(field,'').strip()
                        and not (field=='source' and notes[k].get('sources')))
        if absent:
            issues.append('控件说明缺少'+label+' · '+', '.join(absent))
    noflow = sorted(aid for aid,act in actions.items() if act['fromId'] in scope and
                    not any(flow['interactionId']==aid for flow in graph['flows']))
    if noflow:
        issues.append('交互缺少数据流 · '+', '.join(noflow))
    unlinked = sorted(triggers-{key for rule in rules for key in rule.get('controls',[])})
    if unlinked:
        issues.append('尚未关联业务决定的触发控件 · '+', '.join(unlinked))
    proof = fingerprint([data['id'],build,notes,graph,model.get('objects',[]),edges])
    if not historical and not model.get('boards'):
        for directory in (root, root.parent):
            instructions = next((directory / name for name in ('AGENTS.md', 'AGENT.md') if (directory / name).is_file()), None)
            if instructions and instructions.resolve() == instructions:
                rule = next((line for line in instructions.read_text(encoding='utf-8-sig').splitlines()
                             if line.startswith('- 画板约定 · ')), '')
                if rule:
                    if '持续共同维护' in rule:
                        issues.append('画板要求持续维护，尚未登记节点映射')
                    break
    checks = []
    for rule in relevant:
        keys = rule.get('controls',[])
        gaps = []
        if not keys or not all(k in controls and note_for(k) for k in keys):
            gaps.append('缺少对应控件或说明')
        if not rule.get('source','').strip():
            gaps.append('缺少决定依据')
        elif not historical and rule['source'].startswith('prototype/'):
            local = rule['source'].split(' §')[0].split('#')[0]
            if not (root / local).resolve().is_relative_to(root) or not (root / local).is_file():
                gaps.append('原始决定路径缺失')
        if rule['decision'] != 'confirmed':
            gaps.append('待决定')
        if not rule.get('steps'):
            gaps.append('缺少可复现步骤')
        if not triggers.intersection(keys):
            gaps.append('未关联触发入口')
        text = '\n'.join(notes.get(note_for(k),{}).get(field,'') for k in keys
                         for field in ('purpose','rule','limits','check'))
        for term in rule.get('terms',[]):
            if term not in text:
                gaps.append('说明未找到关键词「'+term+'」，需核对语义')
        writes = {key for f in flows if f['source'] in keys for key in f['writes']}
        for key in rule.get('writes',[]):
            if key not in writes:
                gaps.append('数据流未登记写入 '+key)
        signature = fingerprint([proof,{k:v for k,v in rule.items() if k!='verification'}])
        verification = rule.get('verification',{})
        status = '待验证'
        if verification:
            if verification.get('fingerprint') != signature or not build:
                status = '资料变化，待复测'
            elif not all(isinstance(verification.get(k),str) and verification[k].strip()
                         for k in ('actual','evidence')):
                gaps.append('缺少实测结果或证据')
            elif verification.get('result')=='fail':
                status = '行为不一致'
            elif verification.get('result')=='pass':
                status = '已验证'
        checks.append(dict(rule, gaps=gaps, status=status, fingerprint=signature))
    boards = []
    for board in model.get('boards',[]):
        if scoped and not scope.intersection(board['controls']):
            continue
        proof_id = fingerprint([build,board['tool'],board['file'],board['node'],board['label'],board['controls']])
        result = board.get('verification', {})
        state = '待回读'
        if not set(board['controls']) <= controls.keys():
            state = '缺少绑定控件'
        elif result.get('fingerprint') == proof_id and result.get('node') == board['node'] and result.get('evidence'):
            state = '节点文字一致' if result.get('label')==board['label'] else '节点文字不一致'
        boards.append(dict(board, status=state, fingerprint=proof_id))
        if state != '节点文字一致':
            issues.append(board['tool']+' '+board['node']+' · '+state)
    acceptance = model.get('acceptance',{})
    for stage in ('standalone','embedded','return','exception'):
        evidence = acceptance.get(stage,{})
        if not (isinstance(evidence,dict) and evidence.get('fingerprint')==proof and
                evidence.get('result')=='pass' and isinstance(evidence.get('evidence'), str) and evidence['evidence'].strip()):
            issues.append('缺少本轮实测 · '+stage)
    ready = not issues and bool(checks) and all(not c['gaps'] and c['status']=='已验证' for c in checks)
    return dict(project=data['id'], version=version, revision=revision, historical=historical,
                fingerprint=proof, ready=ready, issues=issues, selected=sorted(selected),
                objects=[o for k,o in objects.items() if k in reachable],
                relations=[e for e in edges if e['from'] in reachable],
                controls=[dict(id=k, path=path(k), note=note_for(k)) for k in sorted(scope & controls.keys())],
                flows=relevant_flows, rules=checks, boards=boards, unlinked=unlinked, unknown=extra,
                acceptance=acceptance)

def sections(report):
    objects = {o['id']:o['title'] for o in report['objects']}
    result = []
    def add(group, keys, title, *paragraphs):
        result.append((group,' '.join(keys),title,[text for text in paragraphs if text]))
    for rule in report['rules']:
        proof = rule.get('verification',{})
        add('决定与验收',rule['objects'],rule.get('title',rule['id'])+' · '+rule['status'],
            '预期　'+rule['expected'], '步骤　'+' → '.join(rule.get('steps', [])),
            '依据　'+rule.get('source','未记录')+' · '+('已确认' if rule['decision']=='confirmed' else '待决定'),
            '控件　'+'、'.join(rule.get('controls',[])),
            *['待核对　'+gap for gap in rule['gaps']],
            '观察　'+str(proof.get('actual','')) if proof else '',
            '证据　'+str(proof.get('evidence','')) if proof else '')
    for item in report['objects']:
        add('业务对象',[item['id']],item['title']+' · '+item['id'],
            item.get('description'), '关键属性　'+'、'.join(item.get('fields',[])),
            '生命周期　'+item.get('lifecycle','待梳理'),'权限　'+item.get('permissions','待梳理'),
            '关联控件　'+'、'.join(item.get('controls',[])))
    for edge in report['relations']:
        add('对象关系',[edge['from'],edge['to']],objects[edge['from']]+' → '+objects[edge['to']],
            edge['title']+' · '+edge['cardinality'])
    paths = {c['id']:c['path'] for c in report['controls']}
    for flow in report['flows']:
        add('读写入口',flow['owners'],paths.get(flow['source'],flow['source'])+' · '+flow['event'],
            '触发　'+flow['source']+' → '+(flow['target'] or '无界面目标'),
            '读取　'+('、'.join(flow['reads']) or '无登记'),
            '写入　'+('、'.join(flow['writes']) or '无登记'),
            '影响　'+('、'.join(flow['outputs']) or '无登记'))
    for b in report['boards']:
        add('画板核对',[o['id'] for o in report['objects'] if set(b['controls']).intersection(o.get('controls',[]))],
            b['tool']+' · '+b['label']+' · '+b['status'],b['file']+' · '+b['node'],
            '绑定控件　'+'、'.join(b['controls']))
    if report['issues']:
        add('未完成项',[], '当前检查范围内的缺口', *report['issues'])
    return result


def render(report, fmt):
    if fmt == 'json':
        return json.dumps(report, ensure_ascii=False, indent=2) + '\n'
    title = f"{report['project']} · {report['version']} · r{report['revision']}"
    summary = '已登记范围检查通过，开发前仍需评审' if report['ready'] else '仍需核对，不能据此判定可交付'
    if fmt == 'md':
        lines = ['# '+title, '', summary, '']
        last = None
        for group, _, name, parts in sections(report):
            if group != last:
                lines.extend(['## '+group,''])
                last = group
            lines.extend(['### '+escape(name),'',*['- '+escape(v) for v in parts],''])
        return '\n'.join(lines)+'\n'
    switches = '<button data-filter="" aria-pressed="true">全部对象</button>' + ''.join(
        '<button data-filter="'+o['id']+'" aria-pressed="false">'+escape(o['title'])+'</button>'
        for o in report['objects'])
    groups = {}
    for group, keys, name, parts in sections(report):
        groups.setdefault(group,[]).append('<article data-ids="'+escape(keys)+'"><h3>'+escape(name)+'</h3>'+
            ''.join('<p>'+escape(v)+'</p>' for v in parts)+'</article>')
    cards = ''.join('<section><h2>'+name+'</h2><div>'+''.join(rows)+'</div></section>' for name,rows in groups.items())
    return '''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>业务对象与验收</title><style>
*{box-sizing:border-box}body{margin:0;color:#1d3247;background:#f5f7fa;font:15px/1.65 system-ui,sans-serif}
main{max-width:1180px;width:93%;margin:36px auto}h1{margin:2px 0;font-size:26px}h2{font-size:19px;margin:27px 0 10px}
section>div{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,330px),1fr));gap:14px}
h3{font-size:16px;margin:0 0 8px;color:#173d6e}article{padding:17px 20px;border:1px solid #dbe4ee;background:white;border-radius:10px;overflow-wrap:anywhere}
p{margin:4px 0;color:#4b5e75}small{color:#426793}strong{color:#895207}
nav{position:sticky;top:0;padding:15px 0;display:flex;flex-wrap:wrap;gap:7px;background:#f5f7fa;border-bottom:1px solid #dbe4ee}
button{font:inherit;font-size:14px;padding:6px 14px;border-radius:7px;cursor:pointer;color:#234166;background:white;border:1px solid #dbe4ee}
button[aria-pressed=true]{background:#2654b8;color:white}
</style><main><small>''' + escape(title) + '''</small><h1>业务对象与验收</h1><strong>''' + summary + '''</strong>
<p>选择对象查看关联决定、关系和读写入口。底部未完成项按整份报告统计。</p><nav>''' + switches + '</nav>'+cards+'''</main>
<script>
for(const b of document.querySelectorAll('button')) b.onclick=()=>{
  for(const o of document.querySelectorAll('button')) o.setAttribute('aria-pressed',String(o===b));
  for(const row of document.querySelectorAll('article'))
    row.hidden=!!(b.dataset.filter && row.dataset.ids && !row.dataset.ids.split(' ').includes(b.dataset.filter));
  for(const section of document.querySelectorAll('section')) section.hidden=!section.querySelector('article:not([hidden])');
  window.scrollTo(0,0);
}
</script></html>'''


def main():
    here = Path(__file__).resolve().parent
    ws = runpy.run_path(str(here / 'workspace.py'))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ws['DEFAULT'])
    parser.add_argument('--object')
    parser.add_argument('--control')
    parser.add_argument('--version')
    parser.add_argument('--scan', type=Path)
    parser.add_argument('--strict', action='store_true', help='有缺口或无实测时退出码为 2')
    parser.add_argument('--format', choices=['md','json','html'], default='md')
    parser.add_argument('--out', type=Path, help='新文件，不覆盖原有报告')
    args = parser.parse_args()
    try:
        report = assess(args.root.resolve(), ws, args.version, args.object, args.control,
                        ws['read_json'](args.scan) if args.scan else None)
        result = render(report, args.format)
        if args.out:
            with args.out.open('x', encoding='utf8') as f:
                f.write(result)
        else:
            print(result, end='')
        if args.strict and not report['ready']:
            parser.exit(2, '存在未核对项，请查看评审报告。\n')
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error) as error:
        parser.exit(1, str(error)+'\n')


if __name__ == '__main__':
    main()
