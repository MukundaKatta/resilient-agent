"""Egress allowlist guard for tool/fetch calls.

Mirrors agentguard / agentleash egress allowlist. Block by default; only
explicit hosts allowed. Supports wildcard subdomain entries like "*.docs.dev".
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable
from urllib.parse import urlparse


class EgressDeniedError(Exception):
    def __init__(self, url: str, host: str):
        super().__init__(f"Egress denied for host {host!r} (url={url!r})")
        self.url = url
        self.host = host


@dataclass
class EgressGuard:
    """Host allowlist with optional wildcard support.

    Allowlist entries are matched case-insensitively. A literal entry matches
    its exact host. An entry that starts with "*." matches any subdomain plus
    the bare suffix (e.g. "*.example.com" matches both "a.example.com" and
    "example.com" intentionally, to keep apex use simple).
    """

    allowed_hosts: tuple[str, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        normalized: list[str] = []
        for entry in self.allowed_hosts:
            if not entry:
                continue
            normalized.append(entry.lower())
        # frozen-ish: replace with normalized tuple.
        object.__setattr__(self, "allowed_hosts", tuple(normalized))

    @classmethod
    def from_iterable(cls, items: Iterable[str]) -> "EgressGuard":
        return cls(tuple(items))

    def check(self, url: str) -> None:
        """Raise EgressDeniedError if the URL host is not allowed."""
        host = (urlparse(url).hostname or "").lower()
        if not host:
            raise EgressDeniedError(url, "")
        for entry in self.allowed_hosts:
            if entry.startswith("*."):
                suffix = entry[2:]
                if host == suffix or host.endswith("." + suffix):
                    return
            elif host == entry:
                return
        raise EgressDeniedError(url, host)

    def allows(self, url: str) -> bool:
        try:
            self.check(url)
            return True
        except EgressDeniedError:
            return False
