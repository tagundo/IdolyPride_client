"""The Save UI fixture must compile with the production Java it is built from.

Its workflow runs only after a merge. From 23 November 2026 it failed there on every run, because
UnifiedMP4Export used a class that the fixture did not have.
"""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import build_android_mp4_save_qa as fixture

PRODUCTION = ROOT / fixture.PRODUCTION
OWN = ROOT / fixture.BASE / "src"
STRINGS = [ROOT / name for name in fixture.PRODUCTION_RES] + [ROOT / fixture.BASE / "res/values/strings.xml"]


def code(path):
    """The source without comments and text."""
    return re.sub(r'/\*.*?\*/|//[^\n]*|"(?:\\.|[^"\\\n])*"', " ", path.read_text(), flags=re.S)


def compiled():
    return [PRODUCTION / name for name in fixture.PRODUCTION_JAVA] + sorted(OWN.rglob("*.java"))


def missing(production, own):
    """Classes and static methods of the app that these files use and the fixture lacks."""
    known = {path.stem for path in PRODUCTION.rglob("*.java")}
    present = {path.stem: path for path in [*production, *own]}
    result = set()
    for path in production:
        text = code(path)
        result |= (known & set(re.findall(r"\b[A-Z]\w*\b", text))) - set(present)
        for stand_in in own:
            for method in re.findall(rf"\b{stand_in.stem}\.([a-z]\w*)\s*\(", text):
                if not re.search(rf"\bstatic\b[^;{{(]*\b{method}\s*\(", code(stand_in)):
                    result.add(f"{stand_in.stem}.{method}")
    return result


def test_the_fixture_has_every_class_and_method_the_production_java_uses():
    production, own = compiled()[:len(fixture.PRODUCTION_JAVA)], sorted(OWN.rglob("*.java"))
    assert missing(production, own) == set()
    without_service = [path for path in own if path.stem != "UnifiedMP4Service"]
    assert missing(production, without_service) == {"UnifiedMP4Service"}, "This check would not have seen the old failure"


def test_the_fixture_has_every_text_the_production_java_uses():
    used = {name for path in compiled() for name in re.findall(r"\bR\.string\.(\w+)", code(path))}
    present = {name for path in STRINGS for name in re.findall(r'<string name="(\w+)"', path.read_text())}
    assert used and used <= present


def test_turning_the_screen_does_not_recreate_the_fixture():
    """The export turns the screen itself; a new Activity would cancel it, which the game's never is."""
    activity = ET.parse(ROOT / fixture.MANIFEST).find("application/activity")
    changes = activity.get("{http://schemas.android.com/apk/res/android}configChanges", "").split("|")
    assert {"orientation", "screenSize", "smallestScreenSize", "screenLayout"} <= set(changes)


def test_the_fixture_compiles_against_the_real_android_api(tmp_path):
    javac = shutil.which("javac")
    android = Path(os.environ.get("ANDROID_HOME", "/nonexistent")) / "platforms/android-34/android.jar"
    if not javac or not android.is_file():
        pytest.skip("JDK and Android SDK platform 34 required")
    names = sorted({name for path in STRINGS for name in re.findall(r'<string name="(\w+)"', path.read_text())})
    resources = tmp_path / "R.java"
    resources.write_text(f"package {fixture.JAVA_PACKAGE}; final class R {{static class string {{"
                         + "".join(f"static final int {name}={index};" for index, name in enumerate(names, 1)) + "}}")
    result = subprocess.run([javac, "-J-Xmx256m", "--release", "17", "-encoding", "UTF-8", "-cp", str(android),
                             "-d", str(tmp_path / "classes"), str(resources), *map(str, compiled())],
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
