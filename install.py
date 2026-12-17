"""Install both Skills together. Run this from a trusted checkout with Python 3.9+."""
import argparse
import json
from pathlib import Path
import runpy
import tempfile

ROOT = Path(__file__).resolve().parent
BASE = ROOT / 'interactive-prd/assets'


def files():
    assets = runpy.run_path(str(BASE / 'workspace.py'))['ASSETS']
    return [ROOT / folder / file for folder, names in (
        ('interactive-prd-init', ['SKILL.md', 'setup_prd.py', 'onboarding.py', 'records.html']),
        ('interactive-prd', ['SKILL.md', 'README.md', *('assets/' + name for name in assets)]))
            for file in names]


def install(dest, check=False, update=False):
    dest = dest.resolve()
    if dest == ROOT or ROOT in dest.parents:
        raise ValueError('安装目录需要与源码分开')
    changes = {}
    for source in files():
        data = source.read_bytes()
        target = dest / source.relative_to(ROOT)
        if target.resolve() != target or (target.exists() and not target.is_file()):
            raise ValueError(f'请核对安装路径 {target}')
        if target.exists():
            if target.read_bytes() == data:
                continue
            if not update and not check:
                raise ValueError(f'已有不同文件 {target}。请先备份本地改动，确认后使用 --update。')
        changes[target] = data
    if check and changes:
        raise ValueError('缺失或不一致\n' + '\n'.join(str(p) for p in changes))
    for target, data in changes.items():
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as f:
            f.write(data)
        temp = Path(f.name)
        try:
            temp.replace(target)
        finally:
            temp.unlink(missing_ok=True)
    return dict(destination=str(dest), version=json.loads((BASE / 'version.json').read_text())['version'],
                changed=len(changes))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dest', type=Path, required=True, help='存放两个 Skill 的父目录')
    options = parser.add_mutually_exclusive_group()
    options.add_argument('--check', action='store_true')
    options.add_argument('--update', action='store_true', help='只覆盖同名工具文件，保留项目基座')
    args = parser.parse_args()
    try:
        print(json.dumps(install(args.dest, args.check, args.update), ensure_ascii=False))
    except (ValueError, OSError) as error:
        parser.exit(1, str(error) + '\n')
