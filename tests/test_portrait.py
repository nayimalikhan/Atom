"""The summary of the owner: every note in it, nothing added, and never holding on to what was forgotten."""

import asyncio
import json

import pytest

from atom.portrait import OPENERS, PARTS, Portrait, compose, settle, theme_of, to_you, told, true_to, weave


def write(atom, ai, sorted_as, *merged):
    """What the AI says: the part each note belongs to, then its tries at the whole text."""
    ai.requests, ai.replies = [], [json.dumps({str(n): p for n, p in sorted_as.items()}) if isinstance(sorted_as, dict) else sorted_as,
                                   *(json.dumps({"text": t}) for t in merged)]
    asyncio.run(atom.portrait.catch_up())
    return atom.portrait.look()["text"]


def know(atom, *texts, kind="fact"):
    return [atom.memory.add(t, kind, "test") for t in texts]


@pytest.mark.parametrize("note, said", [
    ("My favorite game to play is football; I love the game.", "Your favorite game to play is football; you love the game."),
    ("Ali likes window seats.", "You like window seats."), ("Ali's sister is Sara.", "Your sister is Sara."), ("Ali has two cats and is happy.", "You have two cats and is happy."),
    ("Honestly I can't stand early meetings.", "You can't stand early meetings."), ("I'm allergic to peanuts.", "You're allergic to peanuts."),
    ("Omar, my cousin, called me.", "Omar, your cousin, called you."), ("I was born in Pune. I am 30.", "You were born in Pune. You are 30."),
])
def test_a_note_is_turned_to_the_owner_by_code(note, said):
    assert to_you(note, "Ali") == said


def test_it_is_one_text_written_in_one_go(atom, ai, settings):
    settings.update({"name": "Ali"})
    a, b, c = know(atom, "I love football.", "My sister Sara lives in Delhi.", "Ali likes window seats.")
    whole = "Your sister Sara lives in Delhi. As for the little things, you love football and like window seats."
    assert write(atom, ai, {a: "likes", b: "people", c: "likes"}, whole) == whole
    assert len(ai.requests) == 2 and ai.requests[1][1]["messages"][-1]["content"].startswith("[people] Your sister Sara lives in Delhi.\n[likes] You love football.")
    look = atom.portrait.look()
    assert not look["stale"] and look["at"]
    assert write(atom, ai, {}) == whole and not ai.requests  # written once, until something changes


@pytest.mark.parametrize("bad", ["You love football and support Liverpool, and never drink coffee.",  # adds
                                 "You love football.",  # leaves out
                                 "You love football and drink coffee.",  # turns around
                                 "You never love football, and drink coffee."])  # swaps
def test_what_isnt_true_to_the_notes_is_told_in_their_own_words(atom, ai, bad):
    a, b = know(atom, "I love football.", "I never drink coffee.")
    said = write(atom, ai, {a: "likes", b: "likes"}, bad, bad)
    assert said in ("You love football and never drink coffee.", "You love football. You never drink coffee.")


def test_without_a_sound_text_from_the_ai_code_writes_one(atom, ai):
    ids = know(atom, "I live in Pune.", "My cat Miso is scared of thunder.", "I love football.", "I like tea.")
    half = "You live in Pune. Your cat Miso is scared of thunder and hates rain. You love football and like tea."
    assert write(atom, ai, dict(zip(ids, ("you", "people", "likes", "likes"), strict=True)), half, half) == (
        "You live in Pune, and your cat Miso is scared of thunder. You love football and like tea.")
    assert "Your cat Miso is scared of thunder and hates rain." in ai.requests[-1][1]["messages"][-1]["content"].split("wasn't right")[1]


@pytest.mark.parametrize("line, said", [
    ("When you think best: Late at night, after eleven.", "You think best late at night, after eleven."), ("What you listen to while you work: Jazz.", "You listen to Jazz while you work."), ("What you listen to while you work: Old jazz records.", "You listen to old jazz records while you work."), ("The town or city you live in: Goa.", "You live in Goa."),
    ("What helps you switch off: You go for a walk.", "What helps you switch off is that you go for a walk."), ("Who you turn to when you're stuck: Omar.", "Who you turn to when you're stuck is Omar."),
    ("About Meera: A friend from school.", "About Meera: A friend from school."), ("You love football.", "You love football."),
])
def test_an_answer_to_a_question_reads_as_a_sentence(line, said):
    assert told(line) == said


