from __future__ import annotations

import pytest
import requests

from scrape import http_client
from scrape.http_client import HttpClient


class FakeResponse:
    def __init__(self, status_code: int, text: str = "", headers: dict | None = None) -> None:
        self.status_code = status_code
        self.text = text
        self.headers = headers or {}

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}", response=self)


def _client(responses: list[FakeResponse], monkeypatch) -> tuple[HttpClient, list[float]]:
    sleeps: list[float] = []
    monkeypatch.setattr(http_client.time, "sleep", sleeps.append)
    client = HttpClient()
    it = iter(responses)
    monkeypatch.setattr(client.session, "get", lambda *a, **k: next(it))
    return client, sleeps


def _long_sleeps(sleeps: list[float]) -> list[float]:
    # Ignore the short polite per-request delays (0.6-1.6s).
    return [s for s in sleeps if s >= 5]


def test_429_honors_retry_after_header(monkeypatch):
    client, sleeps = _client(
        [FakeResponse(429, headers={"Retry-After": "7"}), FakeResponse(200, "ok")], monkeypatch
    )
    assert client.get_text("https://example.test/") == "ok"
    assert _long_sleeps(sleeps) == [7.0]


def test_429_without_retry_after_backs_off_for_a_long_time(monkeypatch):
    client, sleeps = _client(
        [FakeResponse(429), FakeResponse(429), FakeResponse(200, "ok")], monkeypatch
    )
    assert client.get_text("https://example.test/") == "ok"
    assert _long_sleeps(sleeps) == [30.0, 60.0]


def test_429_retry_after_is_capped(monkeypatch):
    client, sleeps = _client(
        [FakeResponse(429, headers={"Retry-After": "9999"}), FakeResponse(200, "ok")], monkeypatch
    )
    client.get_text("https://example.test/")
    assert _long_sleeps(sleeps) == [300.0]


def test_gives_up_after_max_retries_without_a_trailing_sleep(monkeypatch):
    client, sleeps = _client([FakeResponse(429) for _ in range(5)], monkeypatch)
    with pytest.raises(requests.HTTPError):
        client.get_text("https://example.test/")
    # 4 waits between 5 attempts; no wait after the final failed attempt.
    assert _long_sleeps(sleeps) == [30.0, 60.0, 120.0, 240.0]
    assert sleeps[-1] < 5
