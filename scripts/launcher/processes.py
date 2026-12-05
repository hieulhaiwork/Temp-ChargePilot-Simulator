"""Own only spawned Linux process groups, and retain a bounded redacted log."""

import json
import os
import re
import shutil
import signal
import socket
import subprocess
import threading
import time
from collections import deque
from urllib.error import URLError
from urllib.parse import quote, quote_plus, unquote, unquote_plus
from urllib.request import ProxyHandler, Request, build_opener

from scripts.launcher.config import LauncherError, host_env

OPENER = build_opener(ProxyHandler({}))
URL = re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s'\"<>]+", re.IGNORECASE)
SENSITIVE_LINE = re.compile(
    r"password|authorization|api[-_ ]?key|jwt|bearer|secret|traceback|postgresql", re.IGNORECASE
)


class CancelledError(LauncherError):
    pass


class Redactor:
    def __init__(self):
        self._pattern = None
        self._lock = threading.Lock()

    def protect(self, values):
        variants = set()
        for value in filter(None, values):
            decoded = {value, unquote(value), unquote_plus(value)}
            for variant in decoded:
                if not variant:
                    continue
                variants.update({variant, json.dumps(variant, ensure_ascii=False)[1:-1], repr(variant)[1:-1]})
                for encoded in (quote(variant, safe=""), quote_plus(variant)):
                    variants.add(encoded)
                    variants.add(re.sub(r"%[0-9A-F]{2}", lambda m: m.group().lower(), encoded))
        if not variants:
            return
        pattern = "|".join(map(re.escape, sorted(variants, key=len, reverse=True)))
        with self._lock:
            if self._pattern is not None:
                pattern = self._pattern.pattern + "|" + pattern
            self._pattern = re.compile(pattern)

    def __call__(self, line):
        if SENSITIVE_LINE.search(line):
            return "[Đã ẩn dòng có thể chứa thông tin nhạy cảm]"
        with self._lock:
            if self._pattern is not None:
                line = self._pattern.sub("[ẩn]", line)
        return URL.sub("[URL đã ẩn]", line)


class Processes:
    def __init__(self):
        self.cancel = threading.Event()
        self.redact = Redactor()
        self.logs = deque(maxlen=220)
        self.log_lock = threading.Lock()
        self.children = {}

    def note(self, label, line):
        safe = f"[{label}] {self.redact(line)[:500]}"
        with self.log_lock:
            self.logs.append(safe)

    def recent_logs(self):
        with self.log_lock:
            return tuple(self.logs)

    def checkpoint(self):
        if self.cancel.is_set():
            raise CancelledError("Đã yêu cầu dừng.")

    def spawn(self, label, args, *, cwd, env, quiet=False):
        self.checkpoint()
        try:
            child = subprocess.Popen(
                args,
                cwd=cwd,
                env=env,
                start_new_session=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL if quiet else subprocess.PIPE,
                stderr=subprocess.STDOUT,
            )
        except OSError:
            raise LauncherError(f"Không mở được {label}. Kiểm tra executable và quyền chạy.") from None
        self.children[child] = label
        if child.stdout is not None:
            threading.Thread(target=self._read, args=(child, label), daemon=True).start()
        return child

    def _read(self, child, label):
        with child.stdout as stream:
            while data := stream.readline(8193):
                if len(data) > 8192:
                    while not data.endswith(b"\n") and (data := stream.readline(8193)):
                        pass
                    continue
                line = data.decode("utf-8", errors="replace").strip()
                if line:
                    self.note(label, line)

    def run(self, label, args, *, cwd, env, timeout, quiet=False):
        child = self.spawn(label, args, cwd=cwd, env=env, quiet=quiet)
        deadline = time.monotonic() + timeout
        try:
            while child.poll() is None:
                self.checkpoint()
                if time.monotonic() >= deadline:
                    raise LauncherError(f"{label} quá thời gian chờ ({timeout} giây).")
                self.cancel.wait(0.12)
            if child.returncode:
                raise LauncherError(f"{label} thất bại (mã thoát {child.returncode}). Xem nhật ký bước này.")
        finally:
            self.stop_child(child)

    def capture(self, label, args, *, cwd, env, timeout=10):
        """Read bounded, local command metadata without recording it as a child log."""
        self.checkpoint()
        try:
            with subprocess.Popen(
                args,
                cwd=cwd,
                env=env,
                start_new_session=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
            ) as child:
                deadline = time.monotonic() + timeout
                try:
                    while True:
                        self.checkpoint()
                        try:
                            output, _ = child.communicate(timeout=min(0.2, max(0.01, deadline - time.monotonic())))
                            break
                        except subprocess.TimeoutExpired:
                            if time.monotonic() >= deadline:
                                raise LauncherError(f"{label} quá thời gian kiểm tra.") from None
                    if child.returncode or len(output) > 65536:
                        raise LauncherError(f"{label} thất bại (mã thoát {child.returncode}).")
                    return output.strip()
                finally:
                    self.stop_child(child)
        except OSError:
            raise LauncherError(f"Không mở được {label}. Kiểm tra executable và quyền chạy.") from None

    def stop_child(self, child):
        # A child may fork (npm and Next). Its process group survives the leader's exit.
        label = self.children.pop(child, None)
        for sig, wait in ((signal.SIGINT, 4), (signal.SIGTERM, 2), (signal.SIGKILL, 1)):
            try:
                os.killpg(child.pid, sig)
            except ProcessLookupError:
                break
            deadline = time.monotonic() + wait
            while time.monotonic() < deadline:
                child.poll()
                try:
                    os.killpg(child.pid, 0)
                except ProcessLookupError:
                    break
                time.sleep(0.08)
            else:
                continue
            break
        child.wait(timeout=2)
        if label:
            self.note(label, f"Tiến trình đã thoát ({child.returncode}).")

    def stop_all(self):
        for child in reversed(tuple(self.children)):
            self.stop_child(child)

    def wait_http(self, child, url, timeout, *, json_response=False, predicate=None, headers=None):
        deadline = time.monotonic() + timeout
        request = Request(url, headers=headers or {})
        while time.monotonic() < deadline:
            self.checkpoint()
            if child.poll() is not None:
                raise LauncherError(f"{self.children[child]} đã thoát (mã {child.returncode}). Xem nhật ký.")
            try:
                with OPENER.open(request, timeout=2) as response:
                    if response.status == 200:
                        data = json.load(response) if json_response else None
                        if predicate is None or predicate(data):
                            return data
            except (OSError, URLError, ValueError):
                pass
            self.cancel.wait(0.3)
        raise LauncherError(f"{self.children[child]} chưa sẵn sàng sau {timeout} giây. Xem nhật ký.")


def free_port(host, port):
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    with socket.socket(family, socket.SOCK_STREAM) as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if family == socket.AF_INET6:
            probe.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        try:
            probe.bind((host, port))
        except OSError as exc:
            if family == socket.AF_INET6 and exc.errno in {97, 99}:
                return
            raise LauncherError(f"Cổng {port} ({host}) đang bận. Dừng tiến trình sở hữu cổng rồi thử lại.") from None


def open_browser(url):
    for name, args in (("wslview", [url]), ("explorer.exe", [url]), ("xdg-open", [url])):
        executable = shutil.which(name)
        if executable:
            try:
                result = subprocess.run(
                    [executable, *args],
                    env=host_env(),
                    timeout=5,
                    check=False,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                if result.returncode == 0 or (name == "explorer.exe" and result.returncode == 1):
                    return True
            except (OSError, subprocess.TimeoutExpired):
                pass
    return False
