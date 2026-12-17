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
        self.assertEqual(page.read_text(),html)
        self.assertIn('color: blue', self.entry.read_text(encoding='utf8'))
        self.assertIn('data-prd="add"',self.entry.read_text(encoding='utf8'))
        self.assertFalse(self.review()['ready'])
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


if __name__ == '__main__':
    unittest.main()
