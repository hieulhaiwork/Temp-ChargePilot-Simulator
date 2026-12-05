"""Trusted browser-loopback context; never infer trust from forwarding headers."""

from urllib.parse import urlsplit

from starlette.requests import HTTPConnection

from src.config import DEMO_LOOPBACK_HOSTS, get_settings, local_demo_personas_enabled


def local_operator_available() -> bool:
    settings = get_settings()
    return settings.local_operator_bootstrap and local_demo_personas_enabled(settings)


def trusted_local_operator(connection: HTTPConnection) -> bool:
    return local_operator_available() and trusted_direct_local_browser(connection)


def trusted_direct_local_browser(connection: HTTPConnection) -> bool:
    if (
        connection.client is None
        or connection.client.host not in DEMO_LOOPBACK_HOSTS
        or connection.url.hostname not in DEMO_LOOPBACK_HOSTS
        or any(h.startswith("x-forwarded-") or h in {"forwarded", "via", "x-real-ip"} for h in connection.headers)
    ):
        return False
    origin = connection.headers.get("origin")
    if not origin or origin not in {item.strip() for item in get_settings().cors_origins.split(",")}:
        return False
    try:
        parsed = urlsplit(origin)
        return parsed.scheme in {"http", "https"} and parsed.hostname in DEMO_LOOPBACK_HOSTS
    except ValueError:
        return False
