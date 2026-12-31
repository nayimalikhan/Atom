"""What Atom is using now: memory and processor on this Mac, and tokens and credit with paid AI.

Other apps are only named and measured, never looked into, and the list never goes to any AI.

One look at the Mac's own process list, taken only while the figures are on screen and at most every few seconds.
"""

import ctypes
import os
import re
import subprocess
import sys
import time

# Apps that hold the AI on this Mac. Its model is most of the memory.
LOCAL_AI = ("lm studio", ".lmstudio", "llmster", "ollama", "llama-server", "mlx_lm")
GB = 1024**3
KINDS = {  # the first that fits wins
    "AI apps": "claude|chatgpt|perplexity|gemini|copilot|jan|magnitude|msty",
    "Browsers": "safari|chrome|chromium|arc|dia|firefox|brave|edge|opera|vivaldi|comet|atlas|orion|zen|duckduckgo",
    "Messages and calls": "whatsapp|telegram|slack|discord|messages|signal|zoom|teams|facetime|phone|messenger|skype|webex|meet",
    "Building": "code|xcode|cursor|windsurf|zed|terminal|iterm2?|warp|ghostty|docker|orbstack|simulator|android|github|figma|postman|python|node|studio code",
    "Photo, video and music": "photos|photoshop|lightroom|premiere|illustrator|after effects|final cut|capcut|davinci|resolve|canva|obs|vlc|iina|quicktime|"
                              "spotify|music|tv|podcasts|imovie|logic|garageband",
    "Work and notes": "word|excel|powerpoint|outlook|onenote|onedrive|pages|numbers|keynote|notion|obsidian|mail|spark|calendar|fantastical|notes|reminders|"
                      "preview|acrobat|drive|dropbox|books|freeform|todoist|things|evernote|raycast|1password",
}


def footprint(pid: int) -> int | None:
    """What the Mac itself counts as this process's memory. The plain figure misses the model's share on the graphics chip."""
    found = (ctypes.c_uint64 * 32)()  # rusage_info_v0: a 16 byte id, then numbers. The eighth is the footprint.
    if ctypes.CDLL(None).proc_pid_rusage(pid, 0, ctypes.byref(found)) != 0:
        return None
    return found[9]


def owner(pid: int) -> int | None:
    """The app a process works for. macOS starts a window's web page on its own, outside the app's family."""
    try:
        return ctypes.CDLL(None).responsibility_get_pid_responsible_for_pid(pid)
    except AttributeError:
        return None


def as_the_mac_counts(rows: list[dict]) -> list[dict]:
    """Better figures for the few processes that matter."""
    if sys.platform != "darwin":
        return rows
    by_id = {r["pid"]: r["command"] for r in rows}
    for r in rows:
        if "com.apple.WebKit" in r["command"]:
            r["parent"] = owner(r["pid"]) or r["parent"]
        if not app(r["command"]):  # a helper with no app of its own counts with the app it works for
            r["app"] = app(by_id.get(owner(r["pid"]), ""))
    return rows


def app(command: str) -> str:
    """The name of the app a process belongs to, or nothing for a part of macOS."""
    found = re.search(r"/([^/]+)\.app(?:/|$)", command)
    return "" if not found or command.startswith("/System/Library/") else found[1]


def kind(name: str) -> str:
    return next((k for k, words in KINDS.items() if re.search(rf"\b(?:{words})\b", name, re.IGNORECASE)), "Other apps")


def room(counts: str, extra: str) -> dict | None:
    """What `vm_stat` and `sysctl` say: memory nothing is using, what is parked on disk, and whether the Mac feels short.

    Files kept ready are not called free, because the AI's own model is one of them while it is loaded.
    """
    size, pages = re.search(r"page size of (\d+)", counts), dict(re.findall(r'^"?([^":\n]+)"?:\s+(\d+)', counts, re.MULTILINE))
    parked, level = re.search(r"used = ([\d.]+)M", extra), re.search(r"^(\d+)\s*$", extra, re.MULTILINE)
    try:
        free = sum(int(pages[f"Pages {name}"]) for name in ("free", "speculative", "purgeable")) * int(size[1])
    except (KeyError, TypeError):
        return None
    return {"free": free, "parked_gb": round(float(parked[1]) / 1024, 1) if parked else 0.0, "short": bool(level) and int(level[1]) > 1}


