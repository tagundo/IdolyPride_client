#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Put the editor page (mod-editor/) into one Python module, which both apps already carry.

Run it after every change of the page. A test compares the module with the page.
"""
import base64
from pathlib import Path
import sys
import textwrap
import zlib

ROOT = Path(__file__).resolve().parents[1]
SOURCE, TARGET = ROOT / "mod-editor", ROOT / "src/idoly_local/mod_editor_page.py"
HEAD = '''# SPDX-License-Identifier: AGPL-3.0-or-later
"""Generated from mod-editor/ by tools/build_mod_editor.py; do not edit."""
import base64
from functools import lru_cache
import zlib


@lru_cache(1)
def page():
    """The files of the editor page by name."""
    raw, files = zlib.decompress(base64.b85decode("".join(_PACKED.split()))), {}
    for name, size in _FILES:
        files[name], raw = raw[:size], raw[size:]
    return files


'''


def build():
    files = [(path.name, path.read_bytes()) for path in sorted(SOURCE.iterdir()) if path.suffix in (".html", ".js", ".css")]
    packed = base64.b85encode(zlib.compress(b"".join(raw for _, raw in files), 9)).decode("ascii")
    index = "".join(f'    ("{name}", {len(raw)}),\n' for name, raw in files)
    return HEAD + "_FILES = (\n" + index + ')\n_PACKED = """\n' + "\n".join(textwrap.wrap(packed, 118)) + '\n"""\n'


if __name__ == "__main__":
    text = build()
    if "--check" in sys.argv:
        sys.exit(0 if TARGET.read_text(encoding="utf-8") == text else "Run tools/build_mod_editor.py")
    TARGET.write_text(text, encoding="utf-8")
