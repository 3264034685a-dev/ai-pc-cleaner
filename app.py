"""
AI 电脑管家 (AI PC Cleaner) — 本地桌面服务与窗口启动入口
"""

import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import List

import ai_helper
import scanner

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UI_FILE = os.path.join(BASE_DIR, "ui", "index.html")
ROOTS_FILE = os.path.join(BASE_DIR, "scan_roots.json")


def get_saved_project_roots() -> List[str]:
    """读取用户配置的 D 盘扫描目录（本机用户数据，不写死在源码里）。"""
    try:
        with open(ROOTS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        roots = data.get("roots", [])
        return [
            r for r in roots
            if isinstance(r, str) and os.path.isdir(r) and not scanner._is_protected_drive_path(r)
        ]
    except (OSError, ValueError):
        return []


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def open_app_window(url: str) -> None:
    """优先使用 Edge / Chrome 的独立应用窗口模式打开，体验接近原生桌面软件。"""
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    ]
    for browser in candidates:
        if os.path.exists(browser):
            try:
                subprocess.Popen([browser, f"--app={url}", "--window-size=1160,780"])
                return
            except OSError:
                pass
    webbrowser.open(url)


class CleanerHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass  # 保持控制台安静

    def _send_json(self, data: dict, status: int = 200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length) if length > 0 else b"{}"
        return json.loads(raw.decode("utf-8", errors="replace"))

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path in ("/", "/index.html"):
            with open(UI_FILE, "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        if parsed.path == "/api/status":
            self._send_json({
                "is_admin": scanner.is_admin(),
                "drives": scanner.get_drives_info(),
                "dproject_roots": get_saved_project_roots(),
            })
            return

        if parsed.path == "/api/scan":
            qs = urllib.parse.parse_qs(parsed.query)
            days = int(qs.get("days", ["30"])[0])
            days = max(1, min(365, days))
            if "project_roots" in qs:
                raw = qs["project_roots"][0] or ""
                roots = [
                    p.strip() for p in raw.replace("|", "\n").splitlines() if p.strip()
                ]
                roots = [p for p in roots if os.path.isdir(p) and not scanner._is_protected_drive_path(p)]
            else:
                roots = get_saved_project_roots()
            result = {
                "is_admin": scanner.is_admin(),
                "drives": scanner.get_drives_info(),
                "safe": scanner.scan_safe_caches(),
                "aged": scanner.scan_aged_ai_data(older_than_days=days),
                "dproject": scanner.scan_drive_projects(older_than_days=days, roots=roots),
                "dproject_truncated": scanner.LAST_SCAN_TRUNCATED,
                "dproject_roots": roots,
                "stale": scanner.scan_stale_items(older_than_days=days, min_mb=5),
                "installers": scanner.scan_installers(min_mb=20),
                "apps": scanner.scan_installed_apps(limit=30),
                "days": days,
            }
            result["sanitized_report"] = ai_helper.build_sanitized_report(result)
            self._send_json(result)
            return

        self.send_error(404)

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)

        if parsed.path == "/api/clean":
            body = self._read_json()
            items = body.get("items", [])
            use_recycle = bool(body.get("use_recycle_bin", True))
            res = scanner.clean_items(items, use_recycle_bin=use_recycle)
            self._send_json(res)
            return

        if parsed.path == "/api/uninstall":
            body = self._read_json()
            cmd = body.get("uninstall_cmd", "")
            self._send_json(scanner.launch_uninstaller(cmd))
            return

        if parsed.path == "/api/ai_analyze":
            body = self._read_json()
            res = ai_helper.ask_ai_advisor(
                report_text=body.get("report", ""),
                api_base=body.get("api_base", ""),
                api_key=body.get("api_key", ""),
                model=body.get("model", ""),
            )
            self._send_json(res)
            return

        if parsed.path == "/api/relaunch_admin":
            ok = scanner.relaunch_as_admin()
            self._send_json({"ok": ok})
            if ok:
                threading.Timer(0.6, lambda: os._exit(0)).start()
            return

        self.send_error(404)


def main():
    port = find_free_port()
    url = f"http://127.0.0.1:{port}"
    server = ThreadingHTTPServer(("127.0.0.1", port), CleanerHandler)
    print(f"AI 电脑管家已启动: {url}", flush=True)
    if "--no-browser" not in sys.argv:
        threading.Timer(0.4, lambda: open_app_window(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
