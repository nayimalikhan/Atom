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
    settings.update({"limits": {"warn": 50, "stop": 100}})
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
    # 1000 in at $2/M + 100 out at $10/M = $0.003, in rupees with tax
    assert spending.month_total() == pytest.approx(0.003 * 93 * 1.18)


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
    settings.update({"name": "Sam", "limits": {"warn": 5, "stop": 10}})
    again = Settings(settings.data_dir)
    assert again["name"] == "Sam" and again["limits"]["stop"] == 10


@pytest.mark.parametrize("bad", [
    {"limits": {"warn": 20, "stop": 10}}, {"limits": {"stop": -1}}, {"limits": {"stop": float("nan")}},
    {"limits": {"stop": "10"}}, {"rules": {"files.save": "whatever"}},
    {"local": {"url": "http://example.com/v1"}}, {"local": {"url": "http://127.0.0.1@example.com/v1"}},
])
def test_bad_settings_are_refused(settings, bad):
    with pytest.raises(SettingsError):
        settings.update(bad)


def test_data_is_readable_only_by_its_owner(store, settings):
    assert (settings.data_dir / "atom.db").stat().st_mode & 0o077 == 0
    assert settings.data_dir.stat().st_mode & 0o077 == 0