def whole_mac(rows: list[dict], known: dict, seen: dict, total: int) -> dict:
    """Everything else on the Mac, in groups. What no app owns is macOS itself."""
    groups: dict[str, dict[str, int]] = {}
    for r in rows:
        if r["pid"] not in known["pids"] and (name := app(r["command"]) or r.get("app")):
            mine = groups.setdefault(kind(name), {})
            mine[name] = mine.get(name, 0) + r["bytes"]
    others = [{"kind": k, "gb": round(sum(apps.values()) / GB, 2), "apps": sorted(apps, key=apps.get, reverse=True)[:3]} for k, apps in groups.items()]
    others.sort(key=lambda g: (g["kind"] == "Other apps", -g["gb"]))
    counted = known["atom_gb"] + known["local_gb"] + sum(g["gb"] for g in others)
    taken = (total - seen["free"]) / GB
    # The Mac squeezes memory that apps aren't using, or parks it on disk, so apps can add up to more than what is taken.
    return {"free_gb": round(seen["free"] / GB, 2), "parked_gb": seen["parked_gb"], "short": seen["short"], "others": [g for g in others if g["gb"] >= 0.05],
            "macos_gb": round(max(0, taken - counted), 2), "squeezed_gb": round(max(0, counted - taken), 2)}


def processes(listing: str) -> list[dict]:
    """Lines of `ps`: process, parent, memory in KB, processor, command."""
    found = []
    for line in listing.splitlines():
        parts = line.split(None, 4)
        if len(parts) == 5 and parts[0].isdigit():
            found.append({"pid": int(parts[0]), "parent": int(parts[1]), "bytes": int(parts[2]) * 1024,
                          "cpu": float(parts[3].replace(",", ".")), "command": parts[4]})
    return found


def sort_out(rows: list[dict], me: int) -> dict:
    """Split the list into Atom, with the app that opened it and anything it started, and the AI on this Mac."""
    by_id = {r["pid"]: r for r in rows}
    ours = {me}
    parent = by_id.get(by_id.get(me, {}).get("parent"))
    if parent and "Atom.app" in parent["command"]:
        ours.add(parent["pid"])
    local = {r["pid"] for r in rows if r["pid"] not in ours and any(name in r["command"].lower() for name in LOCAL_AI)}
    while more := {r["pid"] for r in rows if r["parent"] in ours and r["pid"] not in ours | local and r["command"] != "ps"}:
        ours |= more

    def total(ids, what):
        return sum(by_id[i][what] for i in ids if i in by_id)

    if sys.platform == "darwin":
        for r in rows:
            if r["pid"] in ours | local or app(r["command"]) or r.get("app"):
                r["bytes"] = footprint(r["pid"]) or r["bytes"]

    cores = os.cpu_count() or 1
    return {"atom_gb": round(total(ours, "bytes") / GB, 2), "local_gb": round(total(local, "bytes") / GB, 2),
            "atom_cpu": round(total(ours, "cpu") / cores, 1), "local_cpu": round(total(local, "cpu") / cores, 1),
            "pids": ours | local}


def run(*command: str) -> str:
    return subprocess.run(command, capture_output=True, text=True, timeout=5, check=True).stdout


class Usage:
    def __init__(self, spending):
        self.spending, self.last, self.at = spending, {}, 0.0

    def look(self) -> dict:
        """Slow enough to belong on another thread, and repeated at most every 4 seconds."""
        if time.monotonic() - self.at > 4 or not self.last:
            total = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
            try:
                listing = run("ps", "-axo", "pid=,ppid=,rss=,pcpu=,comm=")
                rows = as_the_mac_counts(processes(listing))
                known = sort_out(rows, os.getpid())
                if sys.platform == "darwin" and (seen := room(run("vm_stat"), run("sysctl", "-n", "vm.swapusage", "kern.memorystatus_vm_pressure_level"))):
                    known |= whole_mac(rows, known, seen, total)
                self.last = {k: v for k, v in known.items() if k != "pids"}
            except (OSError, subprocess.SubprocessError, ValueError):
                self.last = {}
            self.at = time.monotonic()
        mac = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / GB
        return {**self.last, "mac_gb": round(mac), "claude": self.spending.used()}
