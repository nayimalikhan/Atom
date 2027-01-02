"""What the owner's taps teach Atom about email. Every sender and email here is invented."""

import asyncio
import json

import pytest

from atom.senders import checked, house, shape
from atom.teach import Lessons
from atom.tools import ToolError
from tests.test_inbox import ME, links, names, opened, web  # noqa: F401 - fixtures
from tests.test_links import sign_in

LIST = [{"name": "List-Unsubscribe", "value": "<x>"}]
SWIFT = "SwiftCrate <updates@swiftcrate.example>"
KEY = "swiftcrate.example|updates"


def said(kind="updates", reason="none", clause="", who="nobody"):
    return json.dumps({"kind": kind, "clause": clause, "reason": reason, "who": who})


STUCK = said(reason="failed", clause="could not deliver your parcel", who="you")


def swift(web, ai, n=5, start=0):  # noqa: F811
    for i in range(start, start + n):
        web.add_mail(f"s{i}", SWIFT, f"Order {i} is on its way", "It left our shop.", checked="pass", extra=LIST)
    ai.replies += [said()] * n


def read(links):  # noqa: F811
    links.inbox.look()
    asyncio.run(links.inbox.think())
    return links.inbox.piles()


def stuck(web, ai, one="z1", sender=SWIFT, check="pass", subject="About order 99"):  # noqa: F811
    web.add_mail(one, sender, subject, "We could not deliver your parcel. Please choose a new day.", checked=check, extra=LIST)
    ai.replies.insert(0, STUCK)  # the newest email is read first


def later(links, days):  # noqa: F811
    was = links.inbox.now()
    links.inbox.now = lambda: was + days * 86400


def rule(links, choice="aside"):  # noqa: F811
    return links.inbox.teach.answer(KEY, choice)


def teach(links, one, what):  # noqa: F811
    return links.inbox.teach.say(f"{ME}/{one}", what)


# Who it is really from

@pytest.mark.parametrize("results, mail, found", [
    ("mx.google.com; dkim=pass header.i=@x.example; dmarc=pass (p=NONE) header.from=shop.example", "a@news.shop.example", "pass"),
    ("mx.google.com; dmarc=fail header.from=shop.example", "a@shop.example", "fail"),
    ("mx.google.com; dmarc=pass header.from=evil.example", "a@shop.example", "fail"),
    ("mx.google.com; dkim=pass header.i=@shop.example header.s=k; spf=pass", "a@shop.example", "pass"),
    ("mx.google.com; dkim=pass header.i=@evil.example; spf=pass", "a@shop.example", ""),
    ("mx.evil.example; dmarc=pass header.from=shop.example", "a@shop.example", ""), ("", "a@shop.example", ""),
])
def test_gmails_own_check_says_who_wrote(results, mail, found):
    assert checked(results, mail) == found


def test_a_check_that_came_inside_the_email_proves_nothing(links, web):  # noqa: F811
    web.add_mail("a1", SWIFT, "Order 1", "x", checked="fail",
                 extra=[])
    web.mail["a1"]["payload"]["headers"].append({"name": "Authentication-Results", "value": "mx.google.com; dmarc=pass header.from=swiftcrate.example"})
    assert links.mail.headers([f"{ME}/a1"])[0]["checked"] == "fail"


def test_shapes_and_houses():
    assert shape("Order 123 is on its way") == shape("Order 9A is on its way!") != shape("Order 1 is late")
    assert house("mail.shop.co.in") == "shop.co.in" and house("a.b.shop.example") == "shop.example"


# Groups, and what a yes would do

def test_a_card_shows_what_a_yes_would_do_and_nothing_hides_without_one(links, web, ai):  # noqa: F811
    swift(web, ai)
    stuck(web, ai)
    seen = read(links)
    assert names(seen["needs"]) == ["SwiftCrate"] and seen["needs"][0]["why"] == "Something failed"
    card = seen["cards"][0]
    assert card["name"] == "SwiftCrate updates" and "Set 5 aside, and keep showing the 1" in card["text"] and len(card["keep"]) == 1
    receipt = rule(links)
    after = links.inbox.piles()
    assert "stay out of your way, unless something failed" in receipt["text"] and not any(c["key"] == KEY for c in after["cards"])
    assert names(after["needs"]) == ["SwiftCrate"] and after["quiet"][0]["trial"] and len(after["quiet"][0]["rows"]) == 5
    assert all("INBOX" in m["labelIds"] for m in web.mail.values()) and not any(method != "GET" for method, url in web.asked if "gmail" in url)


