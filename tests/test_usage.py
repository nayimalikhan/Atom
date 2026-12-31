"""The usage figures: small, cheap to take, and true."""

import pytest

from atom.spending import Spending
from atom.usage import processes, sort_out

LISTING = """
  100     1  120000   1.0 /Users/x/Applications/Atom.app/Contents/MacOS/Atom
  101   100  180000   3.0 /Users/x/.local/share/uv/tools/atom/bin/python
  102   101    1000   0.0 ps
  103   101   50000   4.0 /usr/bin/afplay
  200     1  300000   2.0 /Applications/LM Studio.app/Contents/MacOS/LM Studio
  201   200 5600000  90.0 /Users/x/.lmstudio/bin/node
  300     1  900000  50.0 /Applications/Safari.app/Contents/MacOS/Safari
"""


def test_atom_and_the_ai_on_this_mac_are_counted_apart_and_nothing_else_is(monkeypatch):
    monkeypatch.setattr("atom.usage.os.cpu_count", lambda: 10)
    assert sort_out(processes(LISTING), 101) == {"atom_gb": 0.33, "local_gb": 5.63, "atom_cpu": 0.8, "local_cpu": 9.2}


def test_the_mac_app_s_own_memory_figure_is_used(monkeypatch):
    """A model on the graphics chip is missing from the plain figure."""
    monkeypatch.setattr("atom.usage.sys.platform", "darwin")
    monkeypatch.setattr("atom.usage.footprint", lambda pid: 8 * 1024**3 if pid == 201 else None)
    seen = sort_out(processes(LISTING), 101)
    assert seen["local_gb"] == 8.29 and seen["atom_gb"] == 0.33  # where the Mac won't say, the plain figure stays


def test_tokens_and_dollars_are_added_up(settings, store):
    settings.update({"monthly_usd": {"warn": 1, "stop": 10}})
    spending = Spending(settings, store)
    one = spending.reserve("claude-sonnet-5-6", 1000, 1000)
    spending.settle(one, [("claude-sonnet-5-6", {"input": 1000, "cache_read": 500, "output": 200})])
    refused = spending.reserve("claude-sonnet-5-6", 1000, 1000)
    spending.settle(refused, [])
    used = spending.used()
    assert (used["read"], used["written"], used["requests"], used["uncounted"]) == (1500, 200, 1, 0)
    assert used["month"] == used["today"] == pytest.approx(0.0041)


def test_an_older_store_gains_the_token_columns(settings, tmp_path):
    from atom.store import Store

    old = Store(tmp_path / "old.db")
    old.db.execute("ALTER TABLE spending DROP COLUMN tokens_in")
    old.db.execute("ALTER TABLE spending DROP COLUMN tokens_out")
    old.db.execute("INSERT INTO spending (at, month, model, usd) VALUES (?, strftime('%Y-%m','now','localtime'), 'x', 1)", (0,))
    used = Spending(settings, Store(tmp_path / "old.db")).used()
    assert used["uncounted"] == 1 and used["month"] == 1


def test_the_page_can_ask_but_nobody_else(atom):
    from starlette.testclient import TestClient

    from atom.app import build_app

    with TestClient(build_app(atom, "t0ken"), base_url="http://127.0.0.1:8765") as client:
        assert client.get("/api/usage").status_code == 403
        client.get("/?t=t0ken")
        seen = client.get("/api/usage").json()
        assert seen["atom_gb"] > 0 and seen["mac_gb"] > 0 and seen["claude"]["month"] == 0
