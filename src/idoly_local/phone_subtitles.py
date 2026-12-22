"""Timed phone call subtitles for the game client, from the prepared text pack.

The whole catalog goes to the client as one small text document. The native
bridge checks it with the same rules before it replaces the previous one:

    IDOLY-PHONE-SUBTITLES 1 <revision> <clips> <lines>
    @<audio clip name>
    <milliseconds> <text, with line breaks as U+000B>

A line without text is a pause: it ends the previous line.
"""
from __future__ import annotations

import hashlib
import re

ROUTE = "/client/phone-subtitles"
MAX_BYTES = 1024 * 1024
MAX_CLIPS, MAX_LINES, MAX_TEXT = 4096, 65535, 1024
MAX_MILLISECONDS = 86_400_000
_CLIP = re.compile(r"[a-z0-9_-]{1,96}")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_QUERY = re.compile(r"\?revision=[0-9a-f]{16}")


def _header(revision, clips, lines):
    return f"IDOLY-PHONE-SUBTITLES 1 {revision} {clips} {lines}\n".encode("ascii")


def encode(clips):
    """Return the revision and the document of a compiled ``phone`` group."""
    if type(clips) is not dict or len(clips) > MAX_CLIPS:
        raise ValueError("Invalid phone subtitle catalog")
    body, count = [], 0
    for clip, lines in sorted(clips.items()):
        if not _CLIP.fullmatch(clip) or type(lines) is not list or not lines:
            raise ValueError(f"Invalid phone subtitle clip {clip!r}")
        body.append("@" + clip + "\n")
        previous = -1
        for line in lines:
            if type(line) is not dict or line.keys() != {"milliseconds", "text"}:
                raise ValueError(f"Invalid phone subtitle line in {clip}")
            at, text = line["milliseconds"], line["text"]
            if type(at) is not int or not previous < at <= MAX_MILLISECONDS or type(text) is not str:
                raise ValueError(f"Invalid phone subtitle line in {clip}")
            text = text.strip("\n").replace("\n", "\v")
            if _CONTROL.search(text.replace("\v", "")) or len(text.encode("utf-8")) > MAX_TEXT:
                raise ValueError(f"Invalid phone subtitle text in {clip} at {at} ms")
            body.append(f"{at} {text}\n")
            previous, count = at, count + 1
    raw = "".join(body).encode("utf-8")
    revision = hashlib.sha256(raw).hexdigest()[:16]
    document = _header(revision, len(clips), count) + raw
    if count > MAX_LINES or len(document) > MAX_BYTES:
        raise ValueError("Phone subtitle catalog exceeds its bound")
    return revision, document


class PhoneSubtitles:
    """One immutable catalog per server run; no data means an empty catalog."""

    def __init__(self, clips=None):
        self.revision, self._document = encode({} if clips is None else clips)

    @staticmethod
    def accepts(target):
        return target == ROUTE or (target.startswith(ROUTE)
                                   and _QUERY.fullmatch(target, len(ROUTE)) is not None)

    def reply(self, target):
        """A client that already has this revision only gets its header again."""
        if target.endswith("=" + self.revision):
            return _header(self.revision, 0, 0)
        return self._document
