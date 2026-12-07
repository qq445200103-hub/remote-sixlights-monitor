"""Mobile web dashboard, protected by an ephemeral bearer token; stdlib only."""
from __future__ import annotations
import argparse
import json
import os
import secrets
import shutil
import socket
import subprocess
import threading
import ipaddress
import time
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse
from bridge import Bridge

ROOT = Path(__file__).resolve().parent
MAX_BODY = 8192


class SixLightsServer(ThreadingHTTPServer):
    allow_reuse_address = False

    def server_bind(self):
        if os.name == 'nt':
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class LocalPairing:
    def __init__(self):
        self.lock = threading.Lock()
        self.ticket = ''
        self.expires = 0

    def issue(self):
        with self.lock:
            self.ticket = secrets.token_urlsafe(32)
            self.expires = time.monotonic() + 45
            return self.ticket

    def consume(self, value):
        with self.lock:
            if not self.ticket or time.monotonic() > self.expires or not isinstance(value, str):
                return False
            if not value.isascii() or not secrets.compare_digest(self.ticket, value):
                return False
            self.ticket = ''
            return True

class DashboardHandler(BaseHTTPRequestHandler):
    bridge: Bridge
    token: str

    def _security(self):
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")

    def _respond(self, status, obj):
        data = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self._security()
        self.end_headers()
        self.wfile.write(data)

    def _authenticated(self):
        value = self.headers.get('Authorization', '')
        return value.isascii() and secrets.compare_digest(value, 'Bearer ' + self.token)

    def _post_data(self):
        length = int(self.headers.get('Content-Length', '0'))
        if length < 1 or length > MAX_BODY:
            raise ValueError('请求体大小无效')
        data = json.loads(self.rfile.read(length))
        if not isinstance(data, dict):
            raise ValueError('请求体必须是 JSON 对象')
        return data

    def _slot_index(self, data):
        i = data.get('slot')
        if type(i) is not int or i < 0 or i >= 6:
            raise ValueError('任务位必须是 0 到 5')
        return i

    def do_GET(self):
        path = urlparse(self.path).path
        if path == '/api/state':
            if not self._authenticated():
                return self._respond(401, {'error': '未授权：请使用启动时显示的临时访问口令'})
            return self._respond(200, self.bridge.snapshot())
        if path in ('/', '/index.html', '/app.js', '/style.css'):
            file = ROOT / 'static' / (path.lstrip('/') if path != '/' else 'index.html')
            if not file.is_file():
                return self._respond(404, {'error': '找不到文件'})
            content = file.read_bytes()
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8' if file.suffix == '.html' else 'text/javascript; charset=utf-8' if file.suffix == '.js' else 'text/css; charset=utf-8')
            self.send_header('Content-Length', str(len(content)))
            self._security()
            self.end_headers()
            self.wfile.write(content)
            return
        return self._respond(404, {'error': '不存在的路径'})

    def do_POST(self):
        path = urlparse(self.path).path
        if path == '/api/pair':
            if self.client_address[0] != '127.0.0.1' or self.server.server_address[0] != '127.0.0.1':
                return self._respond(403, {'error': '此入口只供电脑本机使用'})
            try:
                ticket = self._post_data().get('ticket')
            except ValueError:
                return self._respond(400, {'error': '配对请求无效'})
            if not self.pairing.consume(ticket):
                return self._respond(401, {'error': '本机配对已过期，请从六灯窗口重新打开'})
            return self._respond(200, {'token': self.token})
        if not self._authenticated():
            return self._respond(401, {'error': '未授权'})
        try:
            data = self._post_data()
            i = self._slot_index(data)
            if path == '/api/create':
                ret = {'threadId': self.bridge.create(i)}
            elif path == '/api/send':
                if type(data.get('revision')) is not int:
                    raise ValueError('需要刷新页面以确认当前任务')
                ret = self.bridge.send_text(i, str(data.get('text') or ''), data['revision'])
            elif path == '/api/decide':
                self.bridge.decide(i, str(data.get('requestId') or ''), str(data.get('decision') or ''))
                ret = {'sent': True}
            else:
                return self._respond(404, {'error': '不支持的操作'})
            return self._respond(200, {'ok': True, 'result': ret})
        except (ValueError, TimeoutError, RuntimeError) as exc:
            return self._respond(400, {'error': str(exc)[:1000]})
        except (BrokenPipeError, OSError) as exc:
            return self._respond(503, {'error': str(exc)[:300]})

    def log_message(self, format, *args):
        # Don't log access tokens or full URLs.
        if '/api/' in self.path and self.command == 'GET':
            return
        print('%s - %s' % (self.address_string(), self.command))


