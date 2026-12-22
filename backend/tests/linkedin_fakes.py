"""Shared by the LinkedIn tests: a fake LinkedIn (answers by method and path, records every call), a token
introspection answer, and the fixture that fails a test which tries to reach the network."""
from __future__ import annotations

import socket
from datetime import datetime, timedelta, timezone

import pytest

TOKEN = "AQX-fake-member-token-0123456789-abcdefghij"
SECRET = "fake-client-secret"
CLIENT = "fakeclientid"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Any connection other than loopback (TestClient's own on Windows) fails the test."""
    real_connect = socket.socket.connect

    def guarded(self, address):
        host = address[0] if isinstance(address, tuple) else address
        if host not in ("127.0.0.1", "::1", "localhost"):
            raise AssertionError(f"test tried to reach the network: {address!r}")
        return real_connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", guarded)


class FakeResponse:
    def __init__(self, status: int, body=None, headers: dict | None = None, reason: str = ""):
        self.status_code = status
        self._body = body
        self.headers = headers or {}
        self.reason = reason

    def json(self):
        if self._body is None:
            raise ValueError("no JSON")
        return self._body


class FakeLinkedIn:
    """Answers by (method, path); every call is recorded (method, url, kwargs)."""

    def __init__(self):
        self.calls: list[tuple[str, str, dict]] = []
        self.routes: dict[tuple[str, str], object] = {}

    def on(self, method: str, path: str, answer):
        self.routes[(method, path)] = answer

    def request(self, method, url, timeout=None, **kwargs):
        self.calls.append((method, url, kwargs))
        path = url.split("linkedin.com", 1)[1].split("?")[0]
        answer = self.routes.get((method, path))
        if answer is None:
            raise AssertionError(f"unexpected LinkedIn call {method} {url}")
        if isinstance(answer, Exception):
            raise answer
        return answer(url, kwargs) if callable(answer) else answer

    def paths(self) -> list[str]:
        return [url.split("linkedin.com", 1)[1].split("?")[0] for _, url, _ in self.calls]


def introspection(days: float = 30, *, active=True, status="active",
                  scope="w_member_social,r_basicprofile") -> FakeResponse:
    expires = int((datetime.now(timezone.utc) + timedelta(days=days)).timestamp())
    return FakeResponse(200, {"active": active, "status": status, "scope": scope, "expires_at": expires,
                              "auth_type": "3L", "client_id": CLIENT})
