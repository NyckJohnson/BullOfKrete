"""Tests for the counter's routes, through FastAPI's TestClient with a mock counter."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fixture_service.Modules.counter.mocks import MockCounterStore
from fixture_service.Modules.counter.routes import get_counter, router


def _client(mock: MockCounterStore) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_counter] = lambda: mock
    return TestClient(app)


def test_get_count_returns_the_current_count() -> None:
    mock = MockCounterStore(7)
    response = _client(mock).get("/count")
    assert response.status_code == 200
    assert response.json() == {"value": 7}
    assert mock.calls == ["value"]


def test_post_increment_returns_the_new_count() -> None:
    mock = MockCounterStore(7)
    response = _client(mock).post("/count/increment")
    assert response.status_code == 200
    assert response.json() == {"value": 8}
    assert mock.calls == ["increment"]


def test_the_provider_must_be_wired_in_main() -> None:
    with pytest.raises(NotImplementedError):
        get_counter()
