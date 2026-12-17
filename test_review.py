"""Exercise the installed pair in disposable projects with synthetic data."""
from contextlib import closing
import json
from pathlib import Path
import runpy
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
PY = [sys.executable, '-I', '-B', '-X', 'utf8']


class Workflow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name).resolve() / '示例 工作区'
        self.project.mkdir()
        self.prd = self.project / 'prd'
        self.entry = self.prd / 'prototype/index.html'
        self.domain = self.prd / 'decisions/domain.json'
        self.runtime = self.prd / 'runtime'
        dest = self.prd / '.agents/skills'
        self.cmd(ROOT / 'install.py', '--dest', dest)
        self.init = dest / 'interactive-prd-init/setup_prd.py'

    def cmd(self, *args, code=0):
        proc = subprocess.run([*PY, *args], cwd=self.project, capture_output=True, encoding='utf8')
        self.assertEqual(proc.returncode, code, proc.stderr or proc.stdout)
        return proc.stdout

    def setup(self, *args, code=0):
        self.cmd(self.init, 'init', self.project, '--id', 'sample', '--title', '记录',
                 '--scope','测试状态筛选', '--source','需求.md', '--design','html', *args, code=code)

    def review(self, *args, code=0):
        return json.loads(self.cmd(self.runtime / 'review.py','--format','json', *args, code=code))

    def records(self):
        file = self.project / 'demo.json'
        file.write_text(json.dumps(dict(states=['A','B'],rows=[dict(name='</script>例',status='A')])))
        self.setup('--records',file)
        self.model = dict(project='sample',
            objects=[dict(id='row',title='记录',controls=['filter'],aliases=['rows']),
                     dict(id='condition',title='条件',controls=['search'])],
            relations=[dict(id='filters',title='筛选',cardinality='一对多',**{'from':'condition','to':'row'})],
            rules=[dict(id='editing',decision='confirmed',title='操作记录',source='需求.md',
                        objects=['row','condition'],controls=['search','filter','clear','edit','name','status','save','cancel'],
                        expected='编辑后更新当前列表',steps=['修改','保存'],writes=['rows'])])
        self.publish()

    def publish(self):
        self.domain.write_text(json.dumps(self.model), encoding='utf8')
        self.cmd(self.runtime / 'pack.py')

    def check_entry(self):
        html = self.entry.read_text(encoding='utf8')
        self.assertIn('context: () => ({page:', html)
        self.assertEqual(html.count('data-prd-build'), 1)
        self.assertIn('data/prd-versions.js', html)
        self.assertNotIn('data/prd-versions.js', (self.prd/'prototype/data/prd-pack.js').read_text(encoding='utf8'))

    def edit(self, change):
        tool = self.runtime/'workspace.py'
        rows = json.loads(self.cmd(tool, 'dump'))
        change(rows['records'])
        file = self.project/'edit.json'
        file.write_text(json.dumps(rows), encoding='utf8')
        self.cmd(tool, 'apply', file)

    def test_one_build_script(self):
        self.entry.parent.mkdir(exist_ok=True)
        tag = '<script defer src="./data/prd-versions.js" data-prd-build></script>'
        self.entry.write_text('<html><head>'+tag+'</head><body><button>OK</button></body></html>')
        self.setup('--attach', self.entry)
        self.check_entry()
        self.assertNotIn('原型入口需加载', str(self.review()['issues']))

    def test_finish_refuses_stale_pack_and_untrusted_projection(self):
        self.records()
        self.check_entry()
        self.assertIn('--finish', (self.project/'AGENTS.md').read_text(encoding='utf8'))
        self.assertEqual(self.review('--finish',code=2)['maintenance']['reader']['counts']['notes'],8)
        self.entry.write_text(self.entry.read_text(encoding='utf8').replace('编辑记录','变化'),encoding='utf8')
        before = {f:f.read_bytes() for f in self.prd.rglob('*') if f.is_file()}
        report = self.review('--finish','--gaps',code=2)
        self.assertIn('离线包未同步', str(report['issues']))
        self.assertIsNone(report['maintenance']['reader'])
        self.assertEqual(before, {f:f.read_bytes() for f in self.prd.rglob('*') if f.is_file()})
        self.publish()
        (self.runtime/'project-data.js').write_text('throw Error("must not run")')
        report = self.review('--finish',code=2)
        self.assertIn('project-data.js',str(report['issues']))
        self.assertIsNone(report['maintenance']['reader'])

    def test_local_evidence_and_related_controls(self):
        self.records()
        model = self.model
        model['rules'] = [dict(id=k, title=k, objects=['row'], decision='confirmed', controls=[k],
                               source='spec', expected='ok', steps=['check']) for k in
                          ('search','filter','clear','edit','name','status','save','cancel')]
        self.publish()
        report = self.review()
        stages = ('standalone','embedded','return','exception')
        for rule, row in zip(model['rules'],report['rules']):
            rule['verification'] = dict(result='pass',actual='ok',evidence='test',fingerprint=row['fingerprint'],
                                        stages={s:'test '+s for s in stages})
        model['acceptance'] = {k:dict(result='pass',evidence='test',fingerprint=report['fingerprint']) for k in stages}
        self.publish()
        self.assertTrue(self.review('--finish')['ready'])
        self.edit(lambda d: d['items']['search'].update(purpose='搜索改动'))
        self.assertEqual(self.review('--finish',code=2)['retest'], ['search'])
        self.assertEqual(self.review('--object','记录')['retest'], ['search'])
        single = self.review('--control','name','--finish')
        self.assertEqual([r['id'] for r in single['rules']],['name'])
        self.assertEqual(single['stages']['embedded'],'范围实测')
        self.assertIn('search',self.review('--control','list')['retest'])
        model['rules'][4]['verification']['stages'].pop('return')
        self.publish()
        self.assertIn('缺少本轮实测 · return',self.review('--control','name','--finish',code=2)['issues'])
        self.edit(lambda d: d['structure']['flows'][0].update(writes=['price']))
        changed = self.review()['retest']
        self.assertIn('filter', changed)
        self.assertIn('search',self.review('--control','filter')['retest'])
        self.assertEqual(self.review('--rule','filter','--gaps')['retest'], ['filter'])
        self.cmd(self.runtime/'review.py','--rule','absent',code=1)
        self.cmd(self.runtime/'review.py','--rule','filter','--control','save',code=1)
        self.assertNotIn('name', changed)

    def test_scoped_prototype_and_parent_notes(self):
        self.records()
        self.model['rules'] = [dict(id=k, objects=['row'], controls=[k], decision='confirmed', source='src',
                                    steps=['check'], expected='ok') for k in ('search','name','status')]
        html = self.entry.read_text(encoding='utf8').replace('</head>',
                '<script defer src="./js/name.js" data-prd-controls="name"></script>'
                '<link rel="stylesheet" href="./css/search.css" data-prd-controls="search"></head>')
        self.entry.write_text(html, encoding='utf8')
        script = self.entry.parent/'js/name.js'
        sheet = self.entry.parent/'css/search.css'
        script.write_text('void 1')
        sheet.write_text('button{color:blue}')
        self.publish()
        def signatures():
            return {r['id']:r['fingerprint'] for r in self.review()['rules']}
        def changes():
            return sorted(k for k,v in signatures().items() if start[k]!=v)
        start = signatures()
        script.write_text('void 2')
        self.publish()
        self.assertEqual(changes(), ['name'])
        sheet.write_text('button{color:red}')
        self.publish()
        self.assertEqual(changes(), ['name','search'])
        self.entry.write_text(html.replace('编辑记录','修改记录'), encoding='utf8')
        self.publish()
        self.assertEqual(changes(), ['name','search','status'])
        self.edit(lambda d:d['items'].update(form=d['items'].pop('name')))
        start = signatures()
        self.assertEqual(self.review('--control','name')['rules'][0]['bindings'][0]['note'],'form')
        self.edit(lambda d:d['items']['form'].update(rule='新约定'))
        self.assertEqual(changes(), ['name','status'])
        self.entry.write_text(html.replace('controls="name"', 'controls="absent"'), encoding='utf8')
        self.publish()
        self.assertIn('未知控件',str(self.review()['issues']))

    def test_differences_and_legacy_proof(self):
        self.records()
        rule = self.model['rules'][0]
        review = runpy.run_path(str(self.runtime/'review.py'))
        legacy = review['fingerprint']([self.review()['fingerprint'],rule])
        rule['verification'] = dict(result='fail',actual='<script>bad()</script>',evidence='screen', fingerprint=legacy)
        self.publish()
        scan = self.project/'scan.json'
        scan.write_text('[{"id":"save","instances":1}]')
        report = self.review('--scan',scan,'--gaps')
        self.assertNotIn('flows',report)
        diff = report['differences'][0]
        self.assertEqual(diff['status'],'行为不一致')
        rows = {b['control']:b for b in diff['bindings']}
        self.assertEqual(rows['save']['visibility'],'本次画面已见')
        self.assertEqual(rows['edit']['visibility'],'本次画面未见')
        self.assertTrue(rows['save']['rule'])
        text = self.cmd(self.runtime/'review.py','--format','html','--gaps')
        self.assertIn('行为不一致',text)
        self.assertIn('&lt;script&gt;bad()',text)
        self.assertNotIn('<script>bad()',text)
        rule['verification']['result'] = 'pass'
        self.publish()
        self.assertEqual(self.review()['rules'][0]['status'],'已验证')
        self.edit(lambda d: d['items']['filter'].update(purpose='变更'))
        self.assertIn('待复测',self.review()['differences'][0]['status'])

    def test_unrelated_object_and_relation(self):
        self.records()
        self.model['objects'].append(dict(id='invoice',title='发票'))
        self.publish()
        first = self.review()['rules'][0]['fingerprint']
        self.model['objects'][-1]['title'] = '发票抬头'
        self.publish()
        self.assertEqual(first, self.review()['rules'][0]['fingerprint'])
        self.model['relations'][0]['cardinality'] = '一对一'
        self.publish()
        self.assertNotEqual(first, self.review()['rules'][0]['fingerprint'])

    def test_plan_and_empty(self):
        (self.project/'需求.md').write_text('# 原文\n## 交互', encoding='utf8')
        (self.project/'界面.pen').touch()
        (self.project/'sample.html').touch()
        (self.project/'.env').touch()
        plan = json.loads(self.cmd(self.init, 'plan', self.project))
        self.assertTrue(plan['createsLog'])
        self.assertEqual({s['kind'] for s in plan['candidates']},{'画板','原型','资料'})
        self.assertFalse(self.entry.exists())
        self.setup()
        self.check_entry()
        report = self.review('--strict', code=2)
        self.assertIn('缺少控件', report['issues'])
        self.assertFalse(report['ready'])
        self.assertEqual(len(json.loads((self.prd/'decisions/index.json').read_text(encoding='utf8'))['entries']),1)

    def test_attach_external(self):
        old = self.project / 'demo'
        old.mkdir()
        (old/'style.css').write_text('button { color: blue }')
        page = old/'index.html'
        html = '<html><head><link rel="stylesheet" href="style.css"></head><body><button id="add">Add</button></body></html>'
        page.write_text(html)
        self.setup('--attach', page)
        self.check_entry()
        self.assertEqual(page.read_text(),html)
        self.assertIn('color: blue', self.entry.read_text(encoding='utf8'))
        self.assertIn('data-prd="add"',self.entry.read_text(encoding='utf8'))
        self.assertFalse(self.review()['ready'])
        self.assertIn('尚未映射', str(self.review('--control','add','--finish',code=2)['issues']))
        self.cmd(self.runtime/'workspace.py','portable')

    def test_standard_backup(self):
        self.entry.parent.mkdir(exist_ok=True)
        html = b'<html><body><button>Add</button></body></html>'
        self.entry.write_bytes(html)
        self.setup('--attach',self.entry)
        self.assertEqual(self.entry.with_suffix('.html.bak').read_bytes(),html)
        self.assertIn('legacy-1',self.entry.read_text(encoding='utf8'))

    def test_bad_adapter_preserves_original(self):
        self.entry.parent.mkdir(exist_ok=True)
        self.entry.write_text('<html><body><script type="module" src="bad"></script></body></html>')
        original = self.entry.read_bytes()
        self.setup('--attach',self.entry,code=1)
        self.assertEqual(self.entry.read_bytes(),original)
        self.assertFalse(self.domain.parent.exists())

    def test_evidence_and_recheck(self):
        self.records()
        self.assertNotIn('</script>例',self.entry.read_text(encoding='utf8'))
        report = self.review('--object','记录')
        self.assertEqual(len(report['objects']),2)
        self.assertEqual(len(report['rules']),1)
        self.assertEqual(self.review('--control','filter')['rules'][0]['id'],'editing')
        rule = self.model['rules'][0]
        rule['verification'] = dict(result='fail', actual='列表未更新', evidence='实测一',
                                    fingerprint=report['rules'][0]['fingerprint'])
        self.model['acceptance'] = {k:dict(result='pass', evidence='实测', fingerprint=report['fingerprint'])
                                    for k in ('standalone','embedded','return','exception')}
        self.publish()
        self.assertEqual(self.review('--strict',code=2)['rules'][0]['status'],'行为不一致')
        rule['verification'].update(result='pass',actual='列表更新')
        self.publish()
        self.assertTrue(self.review('--strict')['ready'])
        scan = self.project / 'scan.json'
        scan.write_text('[{"id":"unregistered","instances":1}]')
        self.assertIn('unregistered', self.review('--scan',scan,'--strict',code=2)['unknown'])
        self.entry.write_text(self.entry.read_text(encoding='utf8').replace('编辑记录','修改记录'),encoding='utf8')
        self.publish()
        self.assertIn('待复测',self.review('--strict',code=2)['rules'][0]['status'])

    def test_board_and_isolation(self):
        self.records()
        self.model['boards'] = [dict(id='field',tool='Figma',file='example',node='1:2',
                                     label='筛选',controls=['filter'])]
        self.publish()
        proof = self.review()['boards'][0]
        self.assertEqual(proof['status'],'待回读')
        self.model['boards'][0]['verification'] = dict(node='1:2',label='筛选器',
            fingerprint=proof['fingerprint'], evidence='已读取节点')
        self.publish()
        self.assertIn('不一致',self.review()['boards'][0]['status'])
        self.model['project']='another'
        self.domain.write_text(json.dumps(self.model))
        self.cmd(self.runtime/'review.py',code=1)

    def test_historical_domain_only(self):
        self.records()
        ws = runpy.run_path(str(self.runtime/'workspace.py'))
        with closing(ws['connect'](self.prd)) as db:
            before = ws['load'](db)
        stamp = ws['digest'](ws['read_json'](self.prd/'project.json'),before)
        doc = dict(domain=self.model,base=before['items'],updates={},baseStructure=before['structure'],
                   revision=0,baseName='first',buildHash='abc')
        before['editions'].append(dict(name='0.1',next='0.2',time='2026-01-01T00:00:00Z',note='',
                                      controls=[],logs=[],document=doc))
        before['revision'] += 1
        ws['transaction'](self.prd,dict(records=before,expected=stamp))
        self.model['rules'][0]['expected']='后续决定'
        self.publish()
        self.assertNotEqual(self.review('--version','0.1')['rules'][0]['expected'],'后续决定')
        self.assertEqual(self.review()['rules'][0]['expected'],'后续决定')
        self.cmd(self.runtime/'review.py','--version','unknown',code=1)
        self.cmd(self.runtime/'review.py','--version','0.1','--finish',code=1)
        self.cmd(self.runtime/'review.py','--version','0.1','--scan',self.domain,code=1)


if __name__ == '__main__':
    unittest.main()
