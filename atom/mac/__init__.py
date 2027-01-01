"""Builds the Atom app on the owner's own Mac, so there is nothing to download and nothing to trust but this code."""

import plistlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).parent
MICROPHONE = "Atom listens only while you talk to it. Your speech is turned into text on this Mac."


class InstallError(Exception):
    pass


def info(command: list[str], version: str) -> dict:
    return {
        "CFBundleName": "Atom", "CFBundleDisplayName": "Atom", "CFBundleExecutable": "Atom",
        "CFBundleIdentifier": "io.github.nayimalikhan.atom", "CFBundlePackageType": "APPL", "CFBundleIconFile": "Atom",
        "CFBundleShortVersionString": version, "CFBundleVersion": version, "LSMinimumSystemVersion": "13.0",
        "NSHighResolutionCapable": True, "NSMicrophoneUsageDescription": MICROPHONE,
        "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True}, "AtomCommand": command,
    }


def install(version: str, apps: Path | None = None) -> Path:
    if sys.platform != "darwin":
        raise InstallError("The Atom app is only for Macs.")
    if subprocess.run(["xcode-select", "-p"], capture_output=True, check=False).returncode:
        raise InstallError("This needs Apple's command line tools. Run: xcode-select --install")
    apps = apps or Path.home() / "Applications"
    apps.mkdir(exist_ok=True)
    target = apps / "Atom.app"
    with tempfile.TemporaryDirectory(dir=apps, prefix=".atom-") as temp:
        new = Path(temp) / "Atom.app"
        (new / "Contents/MacOS").mkdir(parents=True)
        (new / "Contents/Resources").mkdir()
        shutil.copy(HERE / "Atom.icns", new / "Contents/Resources/Atom.icns")
        command = [sys.executable, "-m", "atom", "--serve"]
        (new / "Contents/Info.plist").write_bytes(plistlib.dumps(info(command, version)))
        for step in (["xcrun", "swiftc", "-O", str(HERE / "Atom.swift"), "-o", str(new / "Contents/MacOS/Atom")],
                     ["codesign", "--force", "--sign", "-", str(new)]):
            result = subprocess.run(step, check=False, capture_output=True, text=True)
            if result.returncode:
                raise InstallError(f"The Mac couldn't build the app.\n{result.stderr[-2000:]}")
        if target.exists():
            target.rename(Path(temp) / "old.app")
        new.rename(target)
    return target
