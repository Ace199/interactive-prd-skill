"""Pack a static index.html for the PRD reader. Run python -B runtime/pack.py from the prd folder."""

import base64
import hashlib
from html import escape
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import runpy
import tempfile
from urllib.parse import quote, unquote, urlsplit

HERE = Path(__file__).resolve().parent
if 'PROJECT_ROOT' in globals():
    ROOT = globals().get('PROTOTYPE_ROOT', PROJECT_ROOT / 'prototype')
elif HERE.name == 'runtime':
    ROOT = HERE.parent / 'prototype'
else:
    ROOT = runpy.run_path(str(HERE / 'workspace.py'))['DEFAULT'] / 'prototype'
RUNTIME = ROOT.parent / 'runtime'
MIME = {
    "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "svg": "image/svg+xml",
    "gif": "image/gif", "webp": "image/webp", "avif": "image/avif", "ico": "image/x-icon",
    "woff": "font/woff", "woff2": "font/woff2", "ttf": "font/ttf", "otf": "font/otf",
    "mp4": "video/mp4", "webm": "video/webm", "mp3": "audio/mpeg", "wav": "audio/wav",
}
# Static JS asset literals, resolved against the document like img.src. No code is evaluated.
MEDIA = re.compile(r"""(['"\x60])([^'"\x60\\\r\n<>{}]+?\.(?:%s)(?:[?#][^'"\x60\s]*)?)\1""" %
                   "|".join(MIME), re.I)
URL = re.compile(r"""url\(\s*(['"]?)([^'")]+)\1\s*\)""", re.I)


def local(folder, ref):
    url = urlsplit(ref)
    name = unquote(url.path)
    if url.scheme or url.netloc or name.startswith(("/", "\\")) or ":" in name or "\\" in name:
        raise ValueError(f"Only relative project paths are supported: {ref}")
    path = (folder / name).resolve()
    if not path.is_relative_to(ROOT) and path != RUNTIME / "bridge.js":
        raise ValueError(f"Outside the prototype: {ref}")
    return path


def asset(folder, ref):
    if ref.startswith(("#", "data:")):
        return ref
    path = local(folder, ref)
    mime = MIME.get(path.suffix[1:].lower())
    if not mime:
        raise ValueError(f"Unsupported asset: {ref}")
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    fragment = urlsplit(ref).fragment
    return f"data:{mime};base64,{encoded}" + ("#" + quote(fragment) if fragment else "")


def css(folder, source):
    if re.search(r"@import\b", source, re.I):
        raise ValueError("Link stylesheets directly instead of using CSS @import.")
    def replace(match):
        return 'url("' + asset(folder, match[2].strip()) + '")'
    return re.sub(r"</(?=style\b)", r"<\/", URL.sub(replace, source), flags=re.I)


def javascript(source):
    def replace(match):
        return match[1] + asset(ROOT, match[2]) + match[1]
    return re.sub(r"</(?=script\b)", r"<\/", MEDIA.sub(replace, source), flags=re.I)


