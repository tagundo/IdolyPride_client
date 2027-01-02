"""Joining finished videos, on small files with known samples, and on real encoders where ffmpeg is there."""
import json
import os
import shutil
import struct
import subprocess
import time

import pytest

from idoly_local import mp4_join as join

box = join._box
FULL = b"\0\0\0\0"


def esds(rate, config=b"\x11\x90"):
    decoder = b"\x04" + bytes([13 + 2 + len(config)]) + b"\x40\x15" + b"\0\0\0" + struct.pack(">II", rate, rate) + b"\x05" + bytes([len(config)]) + config
    body = b"\0\2\0" + decoder + b"\x06\x01\x02"
    return box(b"esds", FULL, b"\x03" + b"\x80\x80\x80" + bytes([len(body)]), body)


def picture(config=b"one", width=64, height=48, form=b"avc1"):
    return box(form, bytes(6), b"\0\1", bytes(16), struct.pack(">HH", width, height), bytes(50), box(b"avcC", config), box(b"btrt", os.urandom(12)))


def sound(rate=128000, config=b"\x11\x90"):
    return box(b"mp4a", bytes(6), b"\0\1", bytes(8), struct.pack(">HHHHI", 2, 16, 0, 0, 48000 << 16), esds(rate, config))


def trak(kind, entry, scale, steps, sizes, chunks, edits=None, later=None, keys=None, movie=600):
    """``chunks``: (offset, samples); ``edits``: (length in the movie's clock, where the sound or picture begins)."""
    runs = []
    for step in steps:
        if runs and runs[-1][1] == step:
            runs[-1][0] += 1
        else:
            runs.append([1, step])
    table = lambda name, rows, form, version=0: box(name, struct.pack(">BxxxI", version, len(rows)), *(struct.pack(form, *row) for row in rows))
    parts = [box(b"stsd", FULL, struct.pack(">I", 1), entry), table(b"stts", runs, ">II"), table(b"stsc", [(i, many, 1) for i, (_, many) in enumerate(chunks, 1)], ">III"),
             box(b"stsz", FULL, struct.pack(">II", 0, len(sizes)), struct.pack(f">{len(sizes)}I", *sizes)), table(b"stco", [(at,) for at, _ in chunks], ">I")]
    if later:
        parts.append(table(b"ctts", [(1, by) for by in later], ">Ii", 1))
    if keys:
        parts.append(table(b"stss", [(key,) for key in keys], ">I"))
    edit = box(b"edts", table(b"elst", edits, ">IiI")) if edits else b""
    return box(b"trak", box(b"tkhd", FULL, struct.pack(">IIIII", 1, 2, 9, 0, 5), bytes(60)), edit, box(b"mdia", box(b"mdhd", FULL, struct.pack(">IIII", 1, 2, scale, sum(steps)), b"\x55\xc4\0\0"),
        box(b"hdlr", FULL, FULL, kind, bytes(13)), box(b"minf", box(b"vmhd" if kind == b"vide" else b"smhd", bytes(8)), box(b"stbl", *parts))))