def test_offers_and_deliveries_from_one_sender_are_two_groups(links, web, ai):  # noqa: F811
    for i in range(3):
        web.add_mail(f"o{i}", "SwiftCrate <deals@mail.swiftcrate.example>", f"Deal {i}", "Buy", checked="pass", extra=LIST)
    for i in range(3):
        web.add_mail(f"s{i}", SWIFT, f"Order {i}", "On its way", checked="pass", extra=LIST)
    ai.replies = [said()] * 3 + [said("offers")] * 3
    assert {c["name"] for c in read(links)["cards"] if c["key"] != "sample"} == {"SwiftCrate offers", "SwiftCrate updates"}


def test_an_urgent_email_still_gets_out_of_a_quiet_group(links, web, ai):  # noqa: F811
    swift(web, ai)
    read(links)
    rule(links)
    web.add_mail("z2", SWIFT, "Your order failed", "x", checked="pass", extra=LIST)
    links.inbox.look()  # before the AI on this Mac has read it
    assert names(links.inbox.piles()["unsure"]) == ["SwiftCrate"]
    web.add_mail("z3", SWIFT, "Security alert: new sign-in", "x", checked="pass", extra=LIST)
    ai.replies = [said(), said()]
    assert [r["why"] for r in read(links)["unsure"]] == ["About getting into one of your accounts"]


def test_a_reason_must_be_in_the_email_itself(links, web, ai):  # noqa: F811
    web.add_mail("a1", SWIFT, "Order 1", "All is well.", checked="pass", extra=LIST)
    web.add_mail("a2", "Shop <n@shop.example>", "Survey", "Choose your favourite colour now", checked="pass", extra=LIST)
    ai.replies = [said("offers", "choose", "Choose your favourite colour", "you"), said(reason="failed", clause="your parcel was lost", who="you")]
    seen = read(links)
    assert not seen["needs"] and not seen["unsure"] and seen["aside"] == 2


def test_at_most_four_cards_and_none_when_there_is_nothing_to_ask(links, web, ai):  # noqa: F811
    for g in range(6):
        for i in range(3):
            web.add_mail(f"g{g}x{i}", f"Shop{g} <n@shop{g}.example>", f"Hello {i}", "x", checked="pass", extra=LIST)
    ai.replies = [said()] * 18
    links.inbox.look()
    assert links.inbox.piles()["cards"] == []  # not before everything was read
    cards = read(links)["cards"]
    assert len(cards) == 4 and [c["key"] for c in cards].count("sample") == 1 and len(cards[-1]["sample"]) == 3


def test_a_week_of_silence_makes_no_rule_and_no_backlog(links, web, ai):  # noqa: F811
    swift(web, ai)
    for _ in range(7):
        assert len(read(links)["cards"]) == 1
        later(links, 1)
    assert links.inbox.teach.feedback.rules() == {} and links.inbox.teach.feedback.all() == []


def test_leave_alone_is_not_asked_again_for_a_month(links, web, ai):  # noqa: F811
    swift(web, ai)
    read(links)
    rule(links, "leave")
    later(links, 1)
    assert read(links)["cards"] == []
    later(links, 30)
    assert [c["key"] for c in read(links)["cards"]] == [KEY]


# One tap on one email

def test_this_needed_me_counts_at_once_for_the_same_kind_and_stops_the_rule(links, web, ai):  # noqa: F811
    swift(web, ai)
    read(links)
    rule(links)
    receipt = teach(links, "s1", "needs")
    seen = links.inbox.piles()
    assert "stopped setting SwiftCrate updates aside" in receipt["text"] and len(seen["needs"]) == 5
    later(links, 1)
    assert "I got one of these wrong" in read(links)["cards"][0]["text"]
    links.inbox.teach.undo(receipt["undo"])
    after = links.inbox.piles()
    assert not after["needs"] and after["aside"] == 5 and not links.inbox.teach.feedback.rules()[KEY]["stopped"]


@pytest.mark.parametrize("what", ["later", "handled"])
def test_not_now_and_already_handled_teach_nothing(links, web, ai, what):  # noqa: F811
    stuck(web, ai)
    stuck(web, ai, "z2")
    read(links)
    receipt = teach(links, "z1", what)
    seen = links.inbox.piles()
    assert len(seen["needs"]) == 1 and "learned nothing" in receipt["text"]
    later(links, 1.1)
    assert len(links.inbox.piles()["needs"]) == (2 if what == "later" else 1)


