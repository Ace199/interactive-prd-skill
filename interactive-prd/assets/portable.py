"""Project-local runtime status, with one public version request per user per week."""
import json
import os
from pathlib import Path
import re
import tempfile
import time
from urllib.request import urlopen

URL = 'https://raw.githubusercontent.com/Ace199/interactive-prd-skill/main/interactive-prd/assets/version.json'
WEEK = 7 * 24 * 60 * 60


def version(value):
    if isinstance(value, str) and re.fullmatch(r'(0|[1-9]\d{0,5})(?:\.(?:0|[1-9]\d{0,5})){2}', value):
        return value
    return None


def number(value):
    return tuple(map(int, value.split('.'))) if value else ()


def metadata(path):
    try:
        obj = json.loads(path.read_text(encoding='utf-8-sig'))
        return obj if isinstance(obj, dict) else {}
    except (OSError, ValueError):
        return {}


def cache_path():
    base = Path(os.environ.get('LOCALAPPDATA') or os.environ.get('XDG_CACHE_HOME') or Path.home())
    if not base.is_absolute() or not base.is_dir():
        base = Path.home()
    return base / '.interactive-prd-update.json'


def save_cache(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        temp.write(json.dumps(data).encode('ascii'))
    tmp = Path(temp.name)
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def fetch_version():
    with urlopen(URL, timeout=4) as response:
        raw = response.read(1025)
    if len(raw) <= 1024:
        data = json.loads(raw)
        if isinstance(data, dict):
            return version(data.get('version'))
    return None


def weekly(path, refresh=False, now=None):
    """Reserve an attempt before requesting. Other projects reuse failures too."""
    now = int(time.time() if now is None else now)
    def recent(data):
        stamp = data.get('attempt')
        return not refresh and type(stamp) is int and 0 <= now - stamp < WEEK
    data = metadata(path)
    if recent(data):
        return data
    lock = path.with_suffix('.lock')
    try:
        if lock.is_file() and now - lock.stat().st_mtime > 120:
            lock.unlink()
        lock.touch(exist_ok=False)
    except OSError:
        return metadata(path)
    try:
        data = metadata(path)
        if recent(data):
            return data
        data = dict(attempt=now, remote=version(data.get('remote')), ok=False)
        save_cache(path, data)
        try:
            current = fetch_version()
        except (OSError, ValueError, EOFError):
            current = None
        if current:
            data.update(remote=current, ok=True)
            save_cache(path, data)
        return data
    except OSError:
        return data
    finally:
        try:
            lock.unlink()
        except OSError:
            pass


def status(root, online=False, refresh=False):
    here = Path(__file__).resolve().parent
    current = version(metadata(root / 'runtime/version.json').get('version'))
    # Use the invoked Skill or the nearest installed pair. Never execute discovered files.
    candidates = [here] if here.name == 'assets' else []
    for folder in [root, root.parent, Path.home()]:
        candidates.append(folder / '.agents/skills/interactive-prd/assets')
    codex = Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex')
    candidates.append(codex / 'skills/interactive-prd/assets')
    installed = next((v for folder in candidates
                      if (v := version(metadata(folder / 'version.json').get('version')))), None)
    online = online and os.environ.get('INTERACTIVE_PRD_OFFLINE') != '1'
    data = weekly(cache_path(), refresh) if online else metadata(cache_path())
    remote = version(data.get('remote'))
    latest = max((current, installed, remote), key=number)
    return dict(current=current, installed=installed, remote=remote, latest=latest,
                update=bool(current and number(latest) > number(current)),
                checkedAt=data.get('attempt'), lastCheckOK=data.get('ok'), offline=not online)
