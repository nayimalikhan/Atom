# Atom

A personal AI assistant that runs on your own Mac. You give it an objective. It plans, acts within rules you set, and checks the result before it says "done".

**Status: early.** The design is still being finished while the core is built alongside it. Today Atom is a Mac app that you type or talk to. It makes short plans, works with text files in one folder, remembers what you tell it and keeps your open list. Gmail, Google Calendar, YouTube, n8n and Telegram are built and tested against stand-in services, but have not run with real accounts yet. The core has had a short trial on one Mac, not everyday use.

## How it works

- **You only talk to Atom.** One coordinator takes each request, picks an AI, and carries the work through. A small line under each reply shows which AI did the work.
- **Three ways in.** Type, call or record. On a call you just talk: Atom notices when you stop, answers out loud and listens again. Recording puts your words in the box, to check before you send them.
- **Memory is a map.** The AI on your Mac sorts what you tell it into people, projects and other topics around you, and links what belongs together. Every topic and link comes from a note you can read, correct or delete.
- **It keeps only what it is sure of.** The AI on your Mac reads each line three ways: what it says, whether it lasts, and whether it is meant literally. Only if all agree, and code finds no doubt in the wording, does it become a memory, with its conditions ("when mine is in repair"). Anything less clear is a maybe: faint on the map, never used in an answer, and gone after 60 days. It becomes a memory when you say it again on another day, or say yes. Jokes, moods and other people's words are left out, and "until Friday" ends on Friday. The AI is never asked how confident it is.
- **It keeps your place.** Ask "Where was I?", or "Where was I with the garden plan?". Code answers from Atom's own record: where you left off, what is undecided and what is open. The AI on the Mac only adds a small next step.
- **It picks up the thread.** Half an hour after a real discussion ends, the AI on your Mac makes a page of it: the problem, the options, what you ruled out and why, the limits and what is still open. Every entry is a line that was really said. When you come back to it, Atom says in two sentences where it stopped. If your message already settles it, Atom just carries on. "Forget the talk about the garden plan" drops the page.
- **It looks back over the day.** In the evening, once you've gone quiet, the charger is in and there is memory to spare, the AI on your Mac compares what you said that day with what stood before. If two things can't both hold, its next question asks which one counts. It looks at consequences, never at motives, and leaves out health, family and money.
- **It keeps your promises.** Say "I'll send the files tomorrow" in passing and it goes on your list. Atom asks about it once, in time.
- **It keeps a decision diary.** What you decided and why, and three weeks later how it turned out. It also asks what would change your mind, and brings the decision up again once you say that has happened. It reminds you of that when you face something similar.
- **It learns how you like work done.** Ask for the same change, such as "shorter", in two pieces of work on different days, and Atom asks whether to do it from now on. The AI on the Mac also sees one version you turned down and one you liked from similar work.
- **It points out a pattern, rarely.** At most once a week, on the home screen, with the evidence: a doubt you came back to on three days, or something you called most important that has waited for weeks. Never about health, family or money.
- **It learns how you choose.** From what you decide, pick and turn down, the AI on your Mac works out things like "you pick the simple way". Code counts: a guess needs three choices that agree, and fades when you choose differently. Memory shows each guess apart from what you told Atom, with the choices behind it. Atom uses it only after you say it's right, and still tells you when that habit would hurt your goal. It never guesses about health, family, money, faith or politics, and skips private messages.
- **A question each time you open it.** At the side of the window, never as an interruption, about you: something the memory map doesn't know yet. Skip it, or switch it off in Settings. One you answered or skipped never comes back.
- **Speech stays on the Mac.** A small model turns your words into text, the AI on your Mac tidies slips and punctuation before you see them, and the Mac's own voices read replies. Code stops the tidying from changing names, numbers, dates or a "no". Sound is never saved or sent.
- **More than one brain.** A free model on the Mac handles small and private things. Two paid ones are optional. Claude works outwards: building, coding and getting things done. GPT works inwards: your own life, creative direction and research on the web. Ask for either by name, and if one can't answer, the other takes over.
- **They check each other.** When something is at stake, such as a message to someone, a plan or a choice, or the work is very long, the other AI gets only your request and the result, and gives at most four points. The one that did the work changes just those passages. If they still disagree, Atom asks you. Casual answers, calls and private work skip this.
- **They work things out together when you ask.** Say "discuss this with GPT and Claude". If a missing fact would change the answer, Atom first asks you one or two short questions and remembers what you say. Both then give a short view, say why the other's plan could fail, and go on only about where they differ. You can step in while they do. It stops when they agree, nothing new comes up or its own limit of $0.25 is near, and you get one recommendation, a next step and the cost.
- **A permission gate that AI cannot change.** It is ordinary code, outside any AI. Each kind of action goes ahead, waits for a yes, or is never allowed.
- **You see it before a cloud AI does.** Text that looks private stays on the Mac. If Claude or GPT needs it, a card shows the exact words, who gets them and why. A yes covers that one time and is logged. The one exception is sorting your memory notes and writing the summary of you: if Claude is connected, it reads those notes, private ones too, without a card each time. Notes about money or passwords never go, GPT gets none for this, and a switch in Settings turns it off.
- **No AI sees a password.** Passwords, keys and card numbers are blanked out before any AI, local or not, reads a file or an email.
- **Checked results.** After every change, Atom looks at the real file. If an AI claims work it didn't do, Atom sends it back, then says so.
- **A monthly spending limit.** The most a request could cost is set aside before it is sent. One limit covers Claude and GPT, and both stay off until you choose it.
- **It speaks up, but not often.** Reminders, a morning report, an evening summary and failure alerts are written by code, not AI. Alerts stop at ten a day and wait at night, unless it is an emergency.
- **A night shift.** Give Atom a big writing or thinking job before bed. A cloud AI plans it, the free AI on your Mac does most of the steps, and the cloud AI helps with the hard ones and gives feedback at the end. In the morning there is one new file and a list of what to check. The moon button opens Night Shift, its own screen: give it jobs, change the plan, start, pause or cancel, read the result, and ask for a change to any part. It hasn't had a full night with the real AI on a Mac yet.
- **Backups that are tried out.** Each night an encrypted copy goes to a drive you choose, and Atom opens it again to check it.
- **One stop switch.** It halts all work, and stays on after a restart until you turn it off.

