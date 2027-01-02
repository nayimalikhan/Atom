"""What Atom can do, told from what is really set up on this Mac. No AI writes this, so it can't promise too much."""

import re

ASKED = re.compile(
    r"(?:(?:hey|hi|hello|so|ok|okay|and|atom|please|can you|could you|tell me|show me|explain)[\s,.!]+)*"
    r"(?:(?:what|which)(?: all| else| kind of| sort of| kinds of| sorts of)?(?: the)?(?: \w+)?(?: that)? (?:can|could|do|will) (?:you|atom)(?: all| actually| really)?"
    r"(?: (?:do|help(?: me| us)?(?: with)?|handle|offer))"
    r"|(?:what|which) (?:all )?(?:you|atom) can (?:all )?(?:do|help(?: me)?(?: with)?)"
    r"|how (?:can|could|do|will) (?:you|atom) help(?: me| us)?"
    r"|what (?:are|is) (?:you|atom) (?:able to do|capable of|good at)"
    r"|what (?:are|is) (?:your|atom['’]s) (?:abilities|capabilities|features|skills|powers))"
    r"(?: (?:for me|right now|now|today|with|through|via|together with|using|and|or|claude|gpt|chatgpt|on this mac|on my mac))*[\s?.!]*",
    re.IGNORECASE)

# What each connection opens up once the owner signs in.
OPENS = {
    "Gmail": "show which emails seem to need you, and which I’m not sure about. I only read",
    "Google Calendar": "see your day and spot clashes",
    "Google Drive": "find and read Docs, Sheets and Slides, in the folders you pick",
    "YouTube": "tell you how every channel is doing and which videos went out",
    "n8n": "watch your workflows and tell you what broke, where and how to fix it",
    "Telegram": "reach you on your phone with reminders, and take voice notes",
}


def asked(text: str) -> bool:
    return bool(ASKED.fullmatch(text.strip()))


def answer(claude: bool, gpt: bool, connections) -> str:
    """`claude` and `gpt` say whether each can be used now. `connections` have a name and a `ready` flag."""
    helpers = " and ".join(name for name, on in (("Claude", claude), ("GPT", gpt)) if on)
    ready = [c.name for c in connections if c.ready]
    waiting = [c.name for c in connections if not c.ready]
    said = ["I can take a goal, plan it, do the steps and check that they really happened. "
            + (f"Give me the big thinking too, because I bring in {helpers} when a job deserves it." if helpers else
               "Add a Claude or GPT key in Settings and I can take on much bigger thinking too.")]
    big = ["**Plan** your week, a launch or a whole project around what is already on your list",
           "**Turn a rough idea into a strategy**, compare the options and tell you which I would pick",
           "**Write** scripts, hooks, emails, proposals and posts, then sharpen them until they sound like you",
           "**Read a long file** and give you the summary, the weak spots and a better version, saved next to it",
           "**Argue with your plan** before the world does, or teach you something hard in plain English",
           "**Write and debug code**, or design an automation step by step"]
    said.append((f"## With help from {helpers}, now\n" if helpers else "## Once Claude or GPT is added\n") + "\n".join(f"- {b}" for b in big))
    said.append("## By myself, free and private on this Mac\n"
                "- **Remember** what you tell me, link it together and use it without being asked\n"
                "- **Remind** you on time, and keep your list\n"
            "- **Pick up where you left off**: ask “Where was I?”, also about one project\n"
            "- **Pick up a discussion**: when you return to one, I know what you ruled out and what was still open\n"
            "- **Keep your promises and decisions**: I ask about what you said you’d do, and weeks later how a decision turned out\n"
            "- **Learn how you choose**: I notice what you pick, guess your taste, and use it once you say I’m right\n"
                "- **Find, read, write and tidy** files in your Atom folder\n"
                "- **Talk** with you on a call, or write down what you say\n"
                "- **Work the night shift**: give me a big job with the word “overnight” and read the result in the morning\n"
                "- **Keep private things private**, so they never leave this Mac")
    rows = [f"| {n} | I can {OPENS[n]} | Connected |" for n in ready if n in OPENS]
    rows += [f"| {n} | I’ll {OPENS[n]} | Waiting for your sign-in |" for n in waiting if n in OPENS]
    rows += [f"| {n} | {what} | {'Connected' if on else 'Waiting for its key in Settings'} |" for n, what, on in (
        ("Claude", "Building, coding and getting work done", claude), ("GPT", "Your own life, creative direction and research on the web", gpt))]
    if claude and gpt:
        said.append("On bigger work, each of them checks the other’s and I bring you the better version. "
                    "Say “discuss this with GPT and Claude” and the three of us work out one recommendation.")
    said.append("## Your accounts\n| Account | What it opens | Now |\n|---|---|---|\n" + "\n".join(rows))
    said.append("**Try:** “Plan my launch and save it as a file”, “Here’s my idea, find the holes”, or “Remind me at 6 to call home”.")
    return "\n\n".join(said)
