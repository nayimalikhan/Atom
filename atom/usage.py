"""What Atom is using now: memory and processor on this Mac, and tokens and credit with paid AI.

One look at the Mac's own process list, taken only while the figures are on screen and at most every few seconds.
"""

import ctypes
import os
import subprocess
import sys
import time

# Apps that hold the AI on this Mac. Its model is most of the memory.
LOCAL_AI = ("lm studio", ".lmstudio", "llmster", "ollama", "llama-server", "mlx_lm")
GB = 1024**3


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
    for r in rows:
        if "com.apple.WebKit" in r["command"]:
            r["parent"] = owner(r["pid"]) or r["parent"]
    return rows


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
        for i in (ours | local) & by_id.keys():
            by_id[i]["bytes"] = footprint(i) or by_id[i]["bytes"]

    cores = os.cpu_count() or 1
    return {"atom_gb": round(total(ours, "bytes") / GB, 2), "local_gb": round(total(local, "bytes") / GB, 2),
            "atom_cpu": round(total(ours, "cpu") / cores, 1), "local_cpu": round(total(local, "cpu") / cores, 1)}


class Usage:
    def __init__(self, spending):
        self.spending, self.last, self.at = spending, {}, 0.0

    def look(self) -> dict:
        """Slow enough to belong on another thread, and repeated at most every 4 seconds."""
        if time.monotonic() - self.at > 4 or not self.last:
            try:
                listing = subprocess.run(["ps", "-axo", "pid=,ppid=,rss=,pcpu=,comm="], capture_output=True, text=True,
                                         timeout=5, check=True).stdout
                self.last = sort_out(as_the_mac_counts(processes(listing)), os.getpid())
            except (OSError, subprocess.SubprocessError, ValueError):
                self.last = {}
            self.at = time.monotonic()
        mac = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / GB
        return {**self.last, "mac_gb": round(mac), "claude": self.spending.used()}
