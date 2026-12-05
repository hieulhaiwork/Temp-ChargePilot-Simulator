"""Open the local ChargePilot Demo Launcher from a Python 3.12 backend venv."""

import argparse
import fcntl
import json
import os
import secrets
import signal
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

ASSETS = ROOT / "scripts" / "launcher"
MAX_BODY = 16 * 1024


def serve(controller, port):
    from pydantic import Field, ValidationError

    from scripts.launcher.config import (
        ASRProbe,
        Choices,
        CreateOperator,
        DemoCredentialRequest,
        LauncherError,
        Start,
        StrictModel,
    )

    class NewCheckpoint(StrictModel):
        port: int = Field(ge=1024, le=65535)

    class Empty(StrictModel):
        pass

    host = f"127.0.0.1:{port}"
    origin = f"http://{host}"
    csrf = secrets.token_urlsafe(32)
    static = {
        "/": ("index.html", "text/html; charset=utf-8"),
        "/style.css": ("style.css", "text/css; charset=utf-8"),
        "/launcher.js": ("launcher.js", "text/javascript; charset=utf-8"),
    }
    models = {
        "start": Start,
        "stop": Empty,
        "restart": Start,
        "inspect": Choices,
        "create": NewCheckpoint,
        "initialize-demo": Choices,
        "refresh-accounts": Choices,
        "preset": Choices,
        "install": Empty,
        "check-dependencies": Empty,
        "discover-projects": Empty,
        "credential": DemoCredentialRequest,
        "create-operator": CreateOperator,
        "test-asr": ASRProbe,
        "test-ai": Choices,
    }

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(6)
            super().setup()

        def log_message(self, *_):
            pass

        def send_error(self, code, message=None, explain=None):
            self.reply(code, {"error": "Yêu cầu HTTP không hợp lệ."})

        def reply(self, code, value, mime="application/json; charset=utf-8"):
            body = json.dumps(value, ensure_ascii=False, allow_nan=False).encode() if isinstance(value, dict) else value
            self.send_response(code)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'",
            )
            self.end_headers()
            self.wfile.write(body)

        def allowed_host(self):
            return self.headers.get_all("Host") == [host]

        def do_GET(self):
            if not self.allowed_host() or self.headers.get_all("Origin") not in (None, [origin]):
                self.reply(403, {"error": "Chỉ chấp nhận truy cập Launcher trên loopback."})
                return
            if self.path in static:
                filename, mime = static[self.path]
                self.reply(200, (ASSETS / filename).read_bytes(), mime)
                return
            try:
                if self.path == "/api/bootstrap":
                    self.reply(200, controller.metadata() | {"csrf": csrf})
                elif self.path == "/api/status":
                    self.reply(200, controller.snapshot())
                else:
                    self.reply(404, {"error": "Đường dẫn không tồn tại."})
            except (LauncherError, OSError):
                self.reply(500, {"error": "Không đọc được cấu hình Launcher cục bộ."})

        def do_POST(self):
            token = self.headers.get_all("X-Launcher-CSRF")
            if not (
                self.allowed_host()
                and self.headers.get_all("Origin") == [origin]
                and token
                and len(token) == 1
                and token[0].isascii()
                and secrets.compare_digest(token[0], csrf)
            ):
                self.reply(403, {"error": "Phiên Launcher không hợp lệ. Tải lại trang từ URL loopback."})
                return
            if not self.path.startswith("/api/") or self.path[5:] not in models:
                self.reply(404, {"error": "Thao tác không tồn tại."})
                return
            action = self.path[5:]
            try:
                lengths = self.headers.get_all("Content-Length")
                if not lengths or len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdigit():
                    raise ValueError
                length = int(lengths[0])
                if (
                    not 0 < length <= (365000 if action == "test-asr" else MAX_BODY)
                    or self.headers.get_all("Content-Type") != ["application/json"]
                    or self.headers.get("Transfer-Encoding") is not None
                ):
                    raise ValueError
                body = models[action].model_validate_json(self.rfile.read(length))
                if action == "create" and body.port in {3000, 8000, port}:
                    raise ValueError
            except (ValidationError, ValueError, OSError):
                self.reply(
                    400,
                    {
                        "error": "Cấu hình không hợp lệ. Kiểm tra mode, cổng, tốc độ (0 < x ≤ 3600), email, xe và mật khẩu (6–256 ký tự, trùng xác nhận)."
                    },
                )
                return
            try:
                if action == "credential":
                    self.reply(200, controller.credential(body))
                    return
                if action == "create-operator":
                    self.reply(200, controller.create_operator(body))
                    return
                if action == "refresh-accounts":
                    self.reply(200, controller.refresh_accounts(body))
                    return
                controller.launch(action, body.port if action == "create" else body)
            except LauncherError as exc:
                self.reply(409, {"error": str(exc)})
            except OSError:
                self.reply(500, {"error": "Không lưu được cấu hình Launcher. Kiểm tra quyền .local/launcher."})
            else:
                self.reply(202, {"accepted": True})

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def bounded_port(value):
    port = int(value)
    if not 1024 <= port <= 65535 or port in {3000, 8000}:
        raise argparse.ArgumentTypeError("chọn cổng Launcher khác 3000 và 8000 trong khoảng 1024–65535")
    return port


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=bounded_port, default=8765)
    parser.add_argument("--no-browser", action="store_true", help="Hiện URL để mở trình duyệt thủ công")
    args = parser.parse_args()
    if sys.version_info[:2] != (3, 12) or sys.prefix == sys.base_prefix:
        print("Dùng backend venv Python 3.12. Chạy make demo-launcher tại repo root.", file=sys.stderr)
        return 1
    try:
        from scripts.launcher.config import Configuration, LauncherError, host_env
        from scripts.launcher.controller import Controller
        from scripts.launcher.processes import open_browser
    except ImportError:
        print(
            "Cài backend lần đầu bằng scripts/dependencies.py install backend trong backend venv, rồi mở Launcher.",
            file=sys.stderr,
        )
        return 1

    directory = ROOT / ".local" / "launcher"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Keep all Launcher instances for this local user off the same app ports.
    lock_path = f"/tmp/chargepilot-demo-launcher-{os.getuid()}.lock"
    with os.fdopen(os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600), "r+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("ChargePilot Launcher đã mở. Dùng cửa sổ đang chạy hoặc dừng Launcher cũ.", file=sys.stderr)
            return 1
        # No product dotenv discovery by tooling imports. Configuration loads the exact root file explicitly.
        environment = host_env()
        os.environ.clear()
        os.environ.update(environment)
        os.chdir(directory)
        try:
            config = Configuration()
            config.defaults()
        except (ValueError, OSError, LookupError, LauncherError):
            print(
                "Không đọc được cấu hình Launcher. Kiểm tra các giá trị trong .env và các profile đã có.",
                file=sys.stderr,
            )
            return 1
        controller = Controller(config, directory, auto_open=not args.no_browser)
        try:
            server = serve(controller, args.port)
        except OSError:
            controller.close()
            print(f"Cổng Launcher {args.port} đang bận. Dùng --port với cổng loopback khác.", file=sys.stderr)
            return 1
        url = f"http://127.0.0.1:{args.port}"
        print(
            f"ChargePilot Launcher · {url}\nNhấn Ctrl+C để đóng Launcher và dừng các tiến trình Showcase.", flush=True
        )

        def stop(*_):
            raise KeyboardInterrupt

        signal.signal(signal.SIGTERM, stop)
        with server:
            if not args.no_browser:
                threading.Thread(target=open_browser, args=(url,), daemon=True).start()
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                controller.close()
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
