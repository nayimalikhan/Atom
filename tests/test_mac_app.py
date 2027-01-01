"""The Mac app: how it starts Atom and stops it, tried with the real command on any computer."""

import json
import plistlib
import subprocess
import sys
import urllib.request

import pytest

from atom.mac import HERE, InstallError, info, install


def test_the_app_can_start_atom_and_atom_leaves_with_it(tmp_path):
    (tmp_path / "settings.json").write_text(json.dumps({"files": {"folder": str(tmp_path / "Atom")}}))
    run = ("import keyring; from keyring.backends.null import Keyring; keyring.set_keyring(Keyring()); "  # never the real Keychain
           "import atom.app as a; a.PORT = 8791; a.main()")
    atom = subprocess.Popen([sys.executable, "-c", run, "--serve"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            env={"ATOM_DATA": str(tmp_path), "PATH": "/usr/bin:/bin"}, text=True)
    try:
        address = atom.stdout.readline().strip()
        assert address.startswith("http://127.0.0.1:8791/?t=")
        second = subprocess.run(atom.args, check=False, capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL,
                                env={"ATOM_DATA": str(tmp_path), "PATH": "/usr/bin:/bin"})
        assert second.stdout.strip() == address  # a second start joins the first
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen("http://127.0.0.1:8791/")
        atom.stdin.close()
        assert atom.wait(10) == 0
    finally:
        atom.kill()


def test_the_app_says_why_it_needs_the_microphone_and_has_an_icon():
    plist = plistlib.loads(plistlib.dumps(info(["/x/python", "-m", "atom", "--serve"], "1.0")))
    assert plist["NSMicrophoneUsageDescription"] and plist["AtomCommand"][-1] == "--serve"
    icon = (HERE / "Atom.icns").read_bytes()
    assert icon[:4] == b"icns" and int.from_bytes(icon[4:8]) == len(icon)


@pytest.mark.skipif(sys.platform == "darwin", reason="would build a real app")
def test_installing_elsewhere_explains():
    with pytest.raises(InstallError, match="only for Macs"):
        install("1.0")
