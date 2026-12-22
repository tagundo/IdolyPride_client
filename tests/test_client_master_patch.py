"""The reopened banners fit exactly one Condition pack and are never half done.

``python tests/test_client_master_patch.py ServerData.zip`` prints new pages and
the new checksums after the pinned Condition pack has changed.
"""
import base64
import hashlib
import hmac
from importlib import import_module
import json
import os
from pathlib import Path
import sys
import tempfile
import textwrap
from types import SimpleNamespace
from zipfile import ZipFile

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from idoly_local import client_master_patch as patch
from idoly_local.client_master_patch import PACK_NAME, REOPENED, TAG_NAME, reopen_conditions
from idoly_local.runtime_facts import RuntimeFacts

DESCRIPTOR = "protocol/idolypride-6.1.1.pb"
TAGS = ("master-tag.json", "languages/ko/master-tag.json", "languages/en/master-tag.json")
PACKS = "assets/master"


def entry(table, name, size):
    return {"type": table, "fileName": name, "fileSize": size, "cryptoKey": table.lower().rjust(64, "0")[:64],
            "downloadUrl": "https://official.invalid/" + name}


@pytest.fixture
def small(tmp_path, monkeypatch):
    """Three languages that share one small stand-in for the Condition pack, and its patch."""
    page = 16
    original = bytes(range(4 * page))
    patched = original[:page] + b"p" * page + original[2 * page:3 * page] + b"q" * page
    for name, value in {"PAGE_BYTES": page, "PACK_BYTES": len(original), "ORIGINAL_SHA256": sha(original),
                        "PATCHED_SHA256": sha(patched),
                        "_PAGES": {1: base64.b85encode(b"p" * page).decode(),
                                   3: "\n" + base64.b85encode(b"q" * page).decode() + "\n"}}.items():
        monkeypatch.setattr(patch, name, value)
    root = tmp_path / "original-master"
    (root / PACKS).mkdir(parents=True)
    (root / PACKS / "conditions").write_bytes(original)
    (root / PACKS / "cards").write_bytes(b"cards")
    for number, tag in enumerate(TAGS):
        (root / tag).parent.mkdir(parents=True, exist_ok=True)
        (root / tag).write_text(json.dumps({"version": f"base-{number}", "masterTagPacks": [
            entry("Card", "cards", 5), entry("Condition", "conditions", len(original))]}))
    return SimpleNamespace(root=root, packs=root / PACKS, original=original, patched=patched)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def reopen(root, tag=TAGS[0]):
    facts = RuntimeFacts()
    return reopen_conditions(root / tag, root / PACKS, facts), facts.reopened_conditions


def files(root):
    """Every file below the folder, with the time of its last change."""
    return {str(path.relative_to(root)): (path.read_bytes(), path.stat().st_mtime_ns)
            for path in sorted(root.rglob("*")) if path.is_file()}


def test_every_language_gets_its_own_tag_with_the_same_patched_pack(small):
    before, versions = files(small.root), set()
    for name in TAGS:
        original = json.loads((small.root / name).read_text())
        tag, reopened = reopen(small.root, name)
        assert tag == (small.root / name).with_name(TAG_NAME) and reopened == REOPENED
        served = json.loads(tag.read_text())
        assert served["masterTagPacks"] == [original["masterTagPacks"][0], {
            **original["masterTagPacks"][1], "fileName": PACK_NAME, "downloadUrl": ""}]
        versions |= {served["version"], original["version"]}
    assert len(versions) == 2 * len(TAGS)
    assert (small.packs / PACK_NAME).read_bytes() == small.patched
    after = files(small.root)
    assert {name: after[name] for name in before} == before
    assert set(after) - set(before) == {f"{PACKS}/{PACK_NAME}", *(str(Path(name).with_name(TAG_NAME)) for name in TAGS)}


def test_a_later_start_keeps_the_copy_and_repairs_a_damaged_one(small):
    reopen(small.root)
    first = files(small.root)[f"{PACKS}/{PACK_NAME}"]
    assert reopen(small.root)[1] == REOPENED and files(small.root)[f"{PACKS}/{PACK_NAME}"] == first
    for damage in (b"", small.original, small.patched + b"x"):
        (small.packs / PACK_NAME).write_bytes(damage)
        assert reopen(small.root)[1] == REOPENED and (small.packs / PACK_NAME).read_bytes() == small.patched


def change_tag(root, edit):
    tag = json.loads((root / TAGS[0]).read_text())
    tag = edit(tag) or tag
    (root / TAGS[0]).write_text(tag if isinstance(tag, str) else json.dumps(tag))


