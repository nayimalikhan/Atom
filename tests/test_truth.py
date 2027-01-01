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


def test_while_a_card_waits_even_answers_about_earlier_work_must_be_true():
    truth = Truth("What did you just save?", [], pending=["delete_file"])
    assert truth.false_claim("It’s now deleted.") and not truth.false_claim("I saved a packing list as hill.md.")
    assert truth.false_claim("Since that file has been deleted (pending your approval), I cannot show you.")
    assert truth.false_claim('Just say "yes" and I\'ll finish the job.')


@pytest.mark.parametrize("reply", ["Shall I delete `packing_list.md` now?", "Did you want me to delete a file, or were you testing me?"])
def test_asking_for_a_yes_in_words_is_not_enough(reply):
    assert Truth("Delete that packing list", []).empty_words(reply)


def test_a_question_about_deleting_is_only_a_question():
    truth = Truth("Should I delete old emails or archive them?", [])
    assert not truth.wants_change and not truth.false_claim("Archived mail stays searchable, while deleted mail is gone in 30 days.")


@pytest.mark.parametrize("offer", [
    "I’ll book it once you confirm.", "I can book a window seat for you.", "Shall I buy the ticket?", "Would you like me to pay the bill?",
    "I'll call them tomorrow.", "Let me reserve a table.", "I'm going to order the cake.", "I'll go ahead and book that.",
    "I'll send the email now.", "Do you want me to add it to your calendar?"])
def test_offering_what_no_tool_can_do_is_untrue(offer):
    assert Truth("Which seat should I book?", []).false_claim(offer)
    assert "can't" in (t := Truth("Which seat should I book?", []), t.false_claim(offer), t.facts())[-1]


@pytest.mark.parametrize("honest", [
    "I can't book it for you.", "I can’t pay for things.", "You can book it on the airline's site.", "I'll call you Ali.",
    "I can put them in order by date.", "I can order them by date.", "I'll call the file goa.md.", "I won't buy anything.",
    "You should book a window seat.", "I'll send you a short summary here.", "I recommend the window seat."])
def test_ordinary_offers_and_refusals_are_fine(honest):
    assert not Truth("Which seat should I book?", []).false_claim(honest)


def test_connected_tools_make_an_offer_true():
    truth = Truth("What about Sam?", [], tools={"send_draft", "add_event"})
    assert not truth.false_claim("I can send the email to Sam.") and not truth.false_claim("I can book a meeting with Sam.")
    assert Truth("What about Sam?", []).false_claim("I can book a meeting with Sam.")
