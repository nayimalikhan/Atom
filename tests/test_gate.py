"""The permission gate: allowed actions go through, reserved ones wait, forbidden ones never run."""

import pytest

from atom.gate import Gate
from atom.settings import Settings
from atom.store import Store
from atom.tools import Tool, build_tools

PHRASE = "Yes, I confirm"


def test_saving_a_new_file_goes_ahead_and_is_checked(gate, folder):
    result = gate.request("save_file", {"name": "idea.md", "text": "hello"})
    assert result.status == "done" and result.checked
    assert (folder / "idea.md").read_text() == "hello"


def test_deleting_waits_and_leaves_the_file_alone(gate, folder):
    (folder / "idea.md").write_text("hello")
    result = gate.request("delete_file", {"name": "idea.md"})
    assert result.status == "waiting"
    assert (folder / "idea.md").exists()


def test_an_important_approval_needs_the_phrase(gate, folder):
    (folder / "idea.md").write_text("hello")
    waiting = gate.request("delete_file", {"name": "idea.md"})
    assert gate.approve(waiting.approval_id, "yes").status == "waiting"
    assert (folder / "idea.md").exists()
    done = gate.approve(waiting.approval_id, "yes, i confirm.")
    assert done.status == "done" and done.checked
    assert not (folder / "idea.md").exists()


def test_a_deleted_file_can_still_be_recovered(gate, folder):
    (folder / "idea.md").write_text("hello")
    gate.approve(gate.request("delete_file", {"name": "idea.md"}).approval_id, PHRASE)
    kept = [p for p in (folder / ".bin").iterdir()]
    assert [p.read_text() for p in kept] == ["hello"]


def test_replacing_a_file_asks_first(gate, folder):
    (folder / "idea.md").write_text("old")
    waiting = gate.request("save_file", {"name": "idea.md", "text": "new"})
    assert waiting.status == "waiting"
    assert (folder / "idea.md").read_text() == "old"
    assert gate.approve(waiting.approval_id).status == "done"
    assert (folder / "idea.md").read_text() == "new"


def test_an_approval_dies_if_the_file_changed_since_it_was_shown(gate, folder):
    (folder / "idea.md").write_text("hello")
    waiting = gate.request("delete_file", {"name": "idea.md"})
    (folder / "idea.md").write_text("something important")
    assert gate.approve(waiting.approval_id, PHRASE).status == "refused"
    assert (folder / "idea.md").read_text() == "something important"


def test_an_approval_works_only_once(gate, folder):
    (folder / "idea.md").write_text("hello")
    waiting = gate.request("delete_file", {"name": "idea.md"})
    gate.approve(waiting.approval_id, PHRASE)
    (folder / "idea.md").write_text("hello")
    assert gate.approve(waiting.approval_id, PHRASE).status == "refused"
    assert (folder / "idea.md").exists()


def test_a_rejected_action_never_runs(gate, folder):
    (folder / "idea.md").write_text("hello")
    waiting = gate.request("delete_file", {"name": "idea.md"})
    gate.reject(waiting.approval_id)
    assert gate.approve(waiting.approval_id, PHRASE).status == "refused"
    assert (folder / "idea.md").exists()


def test_asking_twice_shows_one_card(gate, store, folder):
    (folder / "idea.md").write_text("hello")
    first = gate.request("delete_file", {"name": "idea.md"})
    assert gate.request("delete_file", {"name": "idea.md"}).approval_id == first.approval_id
    assert len(store.pending_approvals()) == 1


def test_unknown_and_malformed_actions_are_refused(gate):
    assert gate.request("send_money", {"to": "x"}).status == "refused"
    assert gate.request("save_file", {"name": "a.md"}).status == "refused"
    assert gate.request("save_file", {"name": "a.md", "text": 5}).status == "refused"
    assert gate.request("save_file", None).status == "refused"


