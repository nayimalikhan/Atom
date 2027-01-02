"""Atom answers in English, whatever it is spoken to in."""

import pytest

from atom import english
from tests.test_coordinator import ask, said
from tests.test_inbox import links, web  # noqa: F401


@pytest.mark.parametrize("text", ["सुबह जल्दी उठने के दो आसान तरीके बताओ", "Aaj kaam karne ka mann nahi hai", "Acchi chai banane ke liye paani ko ubalna chahiye", "Mujhe kal kahan jaana chahiye?"])
def test_another_language_is_noticed(text):
    assert english.other(text)


@pytest.mark.parametrize("text", ["Boil the water, then add two spoons of tea.", "You said Meera and Anaïs come to the café on Friday.", "The song is called “सुबह”, and it is lovely.",
                                  "Hai Phong is a city in Vietnam.", "Do main points go to a list, or ya know, not?", "`git rebase main`", ""])
def test_english_with_names_is_english(text):
    assert not english.other(text)


def test_a_hindi_answer_is_never_kept(atom, ai):
    ai.requests, ai.replies = [], ["चाय बनाने के लिए पानी उबालें। फिर चाय डालें।", "Boil the water, then add the tea."]
    events = ask(atom, "Acchi chai banane ka tareeka kya hai?", choice="local")
    assert said(events) == "Boil the water, then add the tea." and "चाय" not in "".join(e.get("text", "") for e in events)
    assert "Answer in English only" in str(ai.requests[0])


def test_it_says_so_if_english_never_comes(atom, ai):
    ai.replies = ["चाय बनाने के लिए पानी उबालें।"] * 6
    assert "in English" in said(ask(atom, "What makes a good cup of tea?", choice="local"))


def test_a_translation_may_be_in_hindi(atom, ai):
    ai.replies = ["आपका दिन शुभ हो मेरे प्यारे दोस्त"]
    assert said(ask(atom, "Translate into Hindi: have a good day, my dear friend", choice="local")) == "आपका दिन शुभ हो मेरे प्यारे दोस्त"


def test_what_someone_wanted_is_read_and_not_guessed_from_the_subject(links, atom, ai, web):  # noqa: F811
    web.add_mail("q1", "Sana <sana@x.com>", "Thumbnail", "Which one do you want, blue or red?")
    one = atom.gate.request("find_email", {"query": "in:inbox", "account": ""}).text.split("\n")[0].removeprefix("id: ")
    ai.replies = [[("find_email", {"query": "from:sana", "account": ""})], "She asked for a thumbnail.", [("read_email", {"id": one})], "She wants you to choose between blue and red."]
    events = ask(atom, "What did Sana want?", choice="local")
    assert said(events) == "She wants you to choose between blue and red." and "asked for a thumbnail" not in "".join(e.get("text", "") for e in events)
