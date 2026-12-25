"""The file lists of the resource service, with the files of songs that are newer than the payload.

A newer list differs from the installed one only by added entries and by its revision. Those
bytes are frozen in new_song_data, so the result is the newer list of the service itself, byte
for byte, and has one known digest. An installed list that is not the recorded one is left alone.
"""
from __future__ import annotations

import base64
import hashlib

from .new_song_data import CATALOGS


def newer_catalog_pin(platform, installed_sha256):
    """Revision and digest of the newer list that belongs to this installed list, or None."""
    entry = CATALOGS.get(platform)
    if entry is None or entry["installed_sha256"] != installed_sha256:
        return None
    return {"revision": entry["revision"], "manifest_sha256": entry["sha256"]}


def newer_catalog(platform, raw):
    """The newer list made from the installed bytes ``raw``, which its pin already identifies."""
    entry, parts, position = CATALOGS[platform], [], 0
    for offset, removed, text in entry["changes"]:
        parts += raw[position:offset], base64.b85decode(text)
        position = offset + removed
    result = b"".join((*parts, raw[position:]))
    if hashlib.sha256(result).hexdigest() != entry["sha256"]:
        raise ValueError("The newer game resource manifest is damaged")
    return result


def is_newer_catalog(platform, raw):
    return platform in CATALOGS and hashlib.sha256(raw).hexdigest() == CATALOGS[platform]["sha256"]
