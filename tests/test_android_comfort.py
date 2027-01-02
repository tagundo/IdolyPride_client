"""The stop of an unused server, and the size of the letters."""
from pathlib import Path
import re
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
JAVA = ROOT / "android-server/app/src/main/java/game/qualiarts/idolypride/localserver"
RES = ROOT / "android-server/app/src/main/res"


def _numbers(name, field):
    found = re.search(rf"int\[\] {field} = \{{([^}}]*)\}}", (JAVA / name).read_text())
    return [int(value) for value in found[1].split(",")]


def test_a_server_stops_only_after_the_chosen_time_without_any_use(tmp_path):
    javac, java = shutil.which("javac"), shutil.which("java")
    assert javac and java, "This contract requires the CI JDK"
    source = tmp_path / "game/qualiarts/idolypride/localserver"
    source.mkdir(parents=True)
    (source / "AutoStop.java").write_text((JAVA / "AutoStop.java").read_text())
    (source / "Harness.java").write_text(r"""
package game.qualiarts.idolypride.localserver;
public final class Harness {
    static void check(boolean good, String why) { if (!good) throw new AssertionError(why); }
    /** Asks every second from ``from`` up to ``to`` and returns the second of the first stop, or -1. */
    static long first(AutoStop stop, int minutes, long from, long to, long requests) {
        for (long second = from; second <= to; second++) if (stop.due(minutes, second * 1000, false, requests)) return second;
        return -1;
    }
    public static void main(String[] args) {
        check(first(new AutoStop(0), 0, 1, 90_000, 0) == -1, "off must never stop");
        check(first(new AutoStop(0), 5, 1, 900, 0) == 300, "five minutes");
        AutoStop seen = new AutoStop(0);
        first(seen, 5, 1, 200, 0); check(!seen.due(5, 201_000, true, 0), "a visible app is used");
        check(first(seen, 5, 202, 900, 0) == 501, "counts from the last use");
        AutoStop asked = new AutoStop(0);
        first(asked, 5, 1, 200, 7); check(first(asked, 5, 201, 900, 8) == 501, "a request of the game counts");
        AutoStop later = new AutoStop(0);
        check(first(later, 0, 1, 7200, 0) == -1 && first(later, 5, 7201, 9000, 0) == 7500, "switching it on starts the time");
        AutoStop slept = new AutoStop(0);
        first(slept, 30, 1, 10, 0);
        check(!slept.due(30, 7_200_000, false, 0), "the one who wakes the device gets a minute");
        check(first(slept, 30, 7201, 9000, 0) == 7260, "and then it stops");
        check(first(new AutoStop(0), 99_999, 1, 700_000, 0) == 604_800, "a week at most");
        System.out.println("PASS");
    }
}
""")
    built = subprocess.run([javac, "-d", str(tmp_path), *map(str, source.glob("*.java"))], capture_output=True, text=True, timeout=40)
    assert built.returncode == 0, built.stderr
    ran = subprocess.run([java, "-cp", str(tmp_path), "game.qualiarts.idolypride.localserver.Harness"], capture_output=True, text=True, timeout=20)
    assert ran.returncode == 0 and ran.stdout.strip() == "PASS", ran.stderr


def test_every_choice_has_its_text_in_every_language():
    choices = {"auto_stop_options": _numbers("AutoStop.java", "CHOICES"), "text_size_options": _numbers("TextSize.java", "CHOICES")}
    for folder in ("values", "values-ko", "values-en", "values-ja"):
        text = (RES / folder / "strings.xml").read_text()
        for name, values in choices.items():
            items = re.findall("<item>(.*?)</item>", re.search(rf'<string-array name="{name}">(.*?)</string-array>', text, re.S)[1])
            assert len(items) == len(values), (folder, name)
            for value, item in zip(values, items):
                number = re.search(r"\d+", item)
                if name == "text_size_options":
                    assert number is None and value == 100 or int(number[0]) == value
                else:
                    assert number is None and value == 0 or int(number[0]) in (value, value / 60)


def test_both_apps_offer_the_same_letter_sizes_to_the_menu_and_the_editor():
    sizes = _numbers("TextSize.java", "CHOICES")
    page = (ROOT / "ios-unified/web/index.html").read_text()
    offered = re.search(r'<select id="text-size">(.*?)</select>', page, re.S)[1]
    assert [int(value) for value in re.findall(r'value="(\d+)"', offered)] == sizes
    listed = ", ".join(map(str, sizes))
    assert f"const TEXT_SIZES = [{listed}];" in (ROOT / "ios-unified/web/app.js").read_text()
    native = (ROOT / "ios-unified/native/IdolyMods.m").read_text()
    assert "@[" + ", ".join(f"@{size}" for size in sizes) + "]" in native and "&size=%ld" in native
    assert "setTextZoom(TextSize.percent(this))" in (JAVA / "ModEditorActivity.java").read_text()
    assert 'params.get("size")' in (ROOT / "mod-editor/editor.js").read_text()
    for activity in ("MainActivity.java", "ModEditorActivity.java"):
        assert "attachBaseContext(TextSize.apply(base))" in (JAVA / activity).read_text()
