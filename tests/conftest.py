import pytest

from atom.gate import Gate
from atom.settings import Settings
from atom.store import Store
from atom.tools import build_tools


@pytest.fixture
def settings(tmp_path):
    return Settings(tmp_path / "data", {"files": {"folder": str(tmp_path / "Atom")}})


@pytest.fixture
def store(settings):
    return Store(settings.data_dir / "atom.db")


@pytest.fixture
def folder(settings):
    return settings.folder


@pytest.fixture
def gate(settings, store):
    return Gate(settings, store, build_tools(settings))


@pytest.fixture
def ai():
    from tests.fake_ai import FakeAI

    fake = FakeAI()
    yield fake
    fake.close()


class Memory:
    """A key store that forgets everything when the test ends."""

    def __init__(self):
        self.saved = {}

    def get(self, name="claude-api-key"):
        return self.saved.get(name)

    def drop(self, name):
        self.saved.pop(name, None)

    def set(self, key, name="claude-api-key"):
        self.saved[name] = key


@pytest.fixture
def keys():
    return Memory()


@pytest.fixture
def atom(settings, store, ai, keys):
    from atom.coordinator import Coordinator

    settings.update({"local": {"url": ai.base + "/v1"}})
    return Coordinator(settings, store, keys, claude_url=ai.base, gpt_url=ai.base)


@pytest.fixture
def with_claude(atom, settings, keys):
    settings.update({"monthly_usd": {"warn": 5, "stop": 10}})
    keys.set("sk-ant-test")
    return atom


@pytest.fixture
def with_both(with_claude, keys):
    keys.set("sk-proj-test", "openai-api-key")
    return with_claude