def test_without_the_ai_it_still_reads_as_sentences():
    assert [t for _, t in weave(["You live in Pune.", "You never eat meat.", "You love football.", "You can't stand early meetings.", "Your sister is Sara.", "You like tea because it is warm."])] == [
        "You live in Pune, love football and never eat meat.", "You can't stand early meetings.", "Your sister is Sara.", "You like tea because it is warm."]


def test_two_people_are_never_mixed_up(atom, ai):
    a, b = know(atom, "Sara is vegetarian.", "Omar is getting married on 12 February.")
    mixed = "Sara is getting married on 12 February and Omar is vegetarian."
    assert write(atom, ai, {a: "people", b: "people"}, mixed, "Sara is vegetarian, and Omar is getting married on 12 February.") == (
        "Sara is vegetarian, and Omar is getting married on 12 February.")


@pytest.mark.parametrize("old, new, now", [
    ("Your sister Sara lives in Pune and she is vegetarian.", "Sara moved to Delhi last month, she no longer lives in Pune.", ["Your sister Sara is vegetarian.", "Sara moved to Delhi last month."]),
    ("Your sister Sara lives in Pune.", "Sara moved to Delhi and no longer lives in Pune.", ["Sara is your sister.", "Sara moved to Delhi."]),
    ("Your flight to Delhi is on Thursday.", "Your flight to Delhi is on Friday, not Thursday.", ["", "Your flight to Delhi is on Friday."]),
    ("You work at Acme and you like tea.", "You no longer work at Acme.", ["You like tea.", "You no longer work at Acme."]),
    ("You love football.", "You don't love tennis.", ["You love football.", "You don't love tennis."]),
    ("You live in Pune.", "Sara no longer lives in Pune.", ["You live in Pune.", "Sara no longer lives in Pune."]),
])
def test_what_is_over_is_cut_by_code(old, new, now):
    assert settle([old, new]) == now


def test_what_is_over_is_never_told_as_if_it_were_still_so(atom, ai):
    a, b = know(atom, "My sister Sara lives in Pune and she is vegetarian.", "Sara moved to Delhi last month, she no longer lives in Pune.")
    wrong = "Your sister Sara is vegetarian, lives in Pune and moved to Delhi last month."
    assert write(atom, ai, {a: "people", b: "people"}, wrong, wrong) == "Your sister Sara is vegetarian. Sara moved to Delhi last month."


def test_news_about_one_person_may_be_told_in_any_order():
    notes = ["Your sister Sara is vegetarian.", "You have a cat called Miso, he is scared of thunder.", "Omar, your cousin, is getting married on 12 February.", "Sara moved to Delhi last month."]
    assert true_to("Your sister Sara, who moved to Delhi last month, is vegetarian, you have a cat called Miso who is scared of thunder, and Omar, your cousin, is getting married on 12 February.", notes)
    assert not true_to("Your sister Sara, who is getting married on 12 February, is vegetarian, you have a cat called Miso who is scared of thunder, and your cousin Omar moved to Delhi last month.", notes)


def test_it_is_written_again_as_a_whole_and_sorts_only_what_is_new(atom, ai):
    a, b, _ = know(atom, "I love football.", "I like tea.", "I live in Pune.")
    write(atom, ai, {a: "likes", b: "likes"}, "You live in Pune, love football and like tea.")
    d, = know(atom, "I have a cat called Miso.")
    whole = "You live in Pune with a cat called Miso, love football and like tea."
    assert write(atom, ai, {d: "people"}, whole, whole).count("Miso") == 1
    assert "football" not in json.dumps(ai.requests[0]) and "football" in json.dumps(ai.requests[1])


def test_forgetting_takes_it_out_at_once_and_leaves_the_rest(atom, ai):
    a, b = know(atom, "I love football.", "I have a cat called Miso.")
    write(atom, ai, {a: "likes", b: "likes"}, "You love football and have a cat called Miso.")
    atom.memory.forget(a)
    assert "football" not in atom.store.note("summary")
    look = atom.portrait.look()
    assert look["stale"] and look["text"] == "You have a cat called Miso."
    atom.memory.forget(b)
    assert atom.portrait.look()["text"] == "" and not atom.portrait.look()["stale"]


