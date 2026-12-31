# Atom

A personal AI assistant that runs on your own Mac. You give it an objective. It plans, acts within rules you set, and checks the result before it says "done".

**Status: early.** The design is still being finished while the core is built alongside it. Today Atom can chat in a private window, listen when you press Talk, read out the start of its replies, make a short plan, and work with text files in one folder. It has had a short trial on one Mac, not yet everyday use. It has no email, calendar or phone app yet.

## How it works

- **You only talk to Atom.** One coordinator takes each request, picks an AI, and carries the work through. Activity shows which AI did what.
- **Speech stays on the Mac.** A small model turns your words into text, and the Mac's own voices read replies. Sound is never saved or sent.
- **More than one brain.** A model on the Mac handles private work. Claude leads when you turn it on. Others can be added without changing the rest.
- **A permission gate that AI cannot change.** It is ordinary code, outside any AI. Each kind of action goes ahead, waits for a yes, or is never allowed.
- **Checked results.** After every change, Atom looks at the real file. If an AI claims work it didn't do, Atom sends it back, then says so.
- **A monthly spending limit.** The most a request could cost is set aside before it is sent. Claude stays off until you choose a limit.
- **One stop switch.** It halts all work, and stays on after a restart until you turn it off.

| Action | Starting rule |
| --- | --- |
| Read files in the Atom folder | Goes ahead |
| Save a new file | Goes ahead, then tells you |
| Replace a file | Asks first |
| Delete a file | Asks first, and needs the words "Yes, I confirm". A copy is kept. |
| Payments, banking, passwords, security settings | Never |

## Try it on a Mac

1. Have a local AI running: [Ollama](https://ollama.com) with a model, or [LM Studio](https://lmstudio.ai) (Atom starts its server when needed).
2. Install [uv](https://docs.astral.sh/uv/), then run these in Terminal:

   ```
   uv tool install https://github.com/nayimalikhan/Atom/archive/refs/heads/main.zip
   atom
   ```

Atom opens in your browser at an address only that Mac can reach. To use Claude as well, open Settings and add a [Claude API key](https://platform.claude.com) and a monthly limit in US dollars. Claude API use is billed by Anthropic, separately from a Claude subscription. The key is kept in the Mac's Keychain.

To remove it, run `uv tool uninstall atom-assistant`. Your files stay in `~/Atom`, and the conversation and settings in `~/Library/Application Support/Atom`.

## Known limits

- The check for private text uses fixed patterns (ID numbers, medical, tax and bank words). It will miss things. Tick "Keep this on my Mac" for anything sensitive.
- Prices in `atom/defaults.toml` are fixed figures before tax, so the monthly total is an estimate. A prepaid balance with auto-reload off is the firm limit.
- The check for claimed work looks for common English phrases, so it can miss some.
- Talk understands English only and needs a one-time 480 MB download.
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
| `atom/brains.py` | The local AI and Claude |
| `atom/ears.py` | Speech to text |
| `atom/privacy.py`, `atom/spending.py` | What stays on the Mac, and the monthly limit |
| `atom/store.py` | The SQLite file |
| `atom/app.py`, `atom/page/` | The private window |
| `atom/defaults.toml` | Starting rules, models and prices |

## Credits

Speech to text uses NVIDIA's [Parakeet TDT 0.6B v2](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2) (CC BY 4.0), run by [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) (Apache 2.0).
