# SPDX-License-Identifier: AGPL-3.0-or-later
"""The shared bridge as the iPhone build compiles it.

That build has no system headers and declares what it needs itself, so a name that every other
compiler knows may be missing there. The app itself is built on a Mac, and only for a release.
"""
import os
from pathlib import Path
import re
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
CLANG = next((path for path in (shutil.which(name) for name in ("clang++", "clang++-18", "clang++-17", "clang++-16")) if path), None)


@pytest.mark.skipif(CLANG is None and not os.environ.get("CI"), reason="needs clang")
def test_the_bridge_compiles_for_the_iphone():
    assert CLANG, "The checks need clang for the iPhone build"
    recipe = (ROOT / "client-presentation/ios/build_native.py").read_text("utf-8")
    first = recipe[recipe.index("commands=[") : recipe.index("'-I',str(header.parent)")]
    flags = re.findall(r"'([^']+)'", first)
    assert flags[:2] == ["-target", "arm64-apple-ios13.0"] and "-DIDOLY_DARWIN_BRIDGE=1" in flags and "-Werror" in flags
    done = subprocess.run([CLANG, *flags, "-I", ROOT / "client-presentation/ios", "-fsyntax-only", ROOT / "client-presentation/native/bridge.cpp"],
                          capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stderr[-3000:]
