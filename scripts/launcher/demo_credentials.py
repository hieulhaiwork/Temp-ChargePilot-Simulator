"""Local demo password storage (generated demo passwords and explicitly saved known passwords). Only saved/not-saved metadata goes to status; never the password or hash."""

import hashlib
import json
import os
import stat

from scripts.launcher.config import LauncherError, atomic_json, local_url
from scripts.launcher.database import verify_demo_password


class DemoCredentials:
    def __init__(self, directory):
        self.path = directory / "demo-credentials.json"

    @staticmethod
    def key(url, role, email):
        parsed = local_url(url)
        identity = [parsed.host, parsed.port or 5432, parsed.database, parsed.username, role, email.lower()]
        return hashlib.sha256(json.dumps(identity).encode()).hexdigest()

    def _load(self):
        try:
            fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            return {}
        except OSError:
            raise LauncherError("Không mở được kho credential demo cục bộ.") from None
        with os.fdopen(fd, "r") as stream:
            st = os.fstat(stream.fileno())
            if (
                not stat.S_ISREG(st.st_mode)
                or st.st_uid != os.getuid()
                or st.st_mode & 0o077
                or st.st_size > 1024 * 1024
            ):
                raise LauncherError("Kho credential demo phải là tệp riêng quyền 0600.")
            try:
                data = json.load(stream)
                if not isinstance(data, dict) or not all(isinstance(v, str) for v in data.values()):
                    raise ValueError
                return data
            except ValueError:
                raise LauncherError("Kho credential demo không hợp lệ.") from None

    def saved_accounts(self, url, accounts):
        """Report only local presence, never confirm current DB password until reveal."""
        data = self._load()
        return [
            {**account, "credential_saved": self.key(url, account["role"], account["email"]) in data}
            for account in accounts
        ]

    def store(self, url, role, email, password):
        verify_demo_password(url, role, email, password)
        data = self._load()
        data[self.key(url, role, email)] = password
        atomic_json(self.path, data)

    def reveal(self, url, role, email):
        password = self._load().get(self.key(url, role, email))
        if password is None:
            raise LauncherError(
                "Chưa lưu mật khẩu demo cho tài khoản này. Lưu mật khẩu đã biết hoặc dùng Reset Password."
            )
        verify_demo_password(url, role, email, password)
        return password

    def remove(self, url, role, email):
        data = self._load()
        data.pop(self.key(url, role, email), None)
        atomic_json(self.path, data)
