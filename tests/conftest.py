"""Shared by every test."""

import pytest


@pytest.fixture(autouse=True)
def private_data_home(tmp_path_factory, monkeypatch):
    """No test may touch the real folder that KnowQuarry gives `agy` as its home."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path_factory.mktemp("data-home")))