class Page(HTMLParser):
    """Preserve the original markup except at the resource tags that are replaced."""

    def __init__(self, html):
        super().__init__(convert_charrefs=False)
        self.html = html
        self.lines = [0] + [m.end() for m in re.finditer("\n", html)]
        self.edits = []
        self.scripts = []
        self.scoped_files = {}
        self.marked = False
        self.body_end = None

    def scope_file(self, attrs, path, slot):
        if "data-prd-controls" not in attrs:
            return
        keys = (attrs["data-prd-controls"] or "").split()
        if (not keys or not path.is_relative_to(ROOT)
                or not all(re.fullmatch("[a-z][a-z0-9-]{0,79}", k) for k in keys)):
            raise ValueError("data-prd-controls 只适用于原型内的独立脚本或样式表，须给出控件编号")
        self.scoped_files[slot] = dict(path=path.relative_to(ROOT).as_posix(), controls=sorted(set(keys)))

    def build_parts(self):
        # Keep the markup, resource order, inline content and every undeclared resource shared.
        # Hash after inlining so a change to an image inside a stylesheet counts as well.
        shared = hashlib.sha256(self.html.encode())
        files = []
        for kind, entries in (("edit", self.edits), ("script", self.scripts)):
            for index, entry in enumerate(entries):
                content = entry[2] if kind == "edit" else entry
                digest = hashlib.sha256(content.encode()).hexdigest()
                binding = self.scoped_files.get((kind, index))
                if binding:
                    files.append(dict(binding, hash=digest))
                else:
                    shared.update(digest.encode())
        return dict(shared=shared.hexdigest(), files=files)

    def source_offset(self):
        line, col = self.getpos()
        return self.lines[line - 1] + col

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        text = self.get_starttag_text()
        start = self.source_offset()
        end = start + len(text)
        if tag == "html":
            self.marked = True
            if "data-prd-offline" not in attrs:
                self.edits.append((end - 1, end - 1, " data-prd-offline"))
        elif tag == "base":
            raise ValueError("Use project-relative paths without <base>.")
        elif tag == "link" and "stylesheet" in attrs.get("rel", "").lower().split():
            path = local(ROOT, attrs["href"])
            source = css(path.parent, path.read_text(encoding="utf-8-sig"))
            media = escape(attrs.get("media", "all"))
            self.scope_file(attrs, path, ("edit", len(self.edits)))
            self.edits.append((start, end, f'<style media="{media}">\n{source}\n</style>'))
        elif tag in ("script", "style"):
            self.block = (start, end, attrs)
        elif tag in ("img", "image", "video", "audio", "source", "input"):
            if "srcset" in attrs:
                raise ValueError("Use one local src per media element for offline export.")
            for key in ("src", "poster", "href", "xlink:href"):
                if attrs.get(key):
                    value = escape(asset(ROOT, attrs[key]))
                    text = re.sub(r"""\s%s\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+)""" % key,
                                  lambda m: f' {key}="{value}"', text, flags=re.I)
            self.edits.append((start, end, text))

    def handle_endtag(self, tag):
        if tag == "body":
            self.body_end = self.source_offset()
        if tag not in ("script", "style"):
            return
        start, inside, attrs = self.block
        end = self.source_offset()
        source = self.html[inside:end]
        if tag == "style":
            self.edits.append((inside, end, css(ROOT, source)))
            return
        kind = attrs.get("type", "").lower()
        if kind == "module" or "async" in attrs:
            raise ValueError("Only ordered classic scripts are supported.")
        if kind not in ("", "text/javascript", "application/javascript"):
            return
        if "data-prd-build" in attrs:
            # Generated after hashing the prototype. Offline readers get it from the pack.
            self.edits.append((start, self.html.index(">", end) + 1, ""))
            return
        if "src" in attrs:
            path = local(ROOT, attrs["src"])
            self.scope_file(attrs, path, ("script", len(self.scripts)))
            source = path.read_text(encoding="utf-8-sig")
        self.scripts.append("<script>\n" + javascript(source) + "\n</script>")
        self.edits.append((start, self.html.index(">", end) + 1, ""))

    def build(self):
        self.feed(self.html)
        self.close()
        if not self.marked or self.body_end is None:
            raise ValueError("index.html must have <html> and </body> tags.")
        self.parts = self.build_parts() if self.scoped_files else None
        self.edits.append((self.body_end, self.body_end, "\n".join(self.scripts) + "\n"))
        pieces, cursor = [], 0
        for start, end, replacement in sorted(self.edits):
            pieces.extend((self.html[cursor:start], replacement))
            cursor = end
        pieces.append(self.html[cursor:])
        return "".join(pieces)


def change_log():
    """One summary per linked decision, even when listed in several modules."""
    index = ROOT / "doc/开发日志/每日需求改动记录.md"
    if not index.is_file():
        return []
    rows = {}
    for line in index.read_text(encoding="utf-8-sig").splitlines():
        if line.startswith("## 开发日志"):
            break
        match = re.fullmatch(r"\| (\d{4}-\d\d-\d\d \d\d:\d\d) \| (.+?) \| \[.+?\]\(([^)]+\.md)\) \|", line)
        if match:
            time, summary, path = match.groups()
            rows.setdefault(path, {"key": path, "time": time, "summary": summary,
                                   "signature": hashlib.sha256(line.encode("utf-8")).hexdigest()})
    return sorted(rows.values(), key=lambda row: (row["time"], row["key"]), reverse=True)


def pack_data():
    parser = Page(local(ROOT, "index.html").read_text(encoding="utf-8-sig"))
    page = parser.build()
    style = RUNTIME / "reader.css" if (ROOT.parent / "project.json").is_file() else local(HERE, "reader.css")
    if style.resolve() != style:
        raise ValueError("Reader CSS must be a project file")
    build = {"hash": hashlib.sha256(page.encode("utf-8")).hexdigest()}
    if parser.parts:
        build["parts"] = parser.parts
    return {"page": page, "style": css(style.parent, style.read_text(encoding="utf-8-sig")), "build": build}


def build_pack(data=None):
    return "window.PRD_PACK=" + json.dumps(data or pack_data(), ensure_ascii=False, separators=(",", ":")) + ";\n"


def write_asset(name, content):
    output = local(ROOT, name)
    with tempfile.NamedTemporaryFile(dir=output.parent, delete=False) as temp:
        temp.write(content.encode("utf-8"))
    Path(temp.name).replace(output)
    print(f"Created {output.name} ({output.stat().st_size:,} bytes)")


def publish():
    data = pack_data()
    write_asset("data/prd-pack.js", build_pack(data))
    # The local index is for comparison. The offline pack does not ship the project log.
    index = {**data["build"], "entries": change_log()}
    write_asset("data/prd-versions.js", "window.PRD_BUILD=" +
                json.dumps(index, ensure_ascii=False, separators=(",", ":")) + ";\n")


if __name__ == "__main__":
    publish()
    if (ROOT.parent / "project.json").is_file():
        runpy.run_path(str(HERE / "workspace.py"))["transaction"](ROOT.parent)
