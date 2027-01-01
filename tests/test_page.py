"""The parts of the page that decide something: when the owner has stopped talking, when a call is over, and what is read out."""

import json
import shutil
import subprocess

import pytest

from atom.app import PAGE

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs Node")


def js(names, code):
    """Runs page files without a page and gives back what `code` returns."""
    source = "".join((PAGE / name).read_text() for name in names)
    script = f"{source}\nconsole.log(JSON.stringify((() => {{{code}}})()));"
    return json.loads(subprocess.run(["node", "-"], input=script, check=True, capture_output=True, text=True).stdout)


SOUND = """
  const turns = new Turns(16000), heard = [];
  let t = 0;
  const play = (seconds, loud) => { for (let n = 0; n < seconds * 125; n++) {
    const said = turns.feed(Float32Array.from({ length: 128 }, (_, i) => loud * Math.sin((t++) * 0.3)));
    if (said) heard.push([Math.round(t / 1600) / 10, Math.round(said.length / 1600) / 10]); } };
"""


def test_atom_notices_when_the_owner_stops_talking():
    heard = js(["listen.js"], SOUND + """
      play(1, 0.002); play(1.5, 0.1); play(0.6, 0.002); play(1, 0.1); play(3, 0.002); play(1, 0.1); play(2, 0.002); return heard;""")
    assert len(heard) == 2  # a short pause doesn't cut a sentence in two
    at, length = heard[0]
    assert 5.1 <= at <= 5.4 and 4.2 <= length <= 4.8


@pytest.mark.parametrize("sound", ["play(20, 0.002);", "play(3, 0.002); play(0.08, 0.5); play(3, 0.002);", "play(1, 0.001); play(30, 0.02); play(2, 0.02);"])
def test_silence_a_click_and_a_fan_are_not_someone_talking(sound):
    assert len(js(["listen.js"], SOUND + sound + "return heard;")) <= (1 if "30" in sound else 0)


def test_a_call_ends_only_on_a_goodbye():
    source = (PAGE / "call.js").read_text()
    pattern = next(line for line in source.splitlines() if line.startswith("const GOODBYE"))
    say = ["Bye, Atom.", "Okay, thanks, bye.", "Hang up.", "Please end the call.", "That's all for now, thank you.", "Goodbye!",
           "Say goodbye to Sana for me.", "How do I end the call with the printer?", "Write a bye message.", "Thanks.", "Stop."]
    code = f"{pattern}\nreturn {json.dumps(say)}.map((t) => GOODBYE.test(t));"
    assert js([], code) == [True] * 6 + [False] * 5


def test_what_is_read_out_has_no_symbols():
    text = "## Plan\n| Day | Do |\n|---|---|\n| Mon | Edit |\n\n- **Render** [early](https://a.example/x_y)\n- [ ] Pay `now`, see https://b.example/c.\n```\ncode\n```\nDone."
    assert js(["words.js"], f"return aloud({json.dumps(text)}).split('\\n').map((l) => l.trim()).filter(Boolean);") == [
        "Plan", "There’s a table on the screen.", "Render early", "Pay now, see the link", "Done."]
