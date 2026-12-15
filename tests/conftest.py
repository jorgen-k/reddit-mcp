"""Tests never touch the network: a real httpx request fails the test at once."""

from __future__ import annotations

import httpx
import pytest


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    async def refuse(self, request, *args, **kwargs):
        raise AssertionError(f"test tried to reach the network: {request.url}")

    monkeypatch.setattr(httpx.AsyncClient, "send", refuse)