CONDITION = 1
UNEXPECTED = {
    "another pack": lambda small: (small.packs / "conditions").write_bytes(small.original[::-1]),
    "a shorter pack": lambda small: (small.packs / "conditions").write_bytes(small.original[:-1]),
    "a longer pack": lambda small: (small.packs / "conditions").write_bytes(small.original + b"x"),
    "no pack": lambda small: (small.packs / "conditions").unlink(),
    "a link as pack": lambda small: (small.packs / "conditions").rename(small.packs / "real")
    and (small.packs / "conditions").symlink_to("real"),
    "a link as copy": lambda small: (small.packs / PACK_NAME).symlink_to("conditions"),
    "a folder as copy": lambda small: (small.packs / PACK_NAME).mkdir(),
    "a folder as tag": lambda small: (small.root / TAG_NAME).mkdir(),
    "a link as tag": lambda small: (small.root / TAG_NAME).symlink_to("master-tag.json"),
    "another size in the tag": lambda small: change_tag(
        small.root, lambda tag: tag["masterTagPacks"][CONDITION].update(fileSize=1)),
    "a path as name": lambda small: change_tag(
        small.root, lambda tag: tag["masterTagPacks"][CONDITION].update(fileName="../master/conditions")),
    "two condition tables": lambda small: change_tag(
        small.root, lambda tag: tag["masterTagPacks"].append(dict(tag["masterTagPacks"][CONDITION]))),
    "no condition table": lambda small: change_tag(small.root, lambda tag: tag["masterTagPacks"].pop()),
    "no version": lambda small: change_tag(small.root, lambda tag: tag.update(version="")),
    "no packs": lambda small: change_tag(small.root, lambda tag: {"version": "x"}),
    "a list as tag": lambda small: change_tag(small.root, lambda tag: [tag]),
    "a broken tag": lambda small: change_tag(small.root, lambda tag: "{"),
}


@pytest.mark.parametrize("case", UNEXPECTED)
def test_anything_unexpected_keeps_the_original_tag(small, case):
    UNEXPECTED[case](small)
    before = files(small.root)
    assert reopen(small.root) == (small.root / TAGS[0], frozenset())
    # A copy that was written before the tag failed is complete, and nothing names it.
    assert set(files(small.root)) - set(before) <= {f"{PACKS}/{PACK_NAME}"}
    assert {name: row for name, row in files(small.root).items() if name in before} == before


def test_damaged_pages_are_never_written(small, monkeypatch):
    monkeypatch.setitem(patch._PAGES, 1, base64.b85encode(b"x" * 16).decode())
    assert reopen(small.root) == (small.root / TAGS[0], frozenset()) and not (small.packs / PACK_NAME).exists()


@pytest.mark.parametrize("call", ["fsync", "replace"])
def test_a_full_disk_leaves_no_partial_file(small, monkeypatch, call):
    before = files(small.root)

    def fail(*_args):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(patch.os, call, fail)
    assert reopen(small.root) == (small.root / TAGS[0], frozenset()) and files(small.root) == before
    monkeypatch.undo()


def test_only_the_copy_of_another_app_version_is_removed(small):
    older = small.packs / "reopened-conditions-0123456789abcdef01234567.db"
    older.write_bytes(b"older")
    before = files(small.root)
    assert reopen(small.root)[1] == REOPENED and not older.exists()
    del before[f"{PACKS}/{older.name}"]
    assert before.items() <= files(small.root).items()


def test_the_leftover_of_a_stopped_start_is_replaced(small):
    (small.packs / ("." + PACK_NAME + ".part")).write_bytes(b"half")
    assert reopen(small.root)[1] == REOPENED
    assert (small.packs / PACK_NAME).read_bytes() == small.patched and not list(small.packs.glob(".*"))


def test_the_frozen_pages_are_whole_pages_of_the_pack():
    assert len(REOPENED) == 6 and patch.PACK_BYTES % patch.PAGE_BYTES == 0
    for number, text in patch._PAGES.items():
        assert 0 <= number < patch.PACK_BYTES // patch.PAGE_BYTES
        assert len(base64.b85decode(text.replace("\n", ""))) == patch.PAGE_BYTES


