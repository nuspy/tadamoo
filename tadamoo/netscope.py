"""Whether an address is inside the person's own network: this PC, the home or office network, a Tailscale-style private overlay.

Agents that give TaDaMoo work or answers are accepted only from there. A name is looked up and every address it has must be private."""
from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlsplit

_SHARED = ipaddress.ip_network("100.64.0.0/10")          # carrier-grade NAT space, used by private overlays such as Tailscale


class OutsideNetwork(ValueError):
    pass


def is_private_ip(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address.split("%")[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return bool(ip.is_loopback or ip.is_private or ip.is_link_local or ip in _SHARED)


def is_private_host(host: str) -> bool:
    """True when the host is an address of the private network, or a name whose every address is."""
    host = (host or "").strip("[]")
    if not host:
        return False
    if is_private_ip(host):
        return True
    try:
        found = {info[4][0] for info in socket.getaddrinfo(host, None)}
    except OSError:
        return False
    return bool(found) and all(is_private_ip(a) for a in found)


def require_private(url: str, what: str = "this agent") -> None:
    """Raises `OutsideNetwork` when the address of `url` is not in the person's own network."""
    host = urlsplit(url).hostname or ""
    if not is_private_host(host):
        raise OutsideNetwork(f"{what} is at {host or 'no address'}, outside the private network: instructions from agents are accepted only from inside it.")


# ---------------------------------------------------------------------------------------- which networks may talk to which side
# For the agents that call TaDaMoo (the server side of A2A) and the agents TaDaMoo calls (the client side): four things are allowed or not, each by itself.
# This machine; the home or office network; the Tailscale network; and a list of addresses or ranges the person names. `a2a.json` keeps them for each side.
import json
import threading
import time
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Set, Tuple

SCOPES = ("same_machine", "internal", "tailscale")
SIDES = ("server", "client")
SETTINGS_FILE = "a2a.json"
_TAILSCALE = (ipaddress.ip_network("100.64.0.0/10"), ipaddress.ip_network("fd7a:115c:a1e0::/48"))
_INTERNAL = tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "fc00::/7", "fe80::/10"))     # home and office
LIST_MAX = 64
_local: Tuple[float, Set[str]] = (0.0, set())
_lock = threading.Lock()


def _ip(address: str):
    try:
        ip = ipaddress.ip_address((address or "").strip().split("%")[0])
    except ValueError:
        return None
    return ip.ipv4_mapped if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped else ip


def local_addresses() -> Set[str]:
    """The addresses of this machine's own interfaces (looked up once a minute): a request from one of them comes from this machine."""
    global _local
    with _lock:
        if time.monotonic() - _local[0] < 60 and _local[1]:
            return _local[1]
        found = {"127.0.0.1", "::1"}
        try:
            found |= {str(_ip(i[4][0])) for i in socket.getaddrinfo(socket.gethostname(), None) if _ip(i[4][0]) is not None}
        except OSError:
            pass
        _local = (time.monotonic(), found)
        return found


def scopes_of(address: str) -> Set[str]:
    """Which of SCOPES an address belongs to: the machine itself, the Tailscale range, or a private range (home, office)."""
    ip = _ip(address)
    if ip is None:
        return set()
    if ip.is_loopback or str(ip) in local_addresses():
        return {"same_machine"}
    if any(ip in net for net in _TAILSCALE if net.version == ip.version):
        return {"tailscale"}
    if any(ip in net for net in _INTERNAL if net.version == ip.version):
        return {"internal"}
    return set()


def parse_networks(items: Iterable) -> List[str]:
    """The addresses and ranges the person named, each as the text of an address or a network (`192.168.1.20`, `10.0.0.0/24`, `fd00::/8`). ValueError names the bad one."""
    out: List[str] = []
    for item in items if isinstance(items, (list, tuple)) else []:
        text = str(item).strip()
        if not text:
            continue
        try:
            net = ipaddress.ip_network(text, strict=False)
        except ValueError:
            raise ValueError(f"'{text[:60]}' is not an address or a range like 192.168.1.20 or 10.0.0.0/24") from None
        out.append(str(net.network_address) if net.num_addresses == 1 else str(net))
    if len(out) > LIST_MAX:
        raise ValueError(f"at most {LIST_MAX} addresses or ranges")
    return list(dict.fromkeys(out))


@dataclass(frozen=True)
class Policy:
    enabled: bool = True
    same_machine: bool = True
    internal: bool = False
    tailscale: bool = False
    everyone: bool = False                      # any address at all: what a caller may do is then decided by its key's set, not by where it comes from
    allowed: Tuple[str, ...] = field(default_factory=tuple)

    def allows(self, address: str) -> bool:
        ip = _ip(address)
        if ip is None:
            return False
        if self.everyone or any(getattr(self, s) for s in scopes_of(address)):
            return True
        return any(ip in ipaddress.ip_network(n, strict=False) for n in self.allowed if ipaddress.ip_network(n, strict=False).version == ip.version)

    def as_dict(self) -> Dict[str, object]:
        return {"enabled": self.enabled, "same_machine": self.same_machine, "internal": self.internal, "tailscale": self.tailscale, "everyone": self.everyone,
                "allowed": list(self.allowed)}


# what each side starts with: a server answers this machine only; a client keeps what it always did, every private network (this machine, home, Tailscale)
DEFAULTS = {"server": Policy(True, True, False, False, False, ()), "client": Policy(True, True, True, True, False, ())}


def policy_from(raw: object, side: str) -> Policy:
    """The policy of a side from what `a2a.json` holds; a missing or damaged part gives the defaults."""
    base = DEFAULTS[side]
    row = raw.get(side) if isinstance(raw, dict) and isinstance(raw.get(side), dict) else {}
    flags = {k: row[k] if isinstance(row.get(k), bool) else getattr(base, k) for k in ("enabled", "same_machine", "internal", "tailscale", "everyone")}
    try:
        allowed = tuple(parse_networks(row.get("allowed", [])))
    except ValueError:
        allowed = base.allowed
    return Policy(allowed=allowed, **flags)


def read_settings() -> dict:
    from serve import userdata
    try:
        data = json.loads(userdata.path(SETTINGS_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def policy(side: str) -> Policy:
    return policy_from(read_settings(), side)


def require_allowed(url: str, what: str = "this agent") -> None:
    """The client side: raises `OutsideNetwork` unless every address of the host of `url` is allowed by the client policy."""
    pol = policy("client")
    host = (urlsplit(url).hostname or "").strip("[]")
    if not pol.enabled:
        raise OutsideNetwork("calling other agents is turned off in Settings > Network.")
    try:
        addresses = [host] if _ip(host) is not None else sorted({info[4][0] for info in socket.getaddrinfo(host, None)})
    except OSError:
        addresses = []
    if not addresses or not all(pol.allows(a) for a in addresses):
        raise OutsideNetwork(f"{what} is at {host or 'no address'}, which Settings > Network does not allow TaDaMoo to call: allow this machine, the home network, "
                             "Tailscale, any address, or add the address to the list.")