def test_wrong_only_moves_similar_email_to_not_sure_and_asks_after_two_days(links, web, ai):  # noqa: F811
    stuck(web, ai)
    stuck(web, ai, "z2")
    stuck(web, ai, "z3")
    read(links)
    assert "won’t hide any without your yes" in teach(links, "z1", "unimportant")["text"]
    seen = links.inbox.piles()
    assert not seen["needs"] and len(seen["unsure"]) == 2 and seen["aside"] == 0
    later(links, 1)
    assert "soon ask whether to set SwiftCrate updates aside" in teach(links, "z2", "unimportant")["text"]
    assert links.inbox.teach.feedback.rules() == {}


def test_each_kind_of_no_teaches_something_else(links, web, ai):  # noqa: F811
    for one in ("z1", "z2"):
        stuck(web, ai, one)
    read(links)
    lessons = lambda: Lessons(links.inbox.teach.feedback.all())
    for what, doubt, similar in (("unimportant", 1, False), ("irrelevant", 2, False), ("mistake", 0, False), ("later", 0, None)):
        receipt = teach(links, "z1", what)
        like = next(m for m in links.inbox.teach._live() if m["id"].endswith("z2"))
        assert (lessons().doubted(KEY), lessons().similar(like)) == (doubt, similar), what
        if what == "mistake":
            assert "wrong reason" in receipt["text"] and "doesn’t count against the sender" in receipt["text"]
        links.inbox.teach.undo(receipt["undo"])


def test_one_irrelevant_brings_the_question_but_never_the_rule(links, web, ai):  # noqa: F811
    web.add_mail("a1", "Ravi <ravi@x.example>", "Notes", "Here are the notes.", checked="pass")
    web.add_mail("a2", "Ravi <ravi@x.example>", "More notes", "Here are more notes.", checked="pass")
    ai.replies = ['{"kind": "informs", "will": "read"}'] * 2
    read(links)
    teach(links, "a1", "irrelevant")
    later(links, 1)
    seen = read(links)
    assert [c["name"] for c in seen["cards"]] == ["Ravi emails"] and names(seen["unsure"]) == ["Ravi"]


def test_two_misread_senders_make_a_reason_weaker_everywhere(links, web, ai):  # noqa: F811
    for n, what in enumerate(("mistake", "mistake")):
        stuck(web, ai, f"z{n}", f"Shop{n} <n@shop{n}.example>")
        read(links)
        teach(links, f"z{n}", what)
    stuck(web, ai, "b1", "PostHaste <n@posthaste.example>")
    ai.replies.append('{"needs": "unsure"}')
    assert names(read(links)["unsure"]) == ["PostHaste"]


def test_a_reason_carries_to_a_new_sender_but_the_group_does_not(links, web, ai):  # noqa: F811
    web.add_mail("a1", SWIFT, "Order 1", "We could not deliver your parcel.", checked="pass", extra=LIST)
    ai.replies = [said(reason="failed", clause="could not deliver your parcel", who="unknown")]
    assert names(read(links)["unsure"]) == ["SwiftCrate"]
    teach(links, "a1", "needs")
    web.add_mail("b1", "PostHaste <n@posthaste.example>", "Parcel", "We could not deliver your parcel.", checked="pass", extra=LIST)
    web.add_mail("b2", "PostHaste <n@posthaste.example>", "Hello", "Nice day.", checked="pass", extra=LIST)
    ai.replies = [said(), said(reason="failed", clause="could not deliver your parcel", who="unknown"), '{"needs": "yes"}']
    seen = read(links)
    assert sorted(names(seen["needs"])) == ["PostHaste", "SwiftCrate"] and seen["aside"] == 1


def test_judged_examples_reach_the_ai_on_this_mac_only_when_close(links, web, ai):  # noqa: F811
    stuck(web, ai, subject="Parcel trouble")
    read(links)
    teach(links, "z1", "irrelevant")
    ai.requests.clear()
    stuck(web, ai, "z2", subject="Another parcel")
    ai.replies.append('{"needs": "no"}')
    seen = read(links)
    asked = [json.dumps(sent) for kind, sent in ai.requests]
    assert len(asked) == 2 and "Parcel trouble" in asked[1] and "irrelevant" in asked[1] and len(seen["unsure"]) == 1
    assert all(kind == "local" for kind, _ in ai.requests)


