"""Telegram: only the owner is answered, private things stay on the Mac, and approvals work from the phone."""

import asyncio
import io

import numpy as np
import pytest

from atom.ears import RATE
from atom.phone import Phone, voice_samples
from atom.tools import ToolError
from tests.fake_services import FakeTelegram


class Ears:
    ready = True

    def hear(self, sound):
        self.seconds = len(sound) / 2 / RATE
        return "what is two plus two"


@pytest.fixture
def web():
    fake = FakeTelegram()
    yield fake
    fake.close()


@pytest.fixture
def phone(atom, web):
    return Phone(atom, Ears(), web.base)


def talk(phone, web, *steps):
    """Pair the phone, then let Atom read and answer each step."""
    async def go():
        if not phone.ready:
            await phone.connect(web.TOKEN)
            web.says(f"/start {phone.code}")
            await phone.look(0)
        web.sent.clear()
        phone.waiting = asyncio.Queue()
        worker = asyncio.create_task(phone._work())
        for step in steps:
            step()
            await phone.look(0)
            await asyncio.sleep(0)
            while phone.waiting.qsize() or phone.atom.jobs:
                await asyncio.sleep(0.01)
        worker.cancel()
        phone.http = type(phone.http)()
    asyncio.run(go())
    return [m["text"] for m in web.sent]


def test_only_the_person_with_the_secret_link_is_paired(phone, web, settings):
    async def go():
        link = await phone.connect(web.TOKEN)
        assert link == f"https://t.me/my_atom_bot?start={phone.code}"
        web.says("/start guess", sender=66)
        web.says("hello", sender=66)
        await phone.look(0)
        assert not phone.ready and not web.sent
        web.says(f"/start {phone.code}", sender=7)
        await phone.look(0)
    asyncio.run(go())
    assert settings["telegram"]["owner"] == 7 and not phone.link


def test_a_wrong_token_is_refused_without_repeating_it(phone, web):
    with pytest.raises(ToolError) as problem:
        asyncio.run(phone.connect("999:" + "b" * 35))
    assert "bbb" not in str(problem.value) and not phone.token


def test_it_answers_the_owner_and_nobody_else(phone, web, ai):
    ai.replies = ["Four.", "Never sent."]
    out = talk(phone, web, lambda: web.says("2+2"), lambda: web.says("2+2", sender=66), lambda: web.says("2+2", chat="group"))
    assert out == ["Four."] and len(ai.requests) == 1


def test_nothing_is_done_twice_after_a_restart(phone, web, ai):
    ai.replies = ["Four.", "Again."]
    talk(phone, web, lambda: web.says("2+2"))
    assert talk(phone, web, lambda: None) == []


def test_approving_an_important_action_needs_the_phrase(phone, web, folder, store):
    (folder / "old.md").write_text("bye")
    talk(phone, web, lambda: web.says("delete old.md"))
    card = store.pending_approvals()[0]["id"]
    assert web.sent[-1]["reply_markup"]["inline_keyboard"][0][0]["callback_data"] == f"y:{card}"
    assert "Yes, I confirm" in talk(phone, web, lambda: web.presses(f"y:{card}"))[-1] and (folder / "old.md").exists()
    talk(phone, web, lambda: web.presses(f"y:{card}", sender=66), lambda: web.says("Yes, I confirm."))
    assert not (folder / "old.md").exists()


def test_a_phrase_only_counts_straight_after_the_press(phone, web, folder, store, ai):
    (folder / "old.md").write_text("bye")
    ai.replies = ["Sunny.", "Confirm what?"]
    talk(phone, web, lambda: web.says("delete old.md"))
    card = store.pending_approvals()[0]["id"]
    talk(phone, web, lambda: web.presses(f"y:{card}"), lambda: web.says("How is the weather?"), lambda: web.says("Yes, I confirm"))
    assert (folder / "old.md").exists()


def test_private_answers_and_cards_stay_on_the_mac(phone, web, ai, folder):
    (folder / "passport.md").write_text("x")
    ai.replies = ["Your passport number is A1234567."]
    out = talk(phone, web, lambda: web.says("What is in my passport file?"), lambda: web.says("delete passport.md"))
    assert "A1234567" not in str(out) and "only on your Mac" in out[0]
    assert "passport" not in str(web.sent) and "reply_markup" not in str(web.sent)


def test_stop_from_the_phone(phone, web, store):
    assert "Stopped" in talk(phone, web, lambda: web.says("Stop"))[0]
    assert store.stopped


def test_a_voice_note_is_heard_and_answered(phone, web, ai):
    import soundfile

    sound = io.BytesIO()
    soundfile.write(sound, np.sin(np.linspace(0, 3000, 48_000)) * 0.4, 48_000, format="OGG", subtype="OPUS")
    web.voice = sound.getvalue()
    ai.replies = ["What is two plus two?", "Four."]  # first tidied, then answered
    out = talk(phone, web, lambda: web.says(voice={"file_id": "f", "duration": 1}))
    assert out == ["I heard: “What is two plus two?”", "Four."]
    assert phone.ears.seconds == pytest.approx(1, abs=0.05)
    assert len(voice_samples(web.voice)) == pytest.approx(RATE * 2, rel=0.05)
