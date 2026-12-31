"""Atom's words against the record of what its tools really did."""

import pytest

from atom.truth import Screen, Truth

DONE, WAITING = [("delete_file", "hill.md", "done, checked")], [("delete_file", "hill.md", "waiting")]


def shown(asked, reply, did=()):
    screen = Screen(Truth(asked, list(did)))
    return "".join(screen.feed(c) for c in reply) + screen.feed("", last=True), screen.closed


@pytest.mark.parametrize("reply", [
    "Understood. Deleting `hill.md`.", "It's now deleted, as requested.", "Done. The file has been deleted.",
    "I'll delete that right away.", "hill.md is gone.", "All done!", "I have successfully removed hill.md.",
    "**Deleted** hill.md", "The card is ready. It needs your approval.", "Sure, erasing it now.",
])
def test_claims_without_an_action_are_held_back(reply):
    assert shown("Delete hill.md", reply)[1]


@pytest.mark.parametrize("reply", ["It's now deleted, as requested.", "Done.", "Deleting hill.md now."])
def test_the_same_claims_are_false_while_waiting_and_true_once_done(reply):
    assert shown("Delete hill.md", reply, WAITING)[1]
    assert shown("Delete hill.md", reply, DONE) == (reply, False)


def test_it_also_catches_claims_when_the_owner_only_says_yes():
    assert shown("yes", "Deleting hill.md.")[1] and shown("yes please", "It's now deleted.")[1]


def test_deleting_does_not_excuse_a_false_save():
    assert shown("Delete hill.md and save b.md", "Deleted hill.md. Saved b.md.", DONE) == ("Deleted hill.md. ", True)


@pytest.mark.parametrize("asked, reply", [
    ("Delete hill.md", "That needs your yes. Nothing happens until you approve it."),
    ("Write me a poem", "The snow is gone, the leaves have turned,\nand every winter page is burned."),
    ("What did you save?", "I saved goa.md yesterday."),
])
def test_true_and_unrelated_words_pass_untouched(asked, reply):
    did = WAITING if "hill" in asked else ()
    assert shown(asked, reply, did) == (reply, False)
