#!/usr/bin/env python3
"""Prove the three functions that ``octo_refresh.hpp`` calls in the original 6.1.1 clients.

Shares the options of ``audit_phone_subtitles.py``. Nothing is hooked, so neither platform gets a
row in its profile; the header keeps the pins of both and is compared here.
"""
from __future__ import annotations

import re

import audit_phone_subtitles as pins

need = pins.need
HEADER = pins.ROOT / "client-presentation/native/octo_refresh.hpp"
OWNER = "Octo.OctoManager"
METHODS = {
    "is_set_up": (OWNER, "get_IsSetupped", (), "bool(const MethodInfo*)"),
    "revision": (OWNER, "get_DbRevision", (), "int32_t(const MethodInfo*)"),
    "update": (OWNER, "StartDbUpdate", ("System.Action`1<Octo.DownloadError>", "System.Boolean"), "void(void*,bool,const MethodInfo*)"),
}
RETURNS = {"is_set_up": "System.Boolean", "revision": "System.Int32", "update": "System.Void"}
PIN = re.compile(r'inline constexpr Pin (\w+)\{"([^"]+)", (0x[0-9a-f]+)u,\s*\{([^}]+)\}\};')


def header_pins(text, platform):
    """The pins of one platform: the iOS ones stand before the ``#else``."""
    ios, android = text.split("#ifdef IDOLY_DARWIN_BRIDGE\ninline", 1)[1].split("#endif", 1)[0].split("#else")
    part = "inline" + ios if platform == "ios" else android
    return {name: (title, int(rva, 16), bytes(int(value, 16) for value in raw.split(",")).hex())
            for name, title, rva, raw in PIN.findall(part)}


def derive(original, platform):
    rows = {name: original.method(owner, method, len(types), types) for name, (owner, method, types, _) in METHODS.items()}
    need(all(row["return"] == RETURNS[name] for name, row in rows.items()), platform + "_return_differs")
    found = {name: (f"{OWNER}.{row['name']}", int(row["rva"], 16), row["prefix"]) for name, row in rows.items()}
    need(found == header_pins(HEADER.read_text(), platform), platform + "_pins_differ")
    return {}, {}


def main(argv=None):
    pins.run(__doc__, derive, argv, hooks=(), prefixes=("octo_refresh_",))


if __name__ == "__main__":
    main()