# Fakes and money

def test_a_fake_never_joins_a_group_or_teaches_anything(links, web, ai):  # noqa: F811
    swift(web, ai)
    read(links)
    rule(links)
    stuck(web, ai, "f1", "SwiftCrate <updates@swiftcrate.example>", "fail")
    stuck(web, ai, "f2", "SwiftCrate <help@evilswiftcrate.example>")
    seen = read(links)
    fakes = {r["id"][-2:]: r["warning"] for r in seen["needs"] + seen["unsure"]}
    assert fakes == {"f1": "I can’t confirm who sent this", "f2": "I can’t confirm who sent this"}
    assert "learned nothing about the sender" in teach(links, "f1", "right")["text"]
    assert not any(r["warning"] for g in seen["quiet"] for r in g["rows"] if "warning" in r)


def test_bank_email_folds_only_after_a_yes_and_is_never_opened_or_hidden(links, web, ai):  # noqa: F811
    for i in range(4):
        web.add_mail(f"b{i}", "Harbour Bank <alerts@harbourbank.example>", f"Debited {i}", "Balance 10", checked="pass")
    seen = read(links)
    card = seen["cards"][0]
    assert len(seen["shut"]) == 4 and card["shut"] and card["name"] == "Harbour Bank alerts" and "Debited" not in json.dumps(seen)
    with pytest.raises(ToolError):
        links.inbox.teach.answer(card["key"], "show")
    links.inbox.teach.answer(card["key"], "aside")
    after = links.inbox.piles()
    assert after["shut"] == [] and len(after["quiet"][0]["rows"]) == 4 and "4 about money" in links.inbox.rest(after)
    assert ai.requests == [] and not any(opened(web, f"b{i}") for i in range(4))


# Undo, trial and honest counts

def test_undo_puts_everything_back_and_only_the_newest_first(links, web, ai):  # noqa: F811
    swift(web, ai)
    before = read(links)
    receipt = rule(links)
    second = teach(links, "s0", "needs")
    with pytest.raises(ToolError, match="newer"):
        links.inbox.teach.undo(receipt["undo"])
    links.inbox.teach.undo(second["undo"])
    links.inbox.teach.undo(receipt["undo"])
    assert links.inbox.piles() == before
    with pytest.raises(ToolError, match="already undone"):
        links.inbox.teach.undo(receipt["undo"])


def test_a_new_rule_stays_in_view_until_two_weeks_and_a_look(links, web, ai):  # noqa: F811
    swift(web, ai)
    read(links)
    rule(links)
    later(links, 15)
    assert links.inbox.teach.quiet()[0]["trial"]
    links.inbox.teach.looked(KEY)
    assert not links.inbox.teach.quiet()[0]["trial"]


def test_the_reverse_card_finds_a_miss_and_the_counts_are_honest(links, web, ai):  # noqa: F811
    swift(web, ai, 7)
    seen = read(links)
    assert seen["counts"] == "" and seen["cards"][-1]["key"] == "sample"
    teach(links, seen["cards"][-1]["sample"][0]["id"].rpartition("/")[2], "needs")
    assert links.inbox.piles()["counts"] == "I set aside 1 email so far. You checked 1 and brought back 1."


def test_signing_out_forgets_what_was_learned(links, web, ai, store):  # noqa: F811
    swift(web, ai)
    read(links)
    rule(links)
    teach(links, "s0", "needs")
    links.change("google-off", {"id": ME}, "")
    assert store._rows("SELECT * FROM feedback") == store._rows("SELECT * FROM rules") == []


def test_no_words_of_an_email_are_kept(links, web, ai, store):  # noqa: F811
    stuck(web, ai, subject="Zanzibar parcel")
    read(links)
    teach(links, "z1", "right")
    kept = json.dumps([store._rows(f"SELECT * FROM {t}") for t in ("mail", "feedback", "rules", "state")])
    assert "Zanzibar" not in kept and "deliver your" not in kept


def test_both_accounts_share_what_was_learned(links, web, ai):  # noqa: F811
    web.who = "studio@example.com"
    sign_in(links.google, web, "mail", "Business")
    swift(web, ai, 3)
    ai.replies += [said()] * 3
    read(links)
    rule(links)
    assert len(links.inbox.piles()["quiet"][0]["rows"]) == 6
