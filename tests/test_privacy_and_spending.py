import sqlite3

import pytest

from atom.privacy import hide_secrets, looks_private
from atom.settings import Settings, SettingsError
from atom.spending import LimitReached, Spending
from atom.store import Store


@pytest.mark.parametrize("text", [
    "Here is my passport number",
    "PAN: ABCDE1234F",
    "My Aadhaar is 2341 2341 2346",
    "The blood test results came back",
    "Summarise my income tax return",
    "Diagnosis: asthma",
    "Your credit card payment is due",
    "The API key for the site",
    "Invoice 42 attached",
    "ideas.md\npassport_scan.txt",
])
def test_private_text_is_spotted(text):
    assert looks_private(text)


@pytest.mark.parametrize("text", [
    "Plan three videos about street food",
    "Write a note about the taxi ride and the patient waiter",
    "Call 9876543210 at 5pm",
    "What is the capital of France?",
])
def test_ordinary_text_is_not_held_back(text):
    assert not looks_private(text)


def test_secrets_are_never_kept():
    text = hide_secrets("key sk-ant-api03-abcdefghijklmnop, password: hunter2 and card 4111 1111 1111 1111 ok")
    assert "abcdefgh" not in text and "hunter2" not in text and "4111" not in text
    assert text.endswith("ok")
    assert hide_secrets("order 1234 5678 9012 3456") == "order 1234 5678 9012 3456"


@pytest.fixture
def spending(settings, store):
    settings.update({"monthly_usd": {"warn": 0.5, "stop": 1}})
    return Spending(settings, store)


def test_no_limit_means_no_cloud(settings, store):
    with pytest.raises(LimitReached):
        Spending(settings, store).reserve("claude-sonnet-5-6", 100, 100)


def test_a_request_that_could_cross_the_limit_is_not_sent(spending):
    with pytest.raises(LimitReached):
        spending.reserve("claude-sonnet-5-6", 1_000_000, 100)
    assert spending.month_total() == 0


def test_real_cost_replaces_the_reservation(spending):
    r = spending.reserve("claude-sonnet-5-6", 1000, 16000)
    reserved = spending.month_total()
    spending.settle(r, [("claude-sonnet-5-6", {"input": 1000, "output": 100})])
    assert 0 < spending.month_total() < reserved
    # 1000 in at $2/M + 100 out at $10/M
    assert spending.month_total() == pytest.approx(0.003)


def test_a_crash_keeps_the_reservation(spending, settings):
    spending.reserve("claude-sonnet-5-6", 1000, 16000)
    again = Spending(settings, Store(settings.data_dir / "atom.db"))
    assert again.month_total() == spending.month_total() > 0


def test_an_unpriced_model_is_refused(spending):
    with pytest.raises(LimitReached):
        spending.reserve("mystery-model", 10, 10)


def test_warning_comes_before_the_stop(spending):
    assert not spending.warning()
    r = spending.reserve("claude-sonnet-5-6", 10, 10)
    spending.settle(r, [("claude-sonnet-5-6", {"input": 250_000, "output": 0})])
    assert spending.warning()


def test_settings_survive_a_restart(settings):
    settings.update({"name": "Sam", "monthly_usd": {"warn": 5, "stop": 10}})
    again = Settings(settings.data_dir)
    assert again["name"] == "Sam" and again["monthly_usd"]["stop"] == 10


@pytest.mark.parametrize("bad", [
    {"monthly_usd": {"warn": 20, "stop": 10}}, {"monthly_usd": {"stop": -1}}, {"monthly_usd": {"stop": float("nan")}},
    {"monthly_usd": {"stop": "10"}}, {"rules": {"files.save": "whatever"}},
    {"local": {"url": "http://example.com/v1"}}, {"local": {"url": "http://127.0.0.1@example.com/v1"}},
])
def test_bad_settings_are_refused(settings, bad):
    with pytest.raises(SettingsError):
        settings.update(bad)


def test_data_is_readable_only_by_its_owner(store, settings):
    assert (settings.data_dir / "atom.db").stat().st_mode & 0o077 == 0
    assert settings.data_dir.stat().st_mode & 0o077 == 0


def test_old_rupee_limits_become_dollars_and_never_grow(tmp_path):
    (tmp_path / "settings.json").write_text('{"name": "Sam", "limits": {"warn": 800, "stop": 950}}')
    settings = Settings(tmp_path)
    assert settings["monthly_usd"] == {"warn": 7.28, "stop": 8.65}  # 93 rupees a dollar, with 18% tax taken off
    assert '"limits"' not in (tmp_path / "settings.json").read_text()
    assert Settings(tmp_path)["monthly_usd"]["stop"] == 8.65


def test_old_spending_in_rupees_becomes_dollars_once(tmp_path):
    path = tmp_path / "atom.db"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE spending (id INTEGER PRIMARY KEY, at REAL NOT NULL, month TEXT NOT NULL, "
               "model TEXT NOT NULL, cost REAL NOT NULL, settled INTEGER NOT NULL DEFAULT 0)")
    db.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY, at REAL NOT NULL, role TEXT NOT NULL, "
               "text TEXT NOT NULL, private INTEGER NOT NULL DEFAULT 0, brain TEXT, task TEXT, ack_ms INTEGER, "
               "first_ms INTEGER)")
    db.execute("INSERT INTO spending (at, month, model, cost) VALUES (1, '2026-12', 'x', 109.74)")
    db.commit()
    db.close()
    for _ in range(2):
        store = Store(path)
        assert store.db.execute("SELECT usd FROM spending").fetchone()[0] == pytest.approx(1)
        store.add_message("user", "hi")
