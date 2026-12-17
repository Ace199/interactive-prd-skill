"""Run with python -I -B -X utf8 test_handoff.py. All workspaces are disposable."""
import json
from pathlib import Path
import sqlite3
from contextlib import closing
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
TOOL = HERE / 'setup_prd.py'
PYTHON = [sys.executable, '-I', '-B', '-X', 'utf8']


class SetupTests(unittest.TestCase):
    def setUp(self):
        area = tempfile.TemporaryDirectory()
        self.addCleanup(area.cleanup)
        self.project = Path(area.name).resolve() / '测试 项目'
        self.project.mkdir()
        self.rules = self.project / 'AGENTS.md'
        self.prd = self.project / 'prd'
        self.meta = ['--id', 'demo', '--source', '需求.md §2', '--scope', '状态筛选']
        self.args = [*self.meta, '--design', 'html']
        self.start = ['--title', '项目示例', *self.args]

    def tool(self, command, *options, project=None, fail=False):
        run = subprocess.run([*PYTHON, TOOL, command, project or self.project, *options],
                             capture_output=True, encoding='utf8')
        if fail:
            self.assertNotEqual(run.returncode, 0, run.stdout)
        else:
            self.assertEqual(run.returncode, 0, run.stderr)
        return run.stdout

    def test_plan_then_new_workspace_and_duplicate(self):
        state = json.loads(self.tool('plan'))
        self.assertEqual(state['mode'], '新建')
        self.assertEqual(list(self.project.iterdir()), [])
        self.tool('init', *self.start)
        self.assertTrue((self.prd / 'requirements/prd.sqlite').is_file())
        self.assertIn('需求.md §2', self.rules.read_text(encoding='utf8'))
        self.assertEqual(json.loads(self.tool('plan'))['mode'], '维护')
        original = {p:p.read_bytes() for p in self.project.rglob('*') if p.is_file()}
        self.tool('init', *self.start, fail=True)
        self.tool('init', *self.start, project=self.prd, fail=True)
        self.assertEqual(original, {p:p.read_bytes() for p in self.project.rglob('*') if p.is_file()})

    def test_existing_entry_singular_rules_and_design(self):
        legacy = self.project / 'AGENT.md'
        legacy.write_bytes(b'original rules')
        entry = self.prd / 'prototype/index.html'
        entry.parent.mkdir(parents=True)
        html = b'<!doctype html><html><body><button>Keep me</button></body></html>'
        entry.write_bytes(html)
        self.assertEqual(json.loads(self.tool('plan'))['mode'], '接入已有页面')
        self.tool('init', '--title', '已有原型', *self.meta, '--design', 'sync', '--board', 'Pencil UI.pen 记录页')
        self.assertEqual(entry.read_bytes(), html)
        self.assertFalse(self.rules.exists())
        self.assertTrue(legacy.read_bytes().startswith(b'original rules'))
        self.assertIn('Pencil UI.pen 记录页', legacy.read_text(encoding='utf8'))

    def test_record_keeps_original_rules_and_rejects_other_id(self):
        alternate = self.project / 'AGENT.md'
        alternate.write_bytes(b'unchanged')
        prefix = b'\xef\xbb\xbf# Rules\r\nLocal policy\r\n'
        self.rules.write_bytes(prefix)
        self.tool('init', *self.start)
        suffix = b'\r\n## Keep this\r\n'
        self.rules.write_bytes(self.rules.read_bytes()+suffix)
        revised = [*self.meta, '--design', 'reference', '--board', 'Figma f1 / page2']
        self.tool('record', *revised)
        updated = self.rules.read_bytes()
        self.assertTrue(updated.startswith(prefix) and updated.endswith(suffix))
        self.assertEqual(updated.count(b'<!-- interactive-prd:begin -->'), 1)
        self.assertIn(b'Figma f1 / page2', updated)
        self.assertNotIn(b'\n', updated.replace(b'\r\n', b''))
        self.tool('record', *revised)
        self.tool('record', '--id', 'wrong', *revised[2:], fail=True)
        self.assertEqual(updated, self.rules.read_bytes())
        self.assertEqual(alternate.read_bytes(), b'unchanged')

    def test_bad_inputs_and_incomplete_workspace_leave_no_new_files(self):
        self.tool('init', '--title', '无画板', *self.meta, '--design', 'first', fail=True)
        self.assertEqual(list(self.project.iterdir()), [])
        self.rules.write_text('<!-- interactive-prd:begin -->', encoding='utf8')
        self.tool('init', *self.start, fail=True)
        self.assertFalse(self.prd.exists())
        self.rules.write_bytes(b'normal')
        packed = self.prd / 'prototype/data/prd-pack.js'
        packed.parent.mkdir(parents=True)
        packed.write_bytes(b'keep')
        self.assertEqual(json.loads(self.tool('plan'))['mode'], '核对冲突')
        self.tool('init', *self.start, fail=True)
        self.assertEqual(packed.read_bytes(), b'keep')
        self.assertEqual(self.rules.read_bytes(), b'normal')
        self.assertFalse((self.prd / 'project.json').exists())

    def test_board_is_continuous_by_default_and_can_switch_or_stop(self):
        self.tool('init', '--title', '记录页', *self.meta, '--board', 'Pencil docs/ui.pen 记录页')
        initial = self.rules.read_bytes()
        self.assertIn('持续共同维护'.encode(), initial)
        self.assertIn('Pencil docs/ui.pen'.encode(), initial)
        annotated = initial.replace(b'<!-- interactive-prd:end -->', b'Custom note\n<!-- interactive-prd:end -->')
        self.rules.write_bytes(annotated)
        workspace = {p:p.read_bytes() for p in self.prd.rglob('*') if p.is_file()}
        args = ['--id', 'demo', '--board', 'Figma f1 / 17:1 记录页']
        self.tool('board', *args)
        self.assertEqual(self.rules.read_bytes(), annotated.replace(
            'Pencil docs/ui.pen 记录页'.encode(), 'Figma f1 / 17:1 记录页'.encode()))
        changed = self.rules.read_bytes()
        self.tool('board', *args)
        self.tool('board', '--id', 'other', '--board', 'Pencil wrong.pen', fail=True)
        self.tool('board', '--id', 'demo', fail=True)
        self.assertEqual(self.rules.read_bytes(), changed)
        self.tool('board', '--id', 'demo', '--design', 'html')
        self.assertNotIn('Figma', self.rules.read_text(encoding='utf8'))
        self.assertIn('只维护 HTML', self.rules.read_text(encoding='utf8'))
        self.assertEqual(workspace, {p:p.read_bytes() for p in self.prd.rglob('*') if p.is_file()})

    def test_adopt_board_later_with_old_or_missing_handoff(self):
        self.tool('init', *self.start)
        legacy = self.rules.read_bytes().replace('画板约定 · '.encode(), b'')
        self.rules.write_bytes(legacy)
        self.tool('board', '--id', 'demo', '--board', 'Pencil docs/ui.pen')
        text = self.rules.read_text(encoding='utf8')
        self.assertNotIn('只维护 HTML', text)
        self.assertIn('持续共同维护', text)
        self.assertIn('需求.md §2', text)
        self.rules.write_bytes(b'# Existing project\r\n')
        self.tool('board', '--id', 'demo', '--board', 'Figma page 1')
        self.assertTrue(self.rules.read_bytes().startswith(b'# Existing project\r\n'))
        self.tool('board', '--id', 'demo', '--board', 'Figma page 2', '--design', 'reference')
        revised = self.rules.read_text(encoding='utf8')
        self.assertEqual(revised.count('<!-- interactive-prd:begin -->'), 1)
        self.assertNotIn('Figma page 1', revised)
        self.assertNotIn('持续共同维护', revised)
        self.assertIn('画板仅供参考', revised)
        self.assertIn('Figma page 2', revised)

    def test_incompatible_original_is_detected_before_install(self):
        page = self.prd / 'prototype/index.html'
        page.parent.mkdir(parents=True)
        html = b'<!doctype html><html><body><script type="module" src="./app.js"></script></body></html>'
        page.write_bytes(html)
        self.tool('init', *self.start, fail=True)
        self.assertEqual(page.read_bytes(), html)
        self.assertFalse(self.rules.exists())
        self.assertEqual(list(self.prd.iterdir()), [page.parent])

    def test_two_isolated_projects_and_seed(self):
        seed = self.project / 'seed.json'
        graph = dict(controls=[dict(id='page', parentId=None, title='页面', kind='page', order=1)],
                     interactions=[], flows=[])
        seed.write_text(json.dumps(dict(id='demo', version='0.1', structure=graph)), encoding='utf8')
        self.tool('init', *self.start, '--seed', seed)
        other = self.project.parent / '独立项目'
        other.mkdir()
        self.tool('init', '--title', '第二个项目', '--id', 'other', *self.args[2:], project=other)
        for root, project_id, count in [(self.project, 'demo', 1), (other, 'other', 0)]:
            database = root / 'prd/requirements/prd.sqlite'
            with closing(sqlite3.connect(database.as_uri()+'?mode=ro', uri=True)) as db:
                self.assertEqual(db.execute('SELECT project FROM state').fetchone()[0], project_id)
                self.assertEqual(db.execute('SELECT count(*) FROM controls').fetchone()[0], count)
            self.assertIn(project_id, (root / 'AGENTS.md').read_text(encoding='utf8'))


if __name__ == '__main__':
    unittest.main()
