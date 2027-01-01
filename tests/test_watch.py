"""What Atom does by itself: reminders, reports, alerts and quiet hours, on a clock the test controls."""

import asyncio
import json
from datetime import datetime, timedelta

import pytest

from atom import backup
from atom.keys import CLAUDE
from atom.links import Links
from tests.fake_services import FakeGoogle, FakeN8n
from tests.test_links import sign_in


@pytest.fixture
def web():
    fakes = FakeGoogle(), FakeN8n()
    yield fakes
    for fake in fakes:
        fake.close()


@pytest.fixture
def links(atom, settings, keys, web):
    links = Links(settings, keys, web[0].hosts)
    links.attach(atom, None)
    links.told = []
    links.watch.notify = lambda text, item=None: links.told.append(text)
    links.clock = datetime.now().replace(hour=10, minute=0, second=0, microsecond=0)
    links.watch.now = lambda: links.clock
    return links


def tick(links):
    links.clock += timedelta(minutes=11)
    asyncio.run(links.watch.tick())
    out, links.told[:] = list(links.told), []
    return out


def notices(store):
    return [m["text"] for m in store.messages() if m["role"] == "notice"]


def test_a_reminder_comes_once_and_waits_out_the_night(links, atom, store):
    atom.memory.add_item("Call the bank", links.clock.timestamp(), "test")
    links.clock = links.clock.replace(hour=2)
    links.clock += timedelta(days=1)
    assert tick(links) == []
    links.clock = links.clock.replace(hour=8)
    assert tick(links) == ["Reminder: Call the bank"] and tick(links) == []


def test_nothing_runs_while_stopped(links, atom, store):
    atom.memory.add_item("Call the bank", links.clock.timestamp(), "test")
    store.set_stopped(True)
    assert tick(links) == []


def test_only_new_failures_raise_an_alert(links, web):
    n8n = web[1]
    n8n.add_run("1", "1", "error", links.clock.astimezone().isoformat(), "Render", "Out of credit")
    links.flows.connect(n8n.base, "good")
    assert tick(links) == []
    n8n.add_run("2", "1", "error", links.clock.astimezone().isoformat(), "Upload", "Quota used up")
    out = tick(links)
    assert len(out) == 1 and "Space Facts daily" in out[0] and "Upload" in out[0] and "Quota used up" in out[0]
    assert tick(links) == []


def test_a_steady_workflow_that_goes_quiet_is_noticed_once(links, web):
    for n in range(6, 1, -1):
        web[1].add_run(str(10 - n), "1", "success", (links.clock - timedelta(hours=n * 2)).astimezone().isoformat())
    links.flows.connect(web[1].base, "good")
    assert tick(links) == []
    links.clock += timedelta(hours=2)
    assert "gone quiet" in tick(links)[0] and tick(links) == []


def test_too_many_alerts_wait_for_the_report(links, store, settings):
    settings.update({"reports": {"interruptions": 2}})
    for n in range(4):
        asyncio.run(links.watch.alert(f"Thing {n}"))
    assert links.told == ["Thing 0", "Thing 1"]
    asyncio.run(links.watch.first_contact())
    assert "Thing 2" in notices(store)[-1] and "Thing 3" in notices(store)[-1]


def test_at_night_only_an_emergency_gets_through(links, web):
    links.clock = links.clock.replace(hour=3)
    web[0].add_mail("s1", "Google <no-reply@accounts.google.com>", "Security alert", "New sign-in")
    web[0].add_mail("s2", "Google <no-reply@accounts.google.com.evil.example>", "Security alert", "Click here")
    sign_in(links.google, web[0])
    asyncio.run(links.watch.alert("Not urgent"))
    out = tick(links)
    assert len(out) == 1 and "Security alert" in out[0] and tick(links) == []


def test_the_morning_report_comes_once_with_the_day_in_it(links, atom, store, web):
    sign_in(links.google, web[0])
    start = links.clock.replace(hour=15).astimezone()
    web[0].events["e1"] = {"id": "e1", "iCalUID": "e1", "summary": "Dentist", "start": {"dateTime": start.isoformat()},
                           "end": {"dateTime": (start + timedelta(hours=1)).isoformat()}}
    web[0].add_mail("m1", "Sam <sam@example.com>", "Budget question", "Can you confirm?")
    atom.memory.add_item("Pay rent", links.clock.timestamp(), "test")

    async def twice():
        await asyncio.gather(links.watch.first_contact(), links.watch.first_contact())
    asyncio.run(twice())
    assert len(notices(store)) == 1
    assert all(words in notices(store)[0] for words in ("15:00 to 16:00: Dentist", "Sam: Budget question", "Pay rent"))