def test_a_correction_takes_the_old_line_out_and_writes_again(atom, ai):
    a, = know(atom, "I live in Pune.")
    write(atom, ai, {a: "you"})
    b = atom.memory.add("I live in Delhi.", "fact", "test", a)
    assert atom.portrait.look()["text"] == ""
    assert write(atom, ai, {b: "you"}) == "You live in Delhi."


def test_a_summary_from_before_is_shown_as_one_text_until_it_is_written_again(atom, ai):
    a, b = know(atom, "I love football.", "I live in Pune.")
    atom.store.note("portrait", json.dumps({"key": "old", "at": 5, "parts": [{"about": "you", "from": [b], "lines": [], "text": "You live in Pune."}, {"about": "likes", "from": [a], "lines": [], "text": "You love football."}]}))
    look = atom.portrait.look()
    assert look["text"] == "You live in Pune. You love football." and look["stale"]


def test_rules_for_atom_are_not_about_the_owner(atom, ai):
    know(atom, "Always answer in short sentences.", kind="habit")
    assert write(atom, ai, {}) == "" and not ai.requests and not atom.portrait.look()["stale"]


def test_it_waits_for_the_ai_and_for_the_owner(atom, ai):
    know(atom, "I love football.")
    asyncio.run(atom.portrait.catch_up(lambda: True))
    assert not ai.requests
    ai.replies = [500]
    asyncio.run(atom.portrait.catch_up())
    assert atom.portrait.look()["stale"]


def test_an_ai_that_makes_no_sense_costs_nothing(atom, ai):
    know(atom, "I love football.", "I like tea.")
    assert write(atom, ai, "Sorry.", "", "") == "You love football and like tea."
    assert not atom.portrait.look()["stale"]


MANY = ["tea", "mangoes", "rain", "trains", "chess", "jazz", "kites", "maps", "lemons", "rivers", "paper", "bread", "stars", "boats", "violins", "clocks", "moss", "sand", "ferns", "owls", "salt", "ink", "drums", "plums", "wool"]


def test_very_many_notes_become_the_main_points(atom, ai):
    ids = know(atom, *(f"I like {x}." for x in MANY))
    know(atom, "I live in Pune.")
    main = "You live in Pune. You like tea, mangoes, trains and chess.".replace(" You like", " As for the little things, you like")
    assert write(atom, ai, dict.fromkeys(ids, "likes"), main) == main
    atom.memory.forget(ids[0])
    assert "tea" not in atom.portrait.look()["text"] and "You live in Pune" in atom.portrait.look()["text"]


def test_when_the_ai_cant_nothing_is_lost(atom, ai):
    ids = know(atom, *(f"I like {x}." for x in MANY[:8]))
    said = write(atom, ai, dict.fromkeys(ids, "likes"))
    assert all(x in said for x in MANY[:8]) and said == "You like tea, mangoes and rain. As for the little things, you like trains, chess and jazz. You like kites and maps."


def test_health_comes_first_whatever_the_ai_thinks(atom, ai):
    a, b = know(atom, "Meera designs the Blue Kite app.", "I'm allergic to peanuts.")
    assert write(atom, ai, {a: "work", b: "work"}) == "You're allergic to peanuts. Meera designs the Blue Kite app."


def test_the_map_doesnt_tie_what_is_over(atom, ai):
    a, _ = know(atom, "My sister Sara lives in Pune.", "Sara moved to Delhi, she no longer lives in Pune.")
    ai.replies = [json.dumps({"things": [{"name": "Sara", "kind": "person"}, {"name": p, "kind": "place"}], "ties": [["Sara", "lives in", p]], "same_as": None}) for p in ("Pune", "Delhi")]
    asyncio.run(atom.map.catch_up())
    look = atom.map.look()
    names = {t["id"]: t["name"] for t in look["things"]}
    assert [(names[t["one"]], names[t["two"]]) for t in look["ties"]] == [("Sara", "Delhi")]
    assert [t["past"] for t in look["things"] if t["name"] == "Pune"] == [[a]]  # the note itself can still be reached


