"""Run from a checkout. Test only disposable projects and a simulated GitHub response."""
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / 'interactive-prd/assets'
tools = runpy.run_path(str(ROOT / 'install.py'))
release = runpy.run_path(str(ASSETS / 'portable.py'))
PY = [sys.executable, '-I', '-B', '-X', 'utf8']


class DistributionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.project = self.base / '测试 项目'
        self.project.mkdir()
        self.prd = self.project / 'prd'
        self.dest = self.prd / '.agents/skills'
        self.cli = ASSETS / 'workspace.py'

    def run_ok(self, *args, fail=False):
        process = subprocess.run([*PY, *args], cwd=self.project, capture_output=True, encoding='utf8')
        self.assertEqual(process.returncode == 0, not fail, process.stderr or process.stdout)
        return process.stdout

    def create(self):
        self.run_ok(ROOT / 'interactive-prd-init/setup_prd.py', 'init', self.project,
                    '--id', 'test', '--title', '范例', '--source', '测试', '--scope', '测试',
                    '--design', 'html')

    def test_shared_week_and_failed_request(self):
        cache = self.base / 'cache.json'
        weekly, week = release['weekly'], release['WEEK']
        start = 1000000
        with patch.dict(weekly.__globals__, fetch_version=lambda: '1.10.0'):
            self.assertEqual(weekly(cache, now=start)['remote'], '1.10.0')
        requests = []
        def unavailable():
            requests.append(1)
            raise OSError('offline')
        with patch.dict(weekly.__globals__, fetch_version=unavailable):
            for day in range(1, 7):
                self.assertTrue(weekly(cache, now=start + day * 86400)['ok'])
            self.assertEqual(requests, [])
            report = weekly(cache, now=start + week)
            self.assertFalse(report['ok'])
            self.assertEqual(report['remote'], '1.10.0')
            weekly(cache, now=start + 2 * week - 1)
            self.assertEqual(len(requests), 1)
            weekly(cache, now=start + 2 * week)
            self.assertEqual(len(requests), 2)
        self.assertGreater(release['number']('1.10.0'), release['number']('1.9.9'))
        self.assertIsNone(release['version']('not-a-version'))

    def test_pair_and_direct_prd(self):
        self.create()
        install = tools['install']
        with self.assertRaises(ValueError):
            install(self.dest, check=True)
        self.assertFalse(self.dest.exists())
        self.assertTrue(install(self.dest)['changed'])
        self.assertFalse(install(self.dest, check=True)['changed'])
        self.assertFalse(install(self.dest)['changed'])
        init = self.dest / 'interactive-prd-init/setup_prd.py'
        local = self.prd / 'AGENTS.md'
        local.write_text('# Local\n', encoding='utf8')
        original = (self.project / 'AGENTS.md').read_bytes()
        for path in (self.project, self.prd):
            plan = json.loads(self.run_ok(init, 'plan', path))
            self.assertEqual(plan['mode'], '维护')
            self.assertEqual(Path(plan['rules']), local)
        self.run_ok(init, 'board', self.prd, '--id', 'test', '--board', 'Pencil shared.pen')
        self.assertIn('shared.pen', local.read_text(encoding='utf8'))
        self.assertEqual((self.project / 'AGENTS.md').read_bytes(), original)
        self.assertFalse((self.prd / 'prd').exists())
        (self.dest / 'interactive-prd/assets/reader.js').unlink()
        self.assertFalse(json.loads(self.run_ok(init, 'plan', self.prd))['templateAvailable'])
        with self.assertRaises(ValueError):
            install(self.dest, check=True)

    def test_upgrade_rollback_and_detached_project(self):
        self.create()
        db = self.prd / 'requirements/prd.sqlite'
        original = db.read_bytes()
        runtime = self.prd / 'runtime'
        self.run_ok(runtime / 'workspace.py', 'portable')
        newer = self.base / 'copy/assets'
        shutil.copytree(ASSETS, newer)
        (newer / 'version.json').write_text('{"version":"9.0.1"}', encoding='utf8')
        args = [newer / 'workspace.py', '--root', self.prd]
        self.assertTrue(json.loads(self.run_ok(*args, 'status', '--offline'))['update'])
        before = (runtime / 'version.json').read_bytes()
        self.run_ok(*args, 'upgrade')
        zipfile = next((self.prd / 'versions').glob('runtime-*.zip'))
        self.assertNotEqual(before, (runtime / 'version.json').read_bytes())
        self.run_ok(*args, 'rollback', zipfile)
        self.assertEqual(before, (runtime / 'version.json').read_bytes())
        self.assertEqual(db.read_bytes(), original)
        copied = self.base / 'moved'
        shutil.copytree(self.prd, copied)
        self.run_ok(copied / 'runtime/workspace.py', 'portable')
        (copied / 'runtime/reader.js').write_text('// local edit')
        self.run_ok(copied / 'runtime/workspace.py', 'portable', fail=True)
        self.run_ok(newer / 'workspace.py', '--root', copied, 'upgrade', fail=True)
        self.assertEqual((copied / 'runtime/reader.js').read_text(), '// local edit')

    def test_broken_prototype_rolls_back_every_file(self):
        self.create()
        prototype = self.prd / 'prototype/index.html'
        prototype.write_text('<html><body><img src="../../outside.png"></body></html>')
        cli = self.prd / 'runtime/workspace.py'
        self.run_ok(cli, 'portable', fail=True)
        newer = self.base / 'copy/assets'
        shutil.copytree(ASSETS, newer)
        (newer / 'version.json').write_text('{"version":"9.0.1"}')
        before = {f: f.read_bytes() for f in self.prd.rglob('*') if f.is_file()}
        self.run_ok(newer / 'workspace.py', '--root', self.prd, 'upgrade', fail=True)
        self.assertTrue(all(f.read_bytes() == data for f, data in before.items()))


if __name__ == '__main__':
    unittest.main()
