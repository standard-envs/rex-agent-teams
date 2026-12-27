"""The real keys of a plain Docker lane, kept in a container beside it, as Docker's own proxy keeps a sandbox's.

mitmdump runs this in rex-keys-<lane>, which `./lane up` starts. The lane holds a made-up value for each key and sends
its HTTPS through here, where the real one takes its place on the way out, only at the addresses that key is for.
Anywhere else the made-up value goes on as it is and the site refuses it. Nothing is blocked, and TLS is opened only for
those sites (mitmdump's allow_hosts): the rest passes through as the lane encrypted it.

LANE_KEYS names a JSON file: [{"standin": ..., "real": ..., "at": ["host[:port][/path]", ...], "methods": [...]}].
The made-up key is in the Authorization header, or it is the first part of the path, as CLIs take an MCP server as an
address alone. A web page open in the lane's browser knows neither, so it gets no key.
"""

from __future__ import annotations

import base64
import binascii
import json
import os
import re
from pathlib import Path
from typing import Any

PLAIN_PATH = re.compile(r"/[A-Za-z0-9/_.~-]*")


def covers(place: str, site: str, path: str) -> bool:
    """Whether `path` on `site`, a host:port, is `place` or below it. Under a path, one that a server could read as another address
    (`..`, `//`, an escape) is not: a key for one page must not open the next."""
    where, slash, under = place.partition("/")
    if site != (where if ":" in where else f"{where}:443"):
        return False
    path = path.partition("?")[0]
    if not slash:
        return True
    if not PLAIN_PATH.fullmatch(path) or "//" in path or {".", ".."} & {*path.split("/")}:
        return False
    return path == f"/{under}" or path.startswith(f"/{under}/")


def swapped(header: str, standin: str, real: str) -> str | None:
    """`header` with the real key where the made-up one was, or None when it is not there. Git sends its password in
    base64, as `Basic <user:password>`."""
    scheme, _, value = header.partition(" ")
    if scheme.lower() != "basic":
        return header.replace(standin, real) if standin in header else None
    try:
        login = base64.b64decode(value, validate=True).decode()
    except (binascii.Error, UnicodeDecodeError):
        return None
    return f"{scheme} {base64.b64encode(login.replace(standin, real).encode()).decode()}" if standin in login else None


class LaneKeys:
    def __init__(self, keys: list[dict[str, Any]]) -> None:
        self.keys = keys

    def requestheaders(self, flow: Any) -> None:
        r = flow.request
        r.stream = True  # a push goes on as it comes, whatever its size
        # The site is the one connected to; for one that came to the MCP address, mitmproxy gives the server's own. A request whose Host header or TLS names another gets no key: behind a
        # shared front such as Cloudflare it could be answered by that other site.
        host, named = r.host.lower(), r.host_header or r.host
        if r.scheme != "https" or {(named.rpartition(":")[0] or named).lower(), (flow.client_conn.sni or host).lower()} != {host}:
            return
        for key in self.keys:
            lead = f"/{key['standin']}/"  # an address that starts with the made-up key: the MCP server's
            led = r.path.startswith(lead)
            path = r.path[len(lead) - 1 :] if led else r.path
            if r.method not in key.get("methods", [r.method]) or not any(covers(p, f"{host}:{r.port}", path) for p in key["at"]):
                continue
            new = f"Bearer {key['real']}" if led else swapped(r.headers.get("authorization", ""), key["standin"], key["real"])
            if new:
                r.path, r.headers["authorization"] = path, new
                return

    def responseheaders(self, flow: Any) -> None:
        flow.response.stream = True  # an answer that stays open, as an MCP server's, is passed on line by line


addons = [LaneKeys(json.loads(Path(os.environ["LANE_KEYS"]).read_text()))] if os.environ.get("LANE_KEYS") else []