@pytest.mark.parametrize("media_mode", [False, True])
@pytest.mark.parametrize("installed", ["expected", "another"])
def test_the_running_server_lists_the_banners_only_with_the_patched_pack(small, tmp_path, monkeypatch, media_mode,
                                                                         installed):
    from feature_kit import Kit
    from idoly_local import app_runtime

    kit = Kit(tmp_path / "kit")
    root = kit.master.parent
    (root / "protocol").mkdir()
    (root / DESCRIPTOR).write_bytes((Path(__file__).resolve().parents[1] / "data" / DESCRIPTOR).read_bytes())
    small.root.rename(root / "original-master")
    small.root = root / "original-master"
    (small.root / "media-master-tag.json").write_bytes((small.root / TAGS[0]).read_bytes())
    if media_mode:
        kit.state.path.rename(root / "media-state.db")
        monkeypatch.setattr(import_module("idoly_local.media_runtime"), "prepare_media_profile", lambda *args: object())
    else:
        (root / "client-language.json").write_text('{"schema": 1, "language": "ko"}')
    if installed == "another":
        (small.root / PACKS / "conditions").write_bytes(small.original[::-1])
    applications, logs, application = [], [], import_module("idoly_local.application")

    class Application(application.Application):
        def __init__(self, *args, **options):
            applications.append((options["master_response"], options["runtime"]))
            super().__init__(*args, **options)
    monkeypatch.setattr(application, "Application", Application)
    app_runtime.start(root, "player", logs.append, grpc_port=0, asset_port=0, media_mode=media_mode,
                      download_missing_resources=False).stop()
    (response, facts), = applications
    tag = kit.schema.response_type("/api.Master/Get").FromString(response).masterTag
    served = next(pack for pack in tag.masterTagPacks if pack.type == "Condition")
    patched = installed == "expected" and not media_mode
    assert facts.reopened_conditions == (REOPENED if patched else frozenset())
    assert facts.language == ("ja" if media_mode else "ko")
    assert served.fileName == (PACK_NAME if patched else "conditions")
    assert served.downloadUrl.startswith("http://127.0.0.1:")
    assert served.downloadUrl.endswith("/master/" + served.fileName)
    assert (tag.version == ("base-0" if media_mode else "base-1")) == (not patched)  # The tag of the chosen language.
    assert any("가챠" in line for line in logs) == (installed == "another" and not media_mode)


# Real data: the pinned ServerData.zip and SQLCipher.

def seal(number, text, key, salt):
    """Encrypt one page as SQLCipher 4 does, with a nonce that depends on its text."""
    nonce = hashlib.sha256(number.to_bytes(4, "big") + text).digest()[:16]
    from Crypto.Cipher import AES
    body = AES.new(key, AES.MODE_CBC, nonce).encrypt(text) + nonce
    secret = hashlib.pbkdf2_hmac("sha512", key, bytes(byte ^ 0x3A for byte in salt), 2, 32)
    code = hmac.new(secret, body + (number + 1).to_bytes(4, "little"), hashlib.sha512).digest()
    return (salt if number == 0 else b"") + body + code