def tailscale_ipv4():
    exe = shutil.which('tailscale') or str(Path(os.environ.get('ProgramFiles', '')) / 'Tailscale' / 'tailscale.exe')
    try:
        result = subprocess.run([exe, 'status', '--json'], capture_output=True, timeout=8, check=True)
        status = json.loads(result.stdout)
        if status.get('BackendState') == 'Running' and status.get('Self', {}).get('Online'):
            for value in status.get('TailscaleIPs') or []:
                if ipaddress.ip_address(value) in ipaddress.ip_network('198.51.100.20/10'):
                    return value
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    raise ValueError('无法确认 Tailscale 已上线，请检查本机 Tailscale 登录与连接状态')


def open_chrome(url):
    paths = [Path(os.environ.get(root, '')) / 'Google/Chrome/Application/chrome.exe'
             for root in ('ProgramFiles', 'ProgramFiles(x86)', 'LOCALAPPDATA')]
    chrome = shutil.which('chrome') or next((str(path) for path in paths if path.is_file()), None)
    if not chrome:
        raise OSError('未找到本机 Chrome')
    subprocess.Popen([chrome, url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def controls(local_base, pairing, phone_link):
    import tkinter as tk
    from tkinter import messagebox
    root = tk.Tk()
    root.title('小茶灵远程六灯')
    def open_local():
        try:
            open_chrome(local_base + '#pair=' + pairing.issue())
        except OSError:
            messagebox.showerror('浏览器', '未能打开 Chrome，请检查安装')
    def copy_phone():
        root.clipboard_clear()
        root.clipboard_append(phone_link)
        note.set('手机入口已复制。请仅传到自己的手机。')
    note = tk.StringVar(value='请在网页里输入任务。关闭此窗口将停止六灯。')
    tk.Label(root, textvariable=note, padx=20, pady=12).pack()
    tk.Button(root, text='用 Chrome 打开六灯', command=open_local).pack(fill='x', padx=20, pady=6)
    if phone_link:
        tk.Button(root, text='复制手机专用入口', command=copy_phone).pack(fill='x', padx=20, pady=6)
    root.after(300, open_local)
    root.mainloop()


def main():
    parser = argparse.ArgumentParser(description='小茶灵六灯 V0.1')
    parser.add_argument('--host', default='127.0.0.1', help='默认仅本机；手机访问请指定这台电脑的 Tailscale IPv4')
    parser.add_argument('--port', type=int, default=8877)
    parser.add_argument('--tailscale', action='store_true', help='在同一实例上启用手机入口')
    args = parser.parse_args()
    hosts = ['127.0.0.1']
    if args.tailscale or args.host != hosts[0]:
        try:
            private_ip = tailscale_ipv4()
        except ValueError as exc:
            parser.exit(1, str(exc) + '\n')
        if args.host not in ('127.0.0.1', private_ip):
            parser.error('仅支持回环地址与已核实的本机 Tailscale 地址')
        hosts.append(private_ip)
    token = secrets.token_urlsafe(32)
    DashboardHandler.bridge = Bridge()
    DashboardHandler.token = token
    DashboardHandler.pairing = LocalPairing()
    with ExitStack() as cleanup:
        try:
            servers = [cleanup.enter_context(SixLightsServer((host, args.port), DashboardHandler)) for host in hosts]
        except OSError as exc:
            parser.exit(1, f'无法监听 {args.port}（{exc.errno}）。若原六灯已运行，请使用原窗口。\n')
        cleanup.callback(DashboardHandler.bridge.close)
        for server in servers:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            cleanup.callback(server.shutdown)
        print(f'小茶灵远程六灯 · http://127.0.0.1:{args.port}/ · 请在 Chrome 页面输入任务')
        threading.Thread(target=DashboardHandler.bridge.start, daemon=True).start()
        local_base = f'http://127.0.0.1:{args.port}/'
        phone_link = f'http://{hosts[1]}:{args.port}/#token={token}' if len(hosts) == 2 else None
        controls(local_base, DashboardHandler.pairing, phone_link)

if __name__ == '__main__':
    main()
