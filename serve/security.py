"""The API key check and the exposure test for a server without an API key."""
from __future__ import annotations

import hmac
import ipaddress


LOOPBACK_NAMES = ("localhost", "127.0.0.1", "::1")


# proxies announce themselves with these; ordinary clients send none of them
FORWARDING_HEADERS = frozenset((
    "forwarded", "via", "x-real-ip", "x-client-ip", "client-ip", "true-client-ip", "x-cluster-client-ip",
    "cf-connecting-ip", "fastly-client-ip", "x-originating-ip", "x-remote-ip", "x-remote-addr", "x-host",
    "x-proxyuser-ip", "wl-proxy-client-ip", "proxy-connection"))
FORWARDING_PREFIXES = ("x-forwarded-", "x-original-", "x-envoy-", "x-amzn-", "x-azure-", "x-appengine-", "cf-",
                       "tailscale-")


def is_ip(name: str) -> bool:
    """Whether `name` is an IP address (no brackets)."""
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        return False


def exposed_without_key(host: str, api_key: str) -> bool:
    """True when the server listens beyond this PC without an API key."""
    return host not in LOOPBACK_NAMES and not api_key


def api_key_of(value) -> str:
    """The key as a client can send it. An HTTP header loses the spaces and line ends around its value, so a key kept
    with them would match no request. A value that is only such characters raises ValueError: it never means "no key"."""
    key = "" if value is None else str(value)
    if key and not key.strip():
        raise ValueError("an API key was given but it is empty")
    return key.strip()


def api_key_from_file(path: str) -> str:
    """The key in the first line of `path`. A file that cannot be read, or whose first line holds no key, raises
    ValueError: it never means "no key"."""
    try:
        with open(path, encoding="utf-8-sig") as f:
            line = f.readline()
    except (OSError, UnicodeDecodeError) as e:
        raise ValueError(f"--api-key-file {path}: {e}") from None
    if not line.strip():
        raise ValueError(f"--api-key-file {path}: no key in its first line")
    return line


def key_matches(given: str, key: str) -> bool:
    """`given` is a header's value as http.server read it, each byte one character. A key with characters outside
    ASCII arrives as UTF-8 from most clients and as Latin-1 from some; the right key passes in both forms.
    Constant-time."""
    raw = given.encode("latin-1", "replace")
    ok = hmac.compare_digest(raw, key.encode())
    try:
        ok |= hmac.compare_digest(raw, key.encode("latin-1"))
    except UnicodeEncodeError:
        pass
    return ok


def lan_addresses() -> list[str]:
    """This PC's non-loopback, non-link-local IPv4 addresses."""
    import socket
    first, ips = None, set()
    try:                                                # default-route address; UDP connect sends nothing
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            first = s.getsockname()[0]
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    ok = lambda ip: ip and not ip.startswith(("127.", "169.254.", "0."))
    return ([first] if ok(first) else []) + sorted(ip for ip in ips if ok(ip) and ip != first)


def origins_of(value, key: str, wildcard: bool) -> list[str]:
    """An origin or list of origins (scheme://host[:port], no path); "*" only when `wildcard`; a bad entry raises."""
    if value is None or value == "" or value == []:
        return []
    items = [value] if isinstance(value, str) else value
    if not isinstance(items, list) or not all(isinstance(x, str) for x in items):
        raise SystemExit(f"[server] error: {key}: expected an origin or a list of origins")
    out = []
    for x in items:
        x = x.strip().rstrip("/")
        if x == "*" and wildcard:
            out.append(x)
            continue
        scheme, sep, rest = x.partition("://")
        if scheme.lower() not in ("http", "https") or not sep or not rest or "/" in rest or "*" in rest \
                or any(ord(c) < 0x20 or ord(c) == 0x7f for c in x):
            raise SystemExit(f"[server] error: {key}: {x!r} is not an origin like https://chat.example.com"
                             + ("" if wildcard else " (no wildcards)"))
        out.append(x)
    return out


def frame_ancestors(trusted_origins=()) -> str:
    """The CSP that lets only this server's own origin, pages on this PC and the trusted origins frame a page of it;
    any other site's page is refused, so its visitor cannot be made to click the page's controls (clickjacking)."""
    local = [f"{scheme}://{name}:*" for scheme in ("http", "https") for name in ("localhost", "127.0.0.1")]
    return "frame-ancestors " + " ".join(["'self'", *local, *(o.strip().rstrip("/") for o in trusted_origins)])
