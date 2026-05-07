from __future__ import annotations

import pandas as pd
import pytest

from src.data.akshare_provider import AKShareETFProvider


def test_fetch_with_retry_returns_after_transient_failure(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    provider = AKShareETFProvider(cache_dir=tmp_path, max_retries=3, base_delay=0)
    monkeypatch.setattr("src.data.akshare_provider.time.sleep", lambda _seconds: None)
    calls = {"count": 0}
    expected = pd.DataFrame({"close": [1.0]})

    def fetch() -> pd.DataFrame:
        calls["count"] += 1
        if calls["count"] == 1:
            raise ConnectionError("temporary network issue")
        return expected

    result = provider._fetch_with_retry(fetch, symbol="510300")

    assert result is expected
    assert calls["count"] == 2


def test_fetch_with_retry_raises_after_max_retries(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    provider = AKShareETFProvider(cache_dir=tmp_path, max_retries=3, base_delay=0)
    monkeypatch.setattr("src.data.akshare_provider.time.sleep", lambda _seconds: None)
    calls = {"count": 0}

    def fetch() -> pd.DataFrame:
        calls["count"] += 1
        raise ConnectionError("still down")

    with pytest.raises(ConnectionError, match="still down"):
        provider._fetch_with_retry(fetch, symbol="510300")

    assert calls["count"] == 4


def test_fetch_with_retry_does_not_retry_value_error(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    provider = AKShareETFProvider(cache_dir=tmp_path, max_retries=3, base_delay=0)
    monkeypatch.setattr("src.data.akshare_provider.time.sleep", lambda _seconds: None)
    calls = {"count": 0}

    def fetch() -> pd.DataFrame:
        calls["count"] += 1
        raise ValueError("bad symbol")

    with pytest.raises(ValueError, match="bad symbol"):
        provider._fetch_with_retry(fetch, symbol="BAD")

    assert calls["count"] == 1