def frozen_pages(raw, key, schema, work):
    """Empty the six periods with SQLite and return the pages that this changes.

    SQLCipher draws random nonces, so every changed page is sealed again to give
    the same bytes each time. The version of the SQLite library in the header
    stays the original one for the same reason.
    """
    from Crypto.Cipher import AES
    from google.protobuf import message_factory
    from idoly_local.master_build import _sqlcipher_driver

    size = patch.PAGE_BYTES
    row_type = message_factory.GetMessageClass(schema.pool.FindMessageTypeByName("master.Condition"))
    copy = work / "edited.db"
    copy.write_bytes(raw)
    connection = _sqlcipher_driver()[0].connect(str(copy))
    connection.execute(f'PRAGMA key="x\'{key.hex()}\'"')
    for identity in sorted(REOPENED):
        saved = connection.execute("SELECT data FROM Condition WHERE Id=?", (identity,)).fetchone()[0]
        row = row_type.FromString(saved)
        assert len(row.settings) == 1 and [field.name for field, _value in row.settings[0].ListFields()] == ["term"]
        row.settings[0].term.Clear()
        row.settings[0].term.SetInParent()
        saved = row.SerializeToString(deterministic=True)
        connection.execute("UPDATE Condition SET data=? WHERE Id=?", (saved, identity))
    connection.commit()
    connection.close()
    edited = copy.read_bytes()
    assert len(edited) == len(raw)
    pages = {}
    for start in range(0, len(raw), size):
        old, new = raw[start:start + size], edited[start:start + size]
        if old == new:
            continue
        first = 16 if start == 0 else 0
        old, new = (AES.new(key, AES.MODE_CBC, page[-80:-64]).decrypt(page[first:-80]) for page in (old, new))
        if start == 0:
            new = new[:80] + old[80:84] + new[84:]  # Bytes 96 to 99 of the file.
        pages[start // size] = seal(start // size, new, key, raw[:16])
    return pages


def apply(raw, pages):
    raw = bytearray(raw)
    for number, page in pages.items():
        raw[number * patch.PAGE_BYTES:(number + 1) * patch.PAGE_BYTES] = page
    return bytes(raw)


def extract(archive, root):
    """The master folder of the pinned archive with its tags and Condition pack only, and the schema."""
    from idoly_local.schema import Schema
    with ZipFile(archive) as source:
        base = "data/original-master/"
        names = [name for name in source.namelist() if name.startswith(base) and name.endswith("master-tag.json")]
        for name in names:
            path = root / name.removeprefix(base)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(source.read(name))
        packs = {row["fileName"]: row for name in names for row in json.loads(source.read(name))["masterTagPacks"]
                 if row["type"] == "Condition"}
        (root / PACKS).mkdir(parents=True)
        for name in packs:
            (root / PACKS / name).write_bytes(source.read(f"{base}{PACKS}/{name}"))
        (root / "schema.pb").write_bytes(source.read("data/" + DESCRIPTOR))
    return packs, Schema.from_descriptor_set(root / "schema.pb")


@pytest.fixture
def pinned(tmp_path):
    archive = os.environ.get("IDOLY_LATEST_SERVER_DATA")
    if not archive:
        pytest.skip("Set IDOLY_LATEST_SERVER_DATA to the pinned latest ServerData.zip")
    pytest.importorskip("sqlcipher3")
    root = tmp_path / "original-master"
    packs, schema = extract(Path(archive), root)
    return SimpleNamespace(root=root, packs=packs, schema=schema)


def test_the_pinned_data_is_patched_in_all_languages_and_only_six_rows_differ(pinned):
    from idoly_local.master_build import _sqlcipher_driver
    from idoly_local.master_translation_build import read_master_rows
    (name, original), = pinned.packs.items()  # Six tags, both modes, one file.
    raw = (pinned.root / PACKS / name).read_bytes()
    for tag in TAGS:
        path, reopened = reopen(pinned.root, tag)
        assert path.name == TAG_NAME and reopened == REOPENED
    assert (pinned.root / PACKS / name).read_bytes() == raw
    driver, _version = _sqlcipher_driver()
    served = next(row for row in json.loads(path.read_text())["masterTagPacks"] if row["type"] == "Condition")
    before = read_master_rows(pinned.schema, driver, pinned.root / PACKS, original)
    after = read_master_rows(pinned.schema, driver, pinned.root / PACKS, served)
    assert len(before) == len(after) == 30_814
    changed = {old["id"]: (old, new) for old, new in zip(before, after) if old != new}
    assert set(changed) == REOPENED
    for old, new in changed.values():
        assert new["settings"][0]["term"] == {"nowAfter": "0", "nowBefore": "0"}
        new["settings"][0]["term"] = old["settings"][0]["term"]
        assert new == old
    connection = driver.connect(str(pinned.root / PACKS / PACK_NAME))
    connection.execute(f'PRAGMA key="x\'{served["cryptoKey"]}\'"')
    assert connection.execute("PRAGMA cipher_integrity_check").fetchall() == []
    connection.close()


def test_the_frozen_pages_are_exactly_the_described_edit(pinned, tmp_path):
    (name, original), = pinned.packs.items()
    raw = (pinned.root / PACKS / name).read_bytes()
    assert sha(raw) == patch.ORIGINAL_SHA256
    pages = frozen_pages(raw, bytes.fromhex(original["cryptoKey"]), pinned.schema, tmp_path)
    assert pages == {number: base64.b85decode(text.replace("\n", "")) for number, text in patch._PAGES.items()}
    assert sha(apply(raw, pages)) == patch.PATCHED_SHA256


def main(archive):
    with tempfile.TemporaryDirectory() as temporary:
        packs, schema = extract(Path(archive), Path(temporary) / "master")
        (name, original), = packs.items()
        raw = (Path(temporary) / "master" / PACKS / name).read_bytes()
        patch.PACK_BYTES = len(raw)
        pages = frozen_pages(raw, bytes.fromhex(original["cryptoKey"]), schema, Path(temporary))
    print(f'PACK_BYTES, PAGE_BYTES = {len(raw):_}, {patch.PAGE_BYTES}')
    print(f'ORIGINAL_SHA256 = "{sha(raw)}"\nPATCHED_SHA256 = "{sha(apply(raw, pages))}"\n_PAGES = {{')
    for number, page in pages.items():
        text = base64.b85encode(page).decode()
        print(f'    {number}: """\n' + "\n".join(textwrap.wrap(text, 116, break_on_hyphens=False)) + '\n""",')
    print("}")


if __name__ == "__main__":
    main(sys.argv[1])
