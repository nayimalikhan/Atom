"""Turning speech into text: the download is checked, and only the expected files are unpacked."""

import hashlib
import io
import tarfile

import httpx
import pytest

from atom.ears import FILES, FOLDER, Ears, EarsError


def package(names):
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w:bz2") as tar:
        for name in names:
            info = tarfile.TarInfo(name)
            info.size = 4
            tar.addfile(info, io.BytesIO(b"data"))
    return raw.getvalue()


def ears_for(tmp_path, data, sha=None):
    web = httpx.MockTransport(lambda request: httpx.Response(200, content=data))
    return Ears(tmp_path, sha=sha or hashlib.sha256(data).hexdigest(), transport=web)


def test_install_keeps_only_the_files_it_needs(tmp_path):
    ears = ears_for(tmp_path, package([f"{FOLDER}/{n}" for n in FILES] + ["../../evil", f"{FOLDER}/extra.py"]))
    assert not ears.ready
    seen = []
    ears.install(seen.append)
    assert ears.ready and seen[-1] == 100
    assert {p.name for p in tmp_path.rglob("*") if p.is_file()} == set(FILES)
    assert not (tmp_path.parent.parent / "evil").exists()


@pytest.mark.parametrize("sha, names", [("0" * 64, FILES), (None, FILES[:-1])])
def test_a_wrong_or_partial_download_is_thrown_away(tmp_path, sha, names):
    ears = ears_for(tmp_path, package([f"{FOLDER}/{n}" for n in names]), sha)
    with pytest.raises(EarsError):
        ears.install(lambda percent: None)
    assert not ears.ready and not [p for p in tmp_path.rglob("*") if p.is_file()]


def test_a_very_short_sound_is_not_sent_to_the_model(tmp_path):
    assert Ears(tmp_path).hear(b"\x00\x00" * 100) == ""