| Action | Starting rule |
| --- | --- |
| Read files in the Atom folder | Goes ahead |
| Save a new file | Goes ahead, then tells you |
| Replace a file | Asks first |
| Delete a file | Asks first, and needs the words "Yes, I confirm". A copy is kept. |
| Remember a fact, add to your list | Goes ahead, then tells you |
| Read email, calendar, chosen Drive folders, YouTube and n8n | Goes ahead |
| Open email or Drive files about money, passwords or sign-in codes | Never |
| Send an email, invite, move or answer an event | Asks first |
| Email someone new, cancel an event | Asks first, and needs "Yes, I confirm" |
| Payments, banking, passwords, security settings | Never |

## Try it on a Mac

1. Have a local AI running: [Ollama](https://ollama.com) with a model, or [LM Studio](https://lmstudio.ai) (Atom starts its server when needed).
2. Install [uv](https://docs.astral.sh/uv/), then run these in Terminal:

   ```
   uv tool install https://github.com/nayimalikhan/Atom/archive/refs/heads/main.zip
   atom --install-app
   ```

This puts Atom in the Applications folder inside your home folder. It needs Apple's free command line tools. Without them, run `atom` to use it in your browser. Either way, only that Mac can reach it until you pair a tablet. Control-Option-Space shows and hides the app.

To use Claude as well, open Settings and add a [Claude API key](https://platform.claude.com) and a monthly limit in US dollars. Claude API use is billed by Anthropic, separately from a Claude subscription.

For GPT, add an [OpenAI API key](https://platform.openai.com) in the same place. It is billed by OpenAI, separately from a ChatGPT plan. Both keys are kept in the Mac's Keychain.

Connections, memory, reports and backups are in Settings and behind the bookmark button. To bring back a backup, quit Atom and run `atom --restore` with the file.

To remove it, run `uv tool uninstall atom-assistant`. Your files stay in `~/Atom`, and the conversation and settings in `~/Library/Application Support/Atom`.

## Connect email and n8n, for reading only

- **Google.** In Settings, Google, open Google's setup page while signed in to the account Atom should read. Create the desktop app there, download the JSON file, choose it in Atom, say whether the account is Personal or Business, tick what Atom may read besides Gmail, and sign in. Email, events and files then show which account they belong to. Do this once for each Google account. Atom asks Google only for reading, so Google refuses anything else.
- **Drive.** Google's reading permission covers all of Drive. Atom looks only in the folders you add by link in Settings, and there it leaves files about money, passwords or identity papers closed. It reads Docs, Sheets, Slides and plain text.
- **n8n.** Make an API key with only `workflow:list`, `execution:list` and `execution:read`, and paste it in Settings, n8n.

Email then has its own screen: what seems to need you, what Atom isn't sure about, and the rest. The home screen keeps one line about it. Only the AI on your Mac helps sort it. Atom also guesses what you will do with each email, and checks itself two days later. It keeps no words from your email for this, only who sent it and why it might matter.

**It learns from your taps.** Say "Right" or "Wrong" on an email, and "Needed me" on one it set aside. Atom also groups the mail of each sender, such as its offers and its delivery updates, and asks at most four small questions a day. Each shows what a yes would have done to last week's email. "This needed me" counts at once for similar email. A group is set aside only after your yes, and an email in it that says something failed, is changing or needs you should still come up. Every tap can be undone, and Gmail itself never changes.

## Use it on an Android tablet

The app in `android/` shows Atom's own window from the Mac, over your own Wi-Fi. The Mac does all the work and has to be awake. It needs Android 10 or later.

1. On the Mac, open Settings, then Tablet, and press "Turn on and pair". If macOS asks, allow incoming connections.
2. Open Atom on the tablet and type the code. It works once, for five minutes.

Tablet access is off until you do this, and "Turn off" closes it again. The link is encrypted, and the tablet accepts only your Mac's certificate. A paired tablet can talk, approve and stop things under the same rules. It can't see or change keys, connections or settings. Remove a tablet in the same place if you lose it.

To build it, install the Android SDK and run `./gradlew assembleRelease` in `android/`, then sign the file with your own key. It uses no libraries, so it is about 50 KB.

## Known limits

- The check for private text uses fixed patterns (ID numbers, and medical, tax and money words). It will miss things. Tick "Keep on this Mac" for anything sensitive.
- Email sorting reads the last 7 days of the inbox, at most 50 emails in each mailbox. Email about money or signing in is spotted by fixed words, so some will slip through and some harmless ones stay closed.
- If you ask about your email while Claude or GPT is helping, they may see the emails that don't look private. Tick "Keep on this Mac" to prevent that.
- Atom turns away an n8n key that can also read tags, a sign that it can do everything. It can't see every permission a key has.
- Prices in `atom/defaults.toml` are fixed figures before tax, so the monthly total is an estimate. A prepaid balance with auto-reload off is the firm limit.
- While GPT searches the web, it can't use your connected accounts or your saved memories, but it does see the message and the recent chat.
- Promises and decisions are found by common English wording, then checked by the AI on the Mac. It will miss some, and may list one you didn't mean. You can change or remove any of them.
- The check for claimed work looks for common English phrases, so it can miss some.
- Anyone holding your unlocked tablet can use Atom, as with your unlocked Mac. Important actions still ask, but don't check who is there.
- The tablet rings for your reminders by itself, also while the app is closed or the Mac sleeps. It knows the ones from the last time the app was open, and forgets them if the tablet restarts. Other alerts come through Telegram.
- The night shift works from your files and what you told it. It can't browse. It runs only while the Mac is plugged in with the lid open, and steps aside when you use Atom.
- Talk understands English only and needs a one-time 480 MB download.
- Telegram messages pass through Telegram's servers. Atom sends only a "look on your Mac" for anything that looks private.
- Conversations are stored on the Mac unencrypted, readable by your user account. Turn on FileVault.

## For developers

```
uv sync
uv run pytest
uv run ruff check .
```

| File | What it holds |
| --- | --- |
| `atom/gate.py` | The permission gate |
| `atom/tools.py` | What Atom can do, and how each result is checked |
| `atom/coordinator.py` | One request from start to finish, and Atom's personality |
| `atom/brains.py` | The local AI, Claude and GPT |
| `atom/discuss.py` | How they work something out together |
| `atom/review.py` | How Claude and GPT check each other |
| `atom/truth.py` | Compares what an AI says with what really happened |
| `atom/memory.py` | Memories and the open list |
| `atom/learn.py`, `atom/sure.py` | Learning from what you say, and how sure Atom is |
| `atom/map.py` | How memories belong together |
| `atom/recall.py` | "Where was I?" |
| `atom/pages.py` | Pages for discussions, and picking up the thread |
| `atom/lookback.py` | The daily look back |
| `atom/notice.py`, `atom/promises.py`, `atom/decisions.py` | Promises and decisions made in passing |
| `atom/ways.py` | How you like work done, and a pattern now and then |
| `atom/traits.py` | How you choose, as guesses with the choices behind them |
| `atom/question.py` | The question at the side, each time Atom is opened |
| `atom/times.py` | Reads "tomorrow" or "by Friday at 5" |
| `atom/plan.py` | Plans by the AI on this Mac |
| `atom/night.py` | The night shift |
| `atom/links/` | Google, YouTube and n8n |
| `atom/inbox.py` | Which email needs you, and how well Atom guesses |
| `atom/teach.py`, `atom/feedback.py`, `atom/senders.py` | What your taps teach Atom, and who an email is really from |
| `atom/phone.py`, `atom/watch.py` | Telegram, and what Atom does without being asked |
| `atom/backup.py` | Backups |
| `atom/tablet.py` | The door for a paired tablet |
| `android/` | The tablet app |
| `atom/mac/` | The Mac app |
| `atom/ears.py` | Speech to text |
| `atom/tidy.py` | Cleans up spoken words, on the Mac |
| `atom/privacy.py`, `atom/spending.py` | What stays on the Mac, and the monthly limit |
| `atom/store.py` | The SQLite file |
| `atom/app.py`, `atom/page/` | The private window |
| `atom/defaults.toml` | Starting rules, models and prices |

## Credits

Speech to text uses NVIDIA's [Parakeet TDT 0.6B v2](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2) (CC BY 4.0), run by [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) (Apache 2.0).