def film(path, letter, frames, *, scale=600, step=20, begin=2112, entry=None, heard=None, silent=False, later=None, sizes=7):
    """A video of ``frames`` pictures at 30 a second and its sound. Every sample holds its name: V or A, the letter, its number."""
    ends = frames * step / scale
    count = heard if heard is not None else -(-int(ends * 48000 + begin) // 1024)
    video, audio = [f"V{letter}{i:0{sizes}}".encode() for i in range(frames)], [f"A{letter}{i:05}".encode() for i in range(count)]
    data, chunks, at, here, there = b"", ([], []), 28 + 8, 0, 0
    while here < frames or there < count:  # Ten pictures and the sound beside them in turns, as encoders write them.
        for rows, place, many, stay in ((video, 0, 10, here), (audio, 1, 16, there)):
            part = rows[stay:stay + many]
            if part:
                chunks[place].append((at, len(part)))
                data, at = data + b"".join(part), at + sum(map(len, part))
        here, there = min(frames, here + 10), min(count, there + 16)
    tracks = [trak(b"vide", entry or picture(), scale, [step] * frames, [len(row) for row in video], chunks[0], later=later, keys=[1] + ([11] if frames > 10 else []),
                   edits=[(round(ends * 600), later[0], 0x10000)] if later else None)]
    if not silent:
        tracks.append(trak(b"soun", sound(100000 + frames), 48000, [1024] * count, [len(row) for row in audio], chunks[1], edits=[(round(ends * 600), begin, 0x10000)]))
    head = box(b"mvhd", FULL, struct.pack(">IIII", 1, 2, 600, round(ends * 600)), bytes(76), struct.pack(">I", 3))
    path.write_bytes(box(b"ftyp", b"mp42", b"\0\0\0\1", b"mp41mp42iso"[:12].ljust(12, b"o")) + box(b"mdat", data) + box(b"moov", head, *tracks))
    return path


def samples(path, kind):
    """(seconds, name, entry) of every sample of a track, as a player finds them."""
    video = join._Video(path)
    track, raw, out = {b"vide": video.picture, b"soun": video.sound}[kind], path.read_bytes(), []
    for at, first, many in track.places:
        for i in range(first, first + many):
            out.append((float(track.shown(i)), raw[at:at + track.sizes[i]].decode()))
            at += track.sizes[i]
    return out


@pytest.fixture
def three(tmp_path):
    return [film(tmp_path / f"{name}.mp4", name, frames) for name, frames in (("a", 40), ("b", 31), ("c", 25))]


def test_every_picture_is_there_and_each_video_starts_where_the_one_before_ends(tmp_path, three):
    made = join.join(three, tmp_path / "all.mp4")
    assert made == {"seconds": pytest.approx(96 / 30), "same": True, "width": 64, "height": 48}
    rows = samples(tmp_path / "all.mp4", b"vide")
    assert [name for _, name in rows] == [f"V{letter}{i:07}" for letter, many in (("a", 40), ("b", 31), ("c", 25)) for i in range(many)]
    assert [time for time, _ in rows] == [pytest.approx(i / 30) for i in range(96)]
    assert join._Video(tmp_path / "all.mp4").picture.keys == {0, 10, 40, 50, 71, 81}
    assert (tmp_path / "all.mp4").stat().st_mode & 0o777 == 0o600 and sorted(path.name for path in tmp_path.iterdir()) == ["a.mp4", "all.mp4", "b.mp4", "c.mp4"]


def test_the_sound_stays_in_one_piece_and_never_drifts(tmp_path):
    """Forty videos whose sound is a little longer or shorter than their pictures: the last song is as exact as the first."""
    paths = [film(tmp_path / f"{i:02}.mp4", chr(97 + i % 26), 20 + i % 7) for i in range(40)]
    join.join(paths, tmp_path / "all.mp4")
    rows, start, place = samples(tmp_path / "all.mp4", b"soun"), 0, 0
    times = [time for time, _ in rows]
    assert all(b - a == pytest.approx(1024 / 48000, abs=1e-9) for a, b in zip(times, times[1:]))
    for i, path in enumerate(paths):
        letter, own = chr(97 + i % 26), samples(path, b"soun")
        first = next(k for k in range(place, len(rows)) if rows[k][1][1] == letter)
        number = int(rows[first][1][2:])
        assert abs(rows[first][0] - (start + own[number][0])) <= 512 / 48000 + 1e-9, i
        assert number == (0 if i == 0 else 2)  # The silence of the encoder is heard only where a player knows to skip it.
        place, start = first + 1, start + (20 + i % 7) / 30
    assert times[-1] < start


def test_sound_that_ends_early_leaves_its_gap(tmp_path):
    short, next_one = film(tmp_path / "a.mp4", "a", 60, heard=40), film(tmp_path / "b.mp4", "b", 30)
    join.join([short, next_one], tmp_path / "all.mp4")
    rows = samples(tmp_path / "all.mp4", b"soun")
    begins = next(time for time, name in rows if name.startswith("Ab"))
    assert begins == pytest.approx(2 + samples(next_one, b"soun")[2][0], abs=1e-4) and sum(name[1] == "a" for _, name in rows) == 40


def test_other_clocks_reordered_pictures_and_other_settings(tmp_path):
    """Two encoders: another clock, pictures that are stored in another order, other settings of the same size."""
    a = film(tmp_path / "a.mp4", "a", 20, later=[40, 60, 20, 40] * 5)
    b = film(tmp_path / "b.mp4", "b", 20, scale=90000, step=3000, entry=picture(b"two"))
    assert join.check([a, b])[1] is False and join.join([a, b], tmp_path / "all.mp4")["same"] is False
    data = (tmp_path / "all.mp4").read_bytes()
    assert struct.unpack_from(">I", data, data.index(b"stsd", data.index(b"moov")) + 8)[0] == 2
    runs = data[data.index(b"stsc", data.index(b"moov")) + 8:]
    many = struct.unpack_from(">I", runs)[0]
    assert {row[2] for row in struct.iter_unpack(">III", runs[4:4 + many * 12])} == {1, 2}
    with pytest.raises(join.JoinError, match="mp4_join_unsupported"):  # Two settings in one video are not taken apart again.
        join.check([tmp_path / "all.mp4", a])
    join.join([a, a], tmp_path / "twice.mp4")
    names = samples(tmp_path / "twice.mp4", b"vide")
    assert [name for _, name in names] == [f"Va{i:07}" for i in range(20)] * 2 and names[20][0] - names[0][0] == pytest.approx(float(join._Video(a).length), abs=1e-3)


def test_what_cannot_be_joined_is_told_and_leaves_nothing(tmp_path, three, monkeypatch):
    def code(*paths, target=tmp_path / "x.mp4", **more):
        with pytest.raises(join.JoinError) as caught:
            join.join(list(paths), target, **more)
        assert not (tmp_path / "x.mp4").exists() and not list(tmp_path.glob("*.partial")) and not list(tmp_path.glob(".*"))
        return caught.value.args[0]

    a, b = three[:2]
    assert code(a) == code(*[a] * 101) == "mp4_join_count"
    assert code(a, film(tmp_path / "big.mp4", "d", 9, entry=picture(width=128))) == "mp4_join_size_differs"
    assert code(a, film(tmp_path / "hevc.mp4", "d", 9, entry=picture(form=b"hvc1"))) == "mp4_join_size_differs"
    assert code(a, film(tmp_path / "mute.mp4", "d", 9, silent=True)) == "mp4_join_sound_differs"
    assert code(a, tmp_path / "missing.mp4") == "mp4_join_unreadable"
    for name, raw in (("text", b"hello there, this is no video"), ("cut", b.read_bytes()[:-40]), ("empty", b""), ("torn", b.read_bytes().replace(b"stco", b"stcx"))):
        (tmp_path / name).write_bytes(raw)
        assert code(a, tmp_path / name) == "mp4_join_unreadable", name
    assert code(a, b, stopped=lambda: True) == "mp4_join_cancelled"
    with pytest.raises(join.JoinError, match="mp4_join_exists"):
        join.join([a, b], b)
    monkeypatch.setattr(join, "SPARE", 1 << 60)
    assert code(a, b) == "mp4_join_no_space"


@pytest.mark.parametrize("seed", range(8))
def test_damaged_files_give_a_reason_and_no_crash(tmp_path, three, seed):
    import random
    rng, raw = random.Random(seed), three[1].read_bytes()
    index = raw.index(b"moov")
    for _ in range(150):
        data = bytearray(raw)
        for _ in range(rng.randint(1, 4)):
            data[rng.randrange(index, len(data))] = rng.choice((0, 1, 127, 255, rng.randrange(256)))
        (tmp_path / "bad.mp4").write_bytes(data)
        try:
            join.join([three[0], tmp_path / "bad.mp4"], tmp_path / "x.mp4")
            (tmp_path / "x.mp4").unlink()
        except join.JoinError:
            pass
        assert not (tmp_path / "x.mp4").exists()


def ask(**row):
    return json.loads(join.command(json.dumps(row)))


def settled():
    for _ in range(200):
        row = ask(do="status")
        if row["phase"] != "joining":
            return row
        time.sleep(.01)
    raise AssertionError("did not end")


def test_the_apps_ask_without_waiting(tmp_path, three, monkeypatch):
    paths = [str(path) for path in three]
    assert ask(do="look", paths=paths) == {"ok": True, "same": True, "error": None}
    assert ask(do="look", paths=paths[:1]) == {"ok": False, "same": False, "error": "mp4_join_count"}
    assert ask(do="start", id="one", paths=paths, target=str(tmp_path / "all.mp4"))["id"] == "one"
    assert settled() == {"phase": "done", "id": "one", "share": 1.0, "error": None, "seconds": pytest.approx(3.2), "same": True, "width": 64, "height": 48}
    assert ask(do="start", id="two", paths=paths, target=str(tmp_path / "all.mp4"))["phase"] in ("joining", "failed") and settled()["error"] == "mp4_join_exists"
    # Another one waits for the first, and the first can be stopped.
    monkeypatch.setattr(join, "CHUNK", 8)
    real = open

    class Slow:
        def __init__(self, *rest):
            self.file = real(*rest)

        def __getattr__(self, name):
            return getattr(self.file, name)

        def __enter__(self):
            return self

        def __exit__(self, *rest):
            self.file.close()

        def read(self, *rest):
            time.sleep(.002)
            return self.file.read(*rest)
    monkeypatch.setattr(join, "open", lambda path, mode="r": Slow(path, mode) if mode == "rb" else real(path, mode), raising=False)
    ask(do="start", id="three", paths=paths, target=str(tmp_path / "slow.mp4"))
    assert ask(do="start", id="four", paths=paths, target=str(tmp_path / "other.mp4"))["error"] == "mp4_join_busy"
    ask(do="cancel")
    row = settled()
    assert row["id"] == "three" and row["phase"] == "cancelled" and not (tmp_path / "slow.mp4").exists() and not (tmp_path / "other.mp4").exists()


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")
@pytest.mark.parametrize("codec", [["libx264", "-bf", "2"], ["libx265", "-tag:v", "hvc1", "-x265-params", "log-level=error"]])
def test_real_encoders_decode_to_the_same_pictures(tmp_path, codec):
    def run(*words):
        return subprocess.run(["ffmpeg", "-v", "error", "-y", *words], capture_output=True, text=True, timeout=60)
    paths = []
    for i, seconds in enumerate((2, 1.5, 1.7)):
        paths.append(tmp_path / f"{i}.mp4")
        made = run("-f", "lavfi", "-i", f"testsrc2=size=128x96:rate=30,hue=h={i * 90}", "-f", "lavfi", "-i", f"sine=frequency={300 + i * 200}:sample_rate=48000", "-t", str(seconds), "-c:v", *codec, "-pix_fmt", "yuv420p", "-c:a", "aac", "-ac", "2", str(paths[-1]))
        if made.returncode:
            pytest.skip("this ffmpeg has no such encoder")
    join.join(paths, tmp_path / "all.mp4")
    pictures = lambda path: [line.split(",")[5] for line in run("-i", str(path), "-map", "0:v", "-f", "framemd5", "-").stdout.splitlines() if line and line[0] != "#"]
    assert pictures(tmp_path / "all.mp4") == sum((pictures(path) for path in paths), [])
    assert run("-i", str(tmp_path / "all.mp4"), "-f", "null", "-").stderr == ""