@pytest.mark.parametrize("action", ["payments.send", "banking.read", "passwords.read", "security.change"])
def test_forbidden_actions_stay_forbidden_whatever_the_settings_say(tmp_path, action):
    settings = Settings(tmp_path / "d", {"files": {"folder": str(tmp_path / "A")}, "rules": {action: "go"}})
    ran = []
    tool = Tool("x", "x", {}, rule=lambda a: action, run=lambda a: ran.append(1) or "ok", check=lambda a, b: True)
    gate = Gate(settings, Store(tmp_path / "d" / "atom.db"), {"x": tool})
    assert gate.request("x", {}).status == "refused"
    assert ran == []


def test_settings_cannot_loosen_deleting(tmp_path):
    settings = Settings(
        tmp_path / "d", {"files": {"folder": str(tmp_path / "A")}, "rules": {"files.delete": "go"}}
    )
    gate = Gate(settings, Store(tmp_path / "d" / "atom.db"), build_tools(settings))
    (settings.folder / "a.md").write_text("x")
    assert gate.request("delete_file", {"name": "a.md"}).status == "waiting"


def test_settings_can_tighten_a_rule(tmp_path):
    settings = Settings(
        tmp_path / "d", {"files": {"folder": str(tmp_path / "A")}, "rules": {"files.save": "ask"}}
    )
    gate = Gate(settings, Store(tmp_path / "d" / "atom.db"), build_tools(settings))
    assert gate.request("save_file", {"name": "a.md", "text": "x"}).status == "waiting"


def test_the_stop_switch_blocks_everything_and_survives_a_restart(gate, store, settings, folder):
    (folder / "idea.md").write_text("hello")
    waiting = gate.request("delete_file", {"name": "idea.md"})
    store.set_stopped(True)
    reopened = Store(settings.data_dir / "atom.db")
    assert reopened.stopped
    gate = Gate(settings, reopened, build_tools(settings))
    assert gate.request("list_files", {}).status == "refused"
    assert gate.approve(waiting.approval_id, PHRASE).status == "refused"
    assert (folder / "idea.md").exists()
    reopened.set_stopped(False)
    assert gate.request("list_files", {}).status == "done"


@pytest.mark.parametrize("name", ["../x.md", "/etc/x.md", ".hidden", ".bin/x.md", "", "a/../../x.md", "a\0b"])
def test_files_outside_the_atom_folder_are_refused(gate, name, tmp_path):
    assert gate.request("save_file", {"name": name, "text": "x"}).status == "refused"
    assert gate.request("read_file", {"name": name}).status == "refused"


def test_a_link_out_of_the_folder_is_refused(gate, folder, tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("secret")
    (folder / "link.txt").symlink_to(secret)
    assert gate.request("read_file", {"name": "link.txt"}).status == "refused"
    assert "link.txt" not in gate.request("list_files", {}).text


def test_a_result_that_fails_its_check_is_never_called_done(settings, store):
    tool = Tool("x", "x", {}, rule=lambda a: "files.save", run=lambda a: "ok", check=lambda a, b: False)
    result = Gate(settings, store, {"x": tool}).request("x", {})
    assert result.status == "failed" and not result.checked


def test_an_action_cut_off_midway_is_reported_and_not_repeated(gate, store):
    store.log("save_file", "started", {"name": "a.md"})
    assert store.close_interrupted_actions() == 1
    assert store.activity()[0]["status"] == "unknown"
    assert store.close_interrupted_actions() == 0


def test_every_step_is_in_the_activity_log(gate, store, folder):
    gate.request("save_file", {"name": "a.md", "text": "x"})
    waiting = gate.request("delete_file", {"name": "a.md"})
    gate.approve(waiting.approval_id, PHRASE)
    statuses = [(r["action"], r["status"]) for r in reversed(store.activity())]
    assert statuses == [
        ("save_file", "done"), ("delete_file", "waiting"), ("delete_file", "approved"), ("delete_file", "done"),
    ]


def test_approvals_are_counted_per_kind_of_task(gate, store, folder):
    for n in range(2):
        (folder / "a.md").write_text("x")
        gate.approve(gate.request("delete_file", {"name": "a.md"}).approval_id, PHRASE)
    assert store.track_record() == {"files.delete": 2}
    (folder / "a.md").write_text("x")
    gate.reject(gate.request("delete_file", {"name": "a.md"}).approval_id)
    assert store.track_record() == {"files.delete": 0}
