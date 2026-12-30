"""Shared by every test."""

import os

import pytest

# KnowQuarry reads this switch once, when it is loaded. No test may use the real `agy`.
os.environ.pop("KNOWQUARRY_ANTIGRAVITY_CLI", None)


@pytest.fixture(autouse=True)
def private_data_home(tmp_path_factory, monkeypatch):
    """No test may touch the real folder that KnowQuarry gives `agy` as its home."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path_factory.mktemp("data-home")))
