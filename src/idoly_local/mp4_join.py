# SPDX-License-Identifier: AGPL-3.0-or-later
"""Joins finished videos into one MP4 without decoding them.

The pictures and the sound of every file are copied as they are, one file after the other, and one index is written
for all of them. Each video starts at the exact end of the pictures before it, so that the sound cannot drift from
song to song. Both apps use ``command`` and never wait for the copy.
"""
import json
import os
from bisect import bisect_right
from fractions import Fraction
from itertools import accumulate, groupby
from pathlib import Path
import struct
import threading

MOST, INDEX = 100, 64 * 1024 * 1024  # Videos at once; bytes of one file's index.
SPARE = 64 * 1024 * 1024  # Bytes that stay free on the device.
CHUNK = 4 * 1024 * 1024
_FULL = {b"mvhd", b"tkhd", b"mdhd"}


class JoinError(ValueError):
    """A reason that the apps can show: the code is the first argument."""


def need(value, code):
    if not value:
        raise JoinError(code)


def _boxes(data, start=0, end=None):
    """(name, first byte inside, end) of the boxes that follow each other in ``data``."""
    end = len(data) if end is None else end
    while start < end:
        need(end - start >= 8, "mp4_join_unreadable")
        size, name = struct.unpack_from(">I4s", data, start)
        inside = start + 8
        if size == 1:
            need(end - start >= 16, "mp4_join_unreadable")
            size, inside = struct.unpack_from(">Q", data, start + 8)[0], start + 16
        elif size == 0:
            size = end - start
        need(inside - start <= size <= end - start, "mp4_join_unreadable")
        yield name, inside, start + size
        start += size


def _find(data, path, span=(0, None)):
    for name in path:
        span = next(((a, b) for kind, a, b in _boxes(data, *span) if kind == name), None)
        if span is None:
            return None
    return span


def _box(name, *parts):
    body = b"".join(parts)
    return struct.pack(">I4s", 8 + len(body), name) + body