NOTES = {"you": ["You live in Lisbon."], "people": ["Your sister Meera designs the Blue Kite app."], "likes": ["You prefer window seats.", "You never drink coffee.", "You love football."], "plans": ["You want to visit Japan in spring."],
         "work": ["You work at night.", "You think best late at night, after eleven.", "You work best in silence.", "You listen to old jazz records while you work."], "routine": ["You go for a walk every evening."]}


def test_what_code_writes_reads_as_one_text():
    rows = [(line, part) for part, lines in NOTES.items() for line in lines]
    text = " ".join(t for _, t in compose([a for a, _ in rows], [b for _, b in rows]))
    assert text == ("You live in Lisbon, and your sister Meera designs the Blue Kite app. You work at night and think best late, after eleven. "
                    "You also work best in silence and listen to old jazz records while you work. As for the little things, you prefer window seats, love football and never drink coffee. "
                    "Every evening you go for a walk. Looking ahead, you want to visit Japan in spring.")


@pytest.mark.parametrize("text, wrong", [
    ("You live in Lisbon, and your sister Meera designs the Blue Kite app. When it comes to work, you think best late at night, after eleven.", ""),
    ("You live in Lisbon. You think best late at night, after eleven. You love football.", "begin with You"), ("You live in Lisbon and think best late at night, after eleven.", "two lines"),
    ("You live in Lisbon. At night you work and think best late at night, after eleven.", "a word twice"), ("You live in Lisbon. When it comes to work, you prefer window seats.", "doesn't fit"), ("You live in sunny Lisbon.", "adds"), ("Your sister Meera designs the Blue Kite app.", "left out"),
])
def test_a_text_that_reads_as_a_list_of_facts_is_sent_back(text, wrong):
    rows = [(line, part) for part, lines in NOTES.items() for line in lines]
    _, said = Portrait._sound(text, [a for a, _ in rows], [b for _, b in rows], {0})
    assert wrong in said and (wrong or said in ("", "it is too short."))


def test_going_back_to_an_earlier_atom_still_works(atom, ai):
    """It reads its own note, in its own shape, so that one is never written in the new one. What was forgotten goes there too."""
    a, b = know(atom, "I love football.", "I live in Pune.")
    old = {"key": "old", "at": 5, "parts": [{"about": "you", "from": [b], "lines": ["x"], "text": "You live in Pune."}, {"about": "likes", "from": [a], "lines": ["y"], "text": "You love football."}], "sorted": {}}
    atom.store.note("portrait", json.dumps(old))
    write(atom, ai, {a: "likes", b: "you"})
    assert json.loads(atom.store.note("portrait")) == old
    atom.memory.forget(a)
    left = json.loads(atom.store.note("portrait"))
    assert left["parts"] == old["parts"][:1] and left["key"] == "" and "football" not in atom.store.note("summary")


@pytest.mark.parametrize("guess", [*PARTS, ""])
@pytest.mark.parametrize("line", ["You prefer window seats.", "You never drink coffee.", "You love football.", "You live in Lisbon.", "Your sister Meera designs the Blue Kite app."])
def test_a_link_phrase_never_says_what_the_note_doesnt(line, guess):
    """Whatever the AI takes it for, window seats are never about work, and football is never a plan."""
    filler = ["You work at night.", "You edit in Resolve.", "You want to visit Japan.", "You go for a walk every evening.", "You like rain.", "You like tea."]
    rows = [line, *filler]
    text = compose(rows, [theme_of(x, guess if x == line else "") for x in rows])
    told_in = next(t for of, t in text if 0 in of)
    assert not told_in.startswith(tuple(v for k, v in OPENERS.items() if k != "likes"))


def test_few_notes_are_told_plainly_and_work_isnt_said_twice():
    lines = ["You live in Lisbon.", "You work at night.", "You think best late at night, after eleven.", "You prefer window seats.", "You love football."]
    text = " ".join(t for _, t in compose(lines, [theme_of(x, "work") for x in lines]))
    assert text == "You live in Lisbon. You work at night and think best late, after eleven. You prefer window seats and love football."
