"""An AI may tidy what the owner said. It may not add to it, lose a "never", or make a wish a fact."""

import pytest

from atom.faithful import lost, wrong

SAID = {
    1: "I have asthma.", 2: "Chess is the only time I sit still.", 3: "I find chess calming.", 4: "I am good at chess.",
    5: "I think best late at night, when everyone is asleep and i cant be disturbed", 6: "I like window seats.", 7: "My favourite game to play is chess; I love the game.",
    8: "My sister Meera lives in Lisbon and designs apps.", 9: "I'm building an app called Blue Kite.", 10: "I never drink coffee, but I like masala tea.",
    11: "I run a film channel called Night Desk.", 12: "I grew up in Pune and moved to Lisbon in 2019.", 13: "I hate early meetings.", 14: "I want to learn the piano.",
    15: "I usually cook on Sundays.",
}


def source(*of):
    return " . ".join(SAID[n] for n in of)


@pytest.mark.parametrize("text, of", [
    ("Chess is your favourite game, and you're good at it.", (7, 4)),
    ("You have asthma, and chess, which you find calming, is the only time you sit still.", (1, 2, 3)),
    ("Above all you love chess, the only thing that gets you to sit still, and you're good at it too.", (7, 2, 4)),
    ("Your mind is at its best late at night, once everyone is asleep and nobody can disturb you.", (5,)),
    ("You think best late at night, undisturbed, when everyone is asleep.", (5,)),
    ("You like a window seat.", (6,)), ("Your sister Meera, who designs apps, lives in Lisbon too.", (8, 12)),
    ("You're building an app, Blue Kite, and you run Night Desk, a channel about film.", (9, 11)),
    ("You never drink coffee, though you do like masala tea.", (10,)), ("You hate early meetings, since you think best late at night.", (13, 5)),
    ("You want to learn the piano.", (14,)), ("On Sundays you usually cook.", (15,)),
])
def test_a_natural_sentence_in_the_owners_words_is_fine(text, of):
    assert wrong(text, source(*of)) == ""


@pytest.mark.parametrize("text, of", [
    ("You love football.", (7,)), ("You're the best chess player in Pune.", (4, 12)), ("You drink coffee and masala tea.", (10,)), ("You have asthma, so chess helps you breathe.", (1, 2)),
    ("Your sister Meera grew up in Pune.", (8,)), ("You love early meetings.", (13,)), ("You can be disturbed late at night.", (5,)), ("You are a chess champion.", (4,)),
    ("You moved to Lisbon in 2018.", (12,)), ("Your sister Meena designs apps.", (8,)), ("You never drink masala tea.", (10,)), ("You learn the piano.", (14,)), ("You cook on Sundays.", (15,)),
    ("You always like window seats.", (6,)),
])
def test_anything_added_lost_or_turned_round_is_noticed(text, of):
    assert wrong(text, source(*of))


def test_nothing_the_owner_said_goes_missing():
    said = "Given I have asthma, chess is the only time, I sit still. Its calming. ALso, I am good at it"
    facts = ["I have asthma.", "Chess is the only time I sit still.", "Chess is calming for me.", "I am good at chess."]
    assert lost(said, facts) == [] and [wrong(f, "The story with me and chess: " + said) for f in facts] == [""] * 4
    assert lost(said, facts[1:]) == ["asthma"]
    assert lost("Im good at it and ive a cat", ["I am good at it.", "I have a cat."]) == []
    assert lost("Late at nite. I usualy paint", ["I paint late at night."]) == ["usualy"]