def _table(data, span, form, at=4):
    """The rows of a box that holds a version, a count and then rows of one form."""
    need(span is not None and span[1] - span[0] >= at + 4, "mp4_join_unreadable")
    count, size = struct.unpack_from(">I", data, span[0] + at)[0], struct.calcsize(form)
    need(count <= (span[1] - span[0] - at - 4) // size, "mp4_join_unreadable")
    return list(struct.iter_unpack(form, data[span[0] + at + 4:span[0] + at + 4 + count * size]))


def _clock(data, span):
    """(units of a second, length) of an mvhd or mdhd box."""
    need(span is not None and span[1] - span[0] >= 20, "mp4_join_unreadable")
    form, at = (">IQ", 20) if data[span[0]] == 1 else (">II", 12)
    need(span[1] - span[0] >= at + struct.calcsize(form), "mp4_join_unreadable")
    scale, length = struct.unpack_from(form, data, span[0] + at)
    need(scale > 0, "mp4_join_unreadable")
    return scale, length


class _Track:
    """One track of a file: what it is, and for each sample where it lies, when it is decoded and when it is shown."""

    def __init__(self, data, span, movie_scale):
        self.data, self.span = data, span
        media = _find(data, (b"mdia",), span)
        need(media is not None, "mp4_join_unreadable")
        handler = _find(data, (b"hdlr",), media)
        need(handler is not None and handler[1] - handler[0] >= 12, "mp4_join_unreadable")
        self.kind = data[handler[0] + 8:handler[0] + 12]
        if self.kind not in (b"vide", b"soun"):
            return
        self.media, self.scale = media, _clock(data, _find(data, (b"mdhd",), media))[0]
        table = _find(data, (b"minf", b"stbl"), media)
        need(table is not None, "mp4_join_unreadable")
        find = lambda name: _find(data, (name,), table)
        entry = find(b"stsd")
        need(entry is not None and len(list(_boxes(data, entry[0] + 8, entry[1]))) == 1, "mp4_join_unsupported")
        self.entry = data[entry[0] + 8:entry[1]]
        sizes = find(b"stsz")
        need(sizes is not None and sizes[1] - sizes[0] >= 12, "mp4_join_unreadable")
        same, count = struct.unpack_from(">II", data, sizes[0] + 4)
        need(0 < count <= 4_000_000, "mp4_join_unreadable")
        self.sizes = [same] * count if same else [size for size, in _table(data, sizes, ">I", 8)]
        need(len(self.sizes) == count, "mp4_join_unreadable")
        self.steps = [step for many, step in _table(data, find(b"stts"), ">II") for _ in range(min(many, count + 1))]
        need(len(self.steps) == count, "mp4_join_unreadable")
        self.decoded = [0, *accumulate(self.steps)][:count]
        later = find(b"ctts")
        rows = _table(data, later, ">Ii" if later and data[later[0]] else ">II") if later else [(count, 0)]
        self.later = [by for many, by in rows for _ in range(min(many, count + 1))]
        need(len(self.later) == count, "mp4_join_unreadable")
        keys = find(b"stss")
        self.keys = {number - 1 for number, in _table(data, keys, ">I")} if keys else None
        self.places = self._places(find)
        # An edit list tells which moment of the track is the beginning of the video.
        self.begin = Fraction(0)
        edits = _find(data, (b"edts", b"elst"), span)
        if edits:
            wide = data[edits[0]] == 1
            rows = _table(data, edits, ">QqI" if wide else ">IiI")
            shown = [row for row in rows if row[1] >= 0]
            need(len(shown) == 1 and rows[-1] is shown[0] and shown[0][2] == 0x10000, "mp4_join_unsupported")
            self.begin = Fraction(shown[0][1], self.scale) - Fraction(sum(row[0] for row in rows[:-1]), movie_scale)

    def _places(self, find):
        """(first byte, first sample, samples) of each chunk."""
        data, wide = self.data, find(b"co64")
        chunks = [at for at, in _table(data, wide or find(b"stco"), ">Q" if wide else ">I")]
        runs = _table(data, find(b"stsc"), ">III")
        need(chunks and runs and runs[0][0] == 1 and all(a[0] < b[0] for a, b in zip(runs, runs[1:])) and all(row[2] == 1 for row in runs), "mp4_join_unreadable")
        starts, out, first = [row[0] for row in runs], [], 0
        for number, at in enumerate(chunks, 1):
            many = min(runs[bisect_right(starts, number) - 1][1], len(self.sizes) - first)
            need(many > 0, "mp4_join_unreadable")
            out.append((at, first, many))
            first += many
        need(first == len(self.sizes), "mp4_join_unreadable")
        return out

    def shown(self, sample):
        """The second of the video at which a sample is due."""
        return Fraction(self.decoded[sample] + self.later[sample], self.scale) - self.begin

    def look(self):
        """What a player must know to decode the samples: the form, and the settings without the rates that differ from file to file."""
        size, form = struct.unpack_from(">I4s", self.entry)
        if self.kind == b"vide":
            need(size >= 86, "mp4_join_unsupported")
            return form, self.entry[32:36], {name: self.entry[a:b] for name, a, b in _boxes(self.entry, 86, size) if name in (b"avcC", b"hvcC")}
        need(size >= 36 and form == b"mp4a", "mp4_join_unsupported")
        return form, self.entry[24:26], self.entry[32:36], _sound(self.entry)


def _sound(entry):
    """The decoder settings in an esds box, without its bit rates."""
    span = _find(entry, (b"esds",), (36, struct.unpack_from(">I", entry)[0]))
    need(span is not None, "mp4_join_unsupported")
    at, end, out = span[0] + 4, span[1], []
    while at < end:
        tag, at, size = entry[at], at + 1, 0
        while at < end:
            part, at = entry[at], at + 1
            size = size << 7 | part & 127
            if not part & 128:
                break
        if tag == 3:
            need(at + 3 <= end and not entry[at + 2] & 0xE0, "mp4_join_unsupported")
            at += 3
        elif tag == 4:
            out.append(entry[at:at + 2])
            at += 13
        else:
            if tag == 5:
                out.append(entry[at:at + size])
            at += size
    return tuple(out)


class _Video:
    """One finished MP4, from its index alone."""

    def __init__(self, path):
        self.path = Path(path)
        try:
            with open(self.path, "rb") as file:
                self.size, at, index = os.fstat(file.fileno()).st_size, 0, None
                while at < self.size:
                    file.seek(at)
                    head = file.read(16)
                    need(len(head) >= 8, "mp4_join_unreadable")
                    size, name = struct.unpack_from(">I4s", head)
                    size = struct.unpack_from(">Q", head, 8)[0] if size == 1 and len(head) == 16 else size or self.size - at
                    need(8 <= size <= self.size - at and name != b"moof", "mp4_join_unreadable")
                    if name in (b"moov", b"ftyp"):
                        need(size <= INDEX, "mp4_join_unreadable")
                        file.seek(at)
                        data = file.read(size)
                        need(len(data) == size, "mp4_join_unreadable")
                        if name == b"moov":
                            index = data
                        else:
                            self.brand = data
                    at += size
        except OSError:
            raise JoinError("mp4_join_unreadable") from None
        need(index is not None, "mp4_join_unreadable")
        self.index, inside = index, _find(index, (b"moov",))
        self.head = _find(index, (b"mvhd",), inside)
        self.scale = _clock(index, self.head)[0]
        try:
            tracks = [_Track(index, (a, b), self.scale) for name, a, b in _boxes(index, *inside) if name == b"trak"]
        except (struct.error, IndexError):
            raise JoinError("mp4_join_unreadable") from None
        pictures, sounds = ([track for track in tracks if track.kind == kind] for kind in (b"vide", b"soun"))
        need(len(pictures) == 1 and len(sounds) <= 1, "mp4_join_unsupported")
        self.picture, self.sound = pictures[0], sounds[0] if sounds else None
        need(self.picture.keys is None or 0 in self.picture.keys, "mp4_join_unsupported")
        last = self.picture.decoded[-1] + self.picture.steps[-1]
        early = min(by + at for by, at in zip(self.picture.later[:64], self.picture.decoded[:64]))
        self.length = Fraction(last + early, self.picture.scale) - self.picture.begin if early else Fraction(last, self.picture.scale) - self.picture.begin
        need(self.length > 0, "mp4_join_unreadable")
        spans = [(at, at + sum(track.sizes[first:first + many])) for track in (self.picture, self.sound) if track for at, first, many in track.places]
        self.low, self.high = min(a for a, _ in spans), max(b for _, b in spans)
        need(self.high <= self.size, "mp4_join_unreadable")


def check(paths):
    """Opens the videos. Gives them and whether all have the very same settings, which every player handles."""
    need(2 <= len(paths) <= MOST, "mp4_join_count")
    videos = [_Video(path) for path in paths]
    first = videos[0]
    for video in videos[1:]:
        need(video.picture.look()[:2] == first.picture.look()[:2], "mp4_join_size_differs")
        need((video.sound is None) == (first.sound is None), "mp4_join_sound_differs")
        need(video.sound is None or video.sound.look() == first.sound.look(), "mp4_join_sound_differs")
    return videos, all(video.picture.look() == first.picture.look() for video in videos)


def lead(track):
    """The first sample of a sound that is heard: encoders put a little silence before the beginning."""
    return next((i for i in range(len(track.sizes)) if track.shown(i) + Fraction(track.steps[i], track.scale) > 0), 0)


class _Line:
    """The new track: the samples of all files that stay, on one clock."""

    def __init__(self, tracks):
        self.first, self.scale = tracks[0], tracks[0].scale
        self.begin = round(self.first.begin * self.scale)
        self.sizes, self.at, self.later, self.keys, self.chunks, self.entries = [], [], [], [], [], []

    def add(self, track, start, until, base):
        """``start``: when the video begins in the joined one; ``until``: when the next one begins there, for the sound its first sample;
        ``base``: by how much the bytes of the file have moved."""
        entry = self.first.entry if track.kind == b"soun" or track.look() == self.first.look() else track.entry
        if entry not in self.entries:
            self.entries.append(entry)
        number, count, kept = self.entries.index(entry) + 1, len(track.sizes), {}
        clock = self.at[-1] + self.last if self.at else None
        whole = max(track.steps) if track.kind == b"soun" else None
        for i in range(lead(track) if self.at and track.kind == b"soun" else 0, count):
            # A file may call its last piece of sound shorter than it is. Players play all of it when more follows.
            step = max(1, round(Fraction(whole or track.steps[i], track.scale) * self.scale))
            if track.kind == b"vide":
                at = round((start + Fraction(track.decoded[i], track.scale) - track.begin) * self.scale) + self.begin
                if clock is not None and self.at and at <= self.at[-1]:
                    at = self.at[-1] + 1
            else:
                # Players let the sound run without looking at its times. It stays in one piece, and the samples that do not
                # fit before the next song are left out: no song is off by more than half a sample (10 ms), however many there are.
                due = round((start + track.shown(i)) * self.scale) + self.begin
                at = due if clock is None or due > clock + 2 * step else clock
                if until is not None and at + step / 2 > until * self.scale + self.begin:
                    break
            if i in (track.keys if track.keys is not None else () if self.first.keys is None else range(count)):
                self.keys.append(len(self.at) + 1)
            kept[i] = True
            self.at.append(at)
            self.later.append(round((start + track.shown(i)) * self.scale) + self.begin - at if track.kind == b"vide" else 0)
            self.sizes.append(track.sizes[i])
            self.last, clock = step, at + step
        for at, first, many in track.places:
            stay = [i for i in range(first, first + many) if i in kept]
            if stay:
                self.chunks.append((at + base + sum(track.sizes[first:stay[0]]), len(stay), number))

    def box(self, number, movie_scale, length):
        """The trak box. All but the tables is that of the first file."""
        data, track = self.first.data, self.first
        steps = [b - a for a, b in zip(self.at, self.at[1:])] + [self.last]
        runs = lambda values: [(len(list(group)), value) for value, group in groupby(values)]
        table = lambda name, rows, form, version=0: _box(name, struct.pack(">BxxxI", version, len(rows)), *(struct.pack(form, *row) for row in rows))
        parts = [_box(b"stsd", struct.pack(">II", 0, len(self.entries)), *self.entries), table(b"stts", runs(steps), ">II")]
        if any(self.later):
            signed = min(self.later) < 0
            parts.append(table(b"ctts", runs(self.later), ">Ii" if signed else ">II", int(signed)))
        if self.first.keys is not None:
            parts.append(table(b"stss", [(key,) for key in self.keys], ">I"))
        order = []
        for index, (_, many, entry) in enumerate(self.chunks, 1):
            if not order or order[-1][1:] != (many, entry):
                order.append((index, many, entry))
        parts += [table(b"stsc", order, ">III"), _box(b"stsz", struct.pack(">III", 0, 0, len(self.sizes)), struct.pack(f">{len(self.sizes)}I", *self.sizes)),
                  table(b"co64", [(at,) for at, _, _ in self.chunks], ">Q")]
        information = _find(data, (b"minf",), track.media)
        kept = [_box(name, data[a:b]) for name, a, b in _boxes(data, *information) if name != b"stbl"]
        head, media = _find(data, (b"tkhd",), track.span), _find(data, (b"mdhd",), track.media)
        handler = _find(data, (b"hdlr",), track.media)
        whole = round(length * movie_scale)
        edit = _box(b"edts", _box(b"elst", struct.pack(">BxxxIQqI", 1, 1, whole, self.begin, 0x10000)))
        return _box(b"trak", _timed(b"tkhd", data[head[0]:head[1]], whole, number), edit,
                    _box(b"mdia", _timed(b"mdhd", data[media[0]:media[1]], self.at[-1] + self.last), _box(b"hdlr", data[handler[0]:handler[1]]),
                         _box(b"minf", *kept, _box(b"stbl", *parts))))


def _timed(name, body, length, number=None):
    """A header box with another length, in its long form: many songs at a fine clock need more than 32 bits."""
    if body[0] == 1:
        made, tail = body[4:20], body[20:]
    else:
        made, tail = b"".join(b"\0" * 4 + body[at:at + 4] for at in (4, 8)), body[12:]
    if name == b"tkhd":  # number, nothing, length
        rest = tail[16:] if body[0] == 1 else tail[12:]
        return _box(name, b"\1" + body[1:4], made, struct.pack(">I4xQ", number, length), rest)
    rest = tail[12:] if body[0] == 1 else tail[8:]
    return _box(name, b"\1" + body[1:4], made, tail[:4], struct.pack(">Q", length), rest)


def join(paths, target, progress=lambda share: None, stopped=lambda: False):
    """Writes the joined video to ``target``, which must not exist. Nothing but a complete file ever has that name."""
    videos, same = check(paths)
    target = Path(target)
    partial = target.with_name("." + target.name + ".partial")
    total = sum(video.high - video.low for video in videos)
    room = os.statvfs(target.parent)
    need(room.f_bavail * room.f_frsize >= total + SPARE, "mp4_join_no_space")
    need(not target.exists(), "mp4_join_exists")
    brand = getattr(videos[0], "brand", None) or _box(b"ftyp", b"isom", struct.pack(">I", 512), b"isomiso2mp41")
    start = Fraction(0)
    pictures, sounds = _Line([videos[0].picture]), _Line([videos[0].sound]) if videos[0].sound else None
    descriptor = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        with open(descriptor, "wb") as out:
            out.write(brand + struct.pack(">I4sQ", 1, b"mdat", 16 + total))
            at, done = len(brand) + 16, 0
            for video, after in zip(videos, [*videos[1:], None]):
                end = start + video.length
                pictures.add(video.picture, start, None, at - video.low)
                if sounds:
                    sounds.add(video.sound, start, end + (after.sound.shown(lead(after.sound)) if after else 0), at - video.low)
                with open(video.path, "rb") as source:
                    source.seek(video.low)
                    left = video.high - video.low
                    while left:
                        need(not stopped(), "mp4_join_cancelled")
                        part = source.read(min(CHUNK, left))
                        need(part, "mp4_join_unreadable")
                        out.write(part)
                        left -= len(part)
                        done += len(part)
                        progress(done / total)
                at += video.high - video.low
                start = end
            head, first = videos[0].head, videos[0]
            lines = [line for line in (pictures, sounds) if line]
            tracks = [line.box(number, first.scale, start) for number, line in enumerate(lines, 1)]
            movie = _timed(b"mvhd", first.index[head[0]:head[1]], round(start * first.scale))
            out.write(_box(b"moov", movie[:-4], struct.pack(">I", len(lines) + 1), *tracks))
            out.flush()
            os.fsync(out.fileno())
        need(not stopped(), "mp4_join_cancelled")
        os.rename(partial, target)
    except OSError as error:
        raise JoinError("mp4_join_no_space" if error.errno in (28, 122) else "mp4_join_failed") from None
    except (struct.error, IndexError, MemoryError):  # Numbers that no video can have.
        raise JoinError("mp4_join_unreadable") from None
    finally:
        partial.unlink(missing_ok=True)
    return {"seconds": float(start), "same": same, "width": struct.unpack_from(">H", first.picture.entry, 32)[0], "height": struct.unpack_from(">H", first.picture.entry, 34)[0]}


# ---- One at a time, outside the thread that asks. ----

_lock = threading.Lock()
_state = {"phase": "idle"}
_stop = threading.Event()


def status():
    with _lock:
        return dict(_state)


def look(row):
    """Whether videos can be joined: {"ok", "same", "error"}. ``same``: every player handles the result."""
    try:
        return {"ok": True, "same": check(row["paths"])[1], "error": None}
    except JoinError as error:
        return {"ok": False, "same": False, "error": error.args[0]}


def start(row):
    """``row``: {"id", "paths": […], "target"}. Gives the status; ``status`` tells the rest."""
    with _lock:
        if _state["phase"] == "joining":
            return {**_state, "error": "mp4_join_busy"}
        _state.clear()
        _state.update(phase="joining", id=row["id"], share=0.0, error=None)
        _stop.clear()

    def tell(share):
        with _lock:
            _state["share"] = round(share, 4)

    def work():
        try:
            now = {"phase": "done", "share": 1.0, **join(row["paths"], row["target"], tell, _stop.is_set)}
        except JoinError as error:
            now = {"phase": "cancelled" if error.args[0] == "mp4_join_cancelled" else "failed", "error": error.args[0]}
        except Exception:
            now = {"phase": "failed", "error": "mp4_join_failed"}
        with _lock:
            _state.update(now)

    threading.Thread(target=work, name="idoly-mp4-join", daemon=True).start()
    return status()


def cancel():
    _stop.set()
    return status()


def command(raw):
    """What the apps call, with JSON in and out: {"do": "look", "start", "status" or "cancel", …}."""
    row = json.loads(raw)
    act = {"look": lambda: look(row), "start": lambda: start(row), "status": status, "cancel": cancel}[row["do"]]
    return json.dumps(act())