def test_one_broken_connection_does_not_stop_the_report(links, store, web):
    sign_in(links.google, web[0])
    links.flows.connect(web[1].base, "good")
    web[1].close()
    links.flows.http.close()
    links.flows.http = type(links.flows.http)(timeout=1, base_url="http://127.0.0.1:1")
    links.settings.update({"n8n": {"url": "http://127.0.0.1:1"}})
    asyncio.run(links.watch.first_contact())
    assert "I couldn't check" in notices(store)[0] and "calendar" in notices(store)[0]


def test_the_evening_summary(links, atom, store):
    atom.memory.finish(atom.memory.add_item("Send parcel", None, "test"))
    links.clock = links.clock.replace(hour=21, minute=0)
    assert tick(links) == []
    links.clock = links.clock.replace(hour=21, minute=25)
    assert "Finished: Send parcel" in tick(links)[0] and tick(links) == []


def test_a_backup_can_really_be_restored(links, atom, store, settings, keys, folder, tmp_path):
    drive = tmp_path / "drive"
    drive.mkdir()
    keys.set("sk-ant-secret", CLAUDE)
    atom.memory.add("Prefers window seats", "fact", "test")
    (folder / "notes").mkdir()
    (folder / "notes" / "a.md").write_text("hello")
    key = links.change("backup", {"folder": str(drive)}, "")["key"]
    saved = next(drive.rglob("*.atombackup"))
    assert b"window seats" not in saved.read_bytes() and b"sk-ant-secret" not in saved.read_bytes()
    (folder / "notes" / "a.md").unlink()
    atom.memory.add("Added later", "fact", "test")
    with pytest.raises(backup.BackupError):
        backup.restore(settings, saved, backup.new_key())
    store.db.close()
    backup.restore(settings, saved, key.lower())
    from atom.memory import Memory
    from atom.store import Store
    assert [m["text"] for m in Memory(Store(settings.data_dir / "atom.db")).all()] == ["Prefers window seats"]
    assert (folder / "notes" / "a.md").read_text() == "hello"


def test_a_missing_drive_is_mentioned_after_three_days(links, tmp_path):
    drive = tmp_path / "drive"
    drive.mkdir()
    links.change("backup", {"folder": str(drive)}, "")
    drive.rename(tmp_path / "gone")
    links.clock += timedelta(days=1)
    assert tick(links) == []
    links.clock += timedelta(days=3)
    links.watch._last.clear()
    assert "haven't made a backup" in tick(links)[0]


def test_a_reminder_can_come_again_in_ten_minutes(links, atom):
    seen = []
    links.watch.notify = lambda text, item=None: seen.append((text, item))
    item = atom.memory.add_item("Call the bank", links.clock.timestamp(), "test")
    asyncio.run(links.watch.tick())
    assert seen == [("Reminder: Call the bank", item)] and atom.memory.next_due() is None
    atom.memory.later(item, links.clock.timestamp() + 600)
    asyncio.run(links.watch.tick())
    links.clock += timedelta(minutes=11)
    asyncio.run(links.watch.tick())
    assert len(seen) == 2


def test_the_app_is_told_in_one_line(capsys):
    from atom.app import tell_the_app

    tell_the_app("Reminder: call\nhome", 4)
    line = capsys.readouterr().out
    assert line.count("\n") == 1 and json.loads(line) == {"notify": "Reminder: call\nhome", "item": 4}


def test_a_report_leaves_without_its_private_lines(links, atom, store, monkeypatch):
    sent, shown = [], []

    async def send(text, *_):
        sent.append(text)

    monkeypatch.setattr(links.atom.phone, "send", send)
    monkeypatch.setattr(links.watch, "notify", lambda text, item: shown.append(text))
    atom.memory.add_item("Talk to Sana about the move", None, "test", private=True)
    atom.memory.add_item("Send parcel", None, "test")
    links.clock = links.clock.replace(hour=21, minute=35)
    asyncio.run(links.watch.tick())
    assert "Sana" not in sent[0] + shown[0] and "Send parcel" in sent[0] and "1 private thing is in Atom on your Mac." in sent[0]
    last = store.messages()[-1]
    assert "Talk to Sana about the move" in last["text"] and last["private"] and "\u2063" not in last["text"]
