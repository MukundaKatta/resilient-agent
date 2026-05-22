"""Tests for the egress guard primitive."""

from __future__ import annotations

import pytest

from resilient_agent.guard import EgressDeniedError, EgressGuard


def test_exact_host_allowed():
    g = EgressGuard.from_iterable(["docs.research-corpus.dev"])
    g.check("https://docs.research-corpus.dev/path")


def test_wildcard_subdomain_matches():
    g = EgressGuard.from_iterable(["*.research-corpus.dev"])
    g.check("https://docs.research-corpus.dev/x")
    g.check("https://blog.research-corpus.dev/y")
    # Apex also matches by design.
    g.check("https://research-corpus.dev/")


def test_disallowed_host_raises():
    g = EgressGuard.from_iterable(["docs.research-corpus.dev"])
    with pytest.raises(EgressDeniedError) as excinfo:
        g.check("https://random-paste-bin.example.com/abc")
    assert excinfo.value.host == "random-paste-bin.example.com"


def test_empty_allowlist_denies_everything():
    g = EgressGuard()
    assert g.allows("https://example.com") is False


def test_missing_host_denied():
    g = EgressGuard.from_iterable(["example.com"])
    with pytest.raises(EgressDeniedError):
        g.check("not-a-url")
