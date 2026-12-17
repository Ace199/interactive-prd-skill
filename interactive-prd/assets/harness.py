"""Serve one project on loopback. Only the same-origin reader may publish a revision."""
import argparse
from contextlib import closing
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import runpy
import sqlite3
from urllib.parse import unquote
import webbrowser

HERE = Path(__file__).resolve().parent
ws = runpy.run_path(str(HERE / 'workspace.py'))
ROOT = ws['DEFAULT']
PORT = 18776
MIME = {'.html': 'text/html; charset=utf-8', '.css': 'text/css; charset=utf-8',
        '.js': 'text/javascript; charset=utf-8', '.svg': 'image/svg+xml', '.png': 'image/png',
        '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.webp': 'image/webp', '.woff2': 'font/woff2'}
JSON = 'application/json; charset=utf-8'


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(30)

    def reply(self, status, body=b"", mime="text/plain; charset=utf-8", attachment=False):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        if attachment:
            self.send_header('Content-Disposition', 'attachment')
        self.end_headers()
        if body:
            self.wfile.write(body)

    def trusted_host(self):
        return self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"

    def do_GET(self):
        if not self.trusted_host():
            return self.reply(403)
        path = self.path.split("?", 1)[0]
        if path == "/":
            path = "/prd.html"
        if path == '/review':
            report = runpy.run_path(str(HERE / 'review.py'))
            try:
                result = report['assess'](ROOT, ws)
                return self.reply(200, report['render'](result, 'html').encode(), MIME['.html'])
            except (OSError, ValueError, KeyError, TypeError, sqlite3.Error) as err:
                return self.reply(422, ('无法核对对象资料 · ' + str(err)).encode())
        if path == '/api/runtime':
            return self.reply(200, ws['encode'](ws['releases']['status'](ROOT, online=True)).encode(), JSON)
        if path == '/runtime/project-data.js':
            with closing(ws['connect'](ROOT)) as db, db:
                db.execute('BEGIN')
                data = ws['load'](db)
                cfg = ws['read_json'](ROOT / 'project.json')
                ws['validate'](data, cfg)
                script = ws['reader_data'](cfg, data, ROOT)
            return self.reply(200, script.encode(), MIME['.js'])
        log = unquote(path)
        if re.fullmatch(r'/prototype/doc/开发日志/\d{4}-\d\d-\d\d/[\w-]+\.md', log):
            file = ROOT / log[1:]
            if file.is_file() and file.resolve() == file:
                return self.reply(200, file.read_bytes())
            return self.reply(404)
        snapshot = re.fullmatch(r'/versions/[a-f0-9]{32}\.html', path)
        if re.fullmatch(r'/(?:index\.html|(?:css|data|js|assets)/[^/]+)', path):
            path = '/prototype' + path
        if not snapshot and not re.fullmatch(
                r'/(?:prd\.html|runtime/[\w.-]+\.(?:js|css)|prototype/(?:(?:prd|index)\.html|'
                r'(?:css|data|js|assets)/[\w.-]+\.(?:css|js|svg|png|jpe?g|webp|woff2)))', path):
            return self.reply(404)
        file = ROOT / path[1:]
        if not file.is_file() or file.resolve() != file:
            return self.reply(404)
        self.reply(200, file.read_bytes(), MIME[file.suffix], bool(snapshot))

    def do_POST(self):
        if self.path not in ('/api/save', '/api/export'):
            return self.reply(404)
        if not self.trusted_host() or self.headers.get('Origin') != 'http://' + self.headers['Host']:
            return self.reply(403)
        if self.headers.get('X-PRD-Project') != '1' or self.headers.get('Transfer-Encoding'):
            return self.reply(403)
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 96 * 1024 * 1024:
                return self.reply(413)
            raw = self.rfile.read(size)
            if len(raw) != size:
                return self.reply(400)
            if self.path == '/api/export':
                kind = self.headers.get('X-PRD-Format')
                if kind not in ('PRD', 'Spec'):
                    return self.reply(400)
                ext = 'zip' if raw.startswith(b'PK\x03\x04') else 'md'
                if ext == 'md':
                    raw.decode('utf-8')
                name = f'exports/{kind}-{hashlib.sha256(raw).hexdigest()[:12]}.{ext}'
                ws['write'](ws['safe'](ROOT, name), raw)
                result = dict(path=name)
            else:
                if self.headers.get_content_type() != 'application/json':
                    return self.reply(415)
                result = ws['transaction'](ROOT, json.loads(raw))
        except ws['Conflict'] as error:
            return self.reply(409, str(error).encode())
        except (KeyError, ValueError, TypeError, AttributeError, OverflowError, RecursionError, sqlite3.IntegrityError):
            return self.reply(400, '项目数据或原型快照未通过校验，原资料保留。'.encode())
        except (OSError, sqlite3.Error):
            return self.reply(503, '项目无法写入，请检查文件权限、占用或剩余空间。'.encode())
        self.reply(200, ws['encode'](result).encode(), JSON)


def make_server(port=PORT):
    ws['transaction'](ROOT)
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-open", action="store_true")
    parser.add_argument("--port", type=int, default=PORT)
    options = parser.parse_args()
    try:
        service = make_server(options.port)
    except OSError as err:
        raise SystemExit(f"本机服务无法启动。请检查端口和文件权限。{err}")
    with service:
        url = f"http://127.0.0.1:{service.server_port}/prd.html"
        print(f"交互式 PRD   {url}\n项目   {ROOT}\n请保持此窗口打开，按 Ctrl+C 停止。")
        if not options.no_open:
            webbrowser.open(url)
        try:
            service.serve_forever()
        except KeyboardInterrupt:
            pass
