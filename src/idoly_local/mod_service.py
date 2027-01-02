# SPDX-License-Identifier: AGPL-3.0-or-later
"""The page of the 3D editor and what it asks of the server, for this device only.

The page itself changes the files; the server hands out originals, keeps the finished mods and
says which are on. A change is served at once. The client of the running game asks ``/revision``
every few seconds and lets the game fetch the changed rows of its list; an outfit that is already
on the screen stays until the game loads it again. docs/mods.md describes the routes.
"""
from __future__ import annotations

from contextlib import closing
import io
import json
from pathlib import Path
import re
import secrets
import sqlite3
import threading
import time
from urllib.parse import quote, unquote, urlsplit
from zipfile import ZIP_STORED, BadZipFile, ZipFile, ZipInfo

from google.protobuf import message_factory

from .master_pack_copy import _decrypt, _aes_cbc
from .client_master_patch import _read, _replace
from .mod_drafts import MAX_TEXT, DraftStore
from .mods import MAX_NOTE, MAX_OBJECT, MAX_OBJECTS, NAME, ModError, ModLayer, ModStore, _signature, need, original_name, plain_bundle
from .octo_cache import OctoCacheError
from .octo_manifest import OctoObject

ROUTE = "/client/mods"
MAX_ZIP, _FORMAT = 128 * 1024 * 1024, "idoly-mod"
_HOST = re.compile(r"(?:127\.0\.0\.1|localhost|\[::1\])(?::[0-9]{1,5})?\Z")
_TYPES = {"html": "text/html; charset=utf-8", "js": "text/javascript; charset=utf-8", "css": "text/css; charset=utf-8"}
_POLICY = "default-src 'none'; script-src 'self'; worker-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' blob: data:; base-uri 'none'; form-action 'none'"
# What the 3D view of the page needs besides the character: the shaders and two reflections of the dressing room.
# The iOS game has its shaders in Apple's form only, so both apps read the file of the Android game.
# Motions of the dressing room: one resting pose for each character, and those shared by a kind of personality.
# The dances of a song, one for each place on the stage, belong to no character.
DANCE = re.compile(r"mot_live_chr_cmn_([a-z0-9]+(?:-[a-z0-9]+)*)_([0-9]{2})_in\Z")
MOTION = re.compile(r"mot_(?:all_chr_[a-z0-9]+_idle-001_pose|dress_chr_cmn_(?:action-00[12]|change-001|changefinish-001)-[a-e]_in)\Z")
# What the page may hand to the app to be saved: a picture, several of them, or the model for a 3D program.
SHARED = ((b"\x89PNG\r\n\x1a\n", "image/png"), (b"PK\x03\x04", "application/zip"), (b"glTF\x02\0\0\0", "model/gltf-binary"), (b"Kaydara FBX Binary  \0", "application/octet-stream"))
LOOK = frozenset(("actor-shader", "t_evm_chr-all_cub_spclit_general-00", "t_evm_chr-eye_cub_spclit_general-00"))
_SHADERS = OctoObject("assetbundle", 202050, "tygZ4K", 1753149703396852, 4203983, "5d332eb1bfa9b87ddd158ba2a82c2ec3", "actor-shader")
PRESENT, STARTING = 10, 60  # Seconds: a game that has asked within the first is running, and after the second it has started.
AGAIN = 30  # Seconds after a change was sent, in which a game that did not get it may ask once more.
_CONFLICTS, _MISSING = {"mod_too_many"}, {"mod_unknown", "mod_original_unknown"}


def read_zip(raw):
    """The mod in a ZIP file: a description and complete bundles. Nothing in it is ever run."""
    need(0 < len(raw) <= MAX_ZIP, "mod_size_limit")
    try:
        with ZipFile(io.BytesIO(raw)) as archive:
            files = {info.filename: info for info in archive.infolist()}
            need("mod.json" in files and len(files) == len(archive.infolist()) and len(files) <= MAX_OBJECTS + 1, "mod_invalid")
            need(files["mod.json"].file_size <= 2 * MAX_NOTE, "mod_invalid")
            row = json.loads(archive.read("mod.json").decode("utf-8"))
            need(type(row) is dict and row.get("format") == _FORMAT and row.get("version") == 1
                 and set(row) <= {"format", "version", "name", "platform", "objects", "note"} and type(row.get("objects")) is list, "mod_invalid")
            need(all(type(name) is str and NAME.match(name) for name in row["objects"]), "mod_object_unsupported")
            need(set(files) == {"mod.json", *(name + ".bundle" for name in row["objects"])}, "mod_invalid")
            need(all(info.file_size <= MAX_OBJECT and not info.flag_bits & 1 for info in files.values()), "mod_size_limit")
            return row, [(name, archive.read(name + ".bundle")) for name in row["objects"]]
    except (BadZipFile, UnicodeDecodeError, json.JSONDecodeError, RecursionError, NotImplementedError, EOFError, KeyError):
        raise ModError("mod_invalid") from None


def write_zip(row, read):
    buffer = io.BytesIO()
    with ZipFile(buffer, "w", ZIP_STORED) as archive:
        head = {"format": _FORMAT, "version": 1, "name": row["name"], "platform": row["platform"],
                "objects": [item["name"] for item in row["objects"]], "note": row["note"]}
        archive.writestr(ZipInfo("mod.json"), json.dumps(head, ensure_ascii=False, sort_keys=True))
        for name in head["objects"]:
            archive.writestr(ZipInfo(name + ".bundle"), read(name))
    return buffer.getvalue()


def installed_rows(master_dir, table):
    """The rows of the server's own table, with the guests of the viewing account."""
    from .gameplay import _Catalog
    return _Catalog(master_dir).rows(table, required=True)


def pack_names(schema, tag_path, pack_dir, table, plain, aes_cbc=None):
    """The names of a table in the language of the game: the public tables of the server are Japanese."""
    tag = json.loads(_read(Path(tag_path), 512 * 1024).decode("utf-8"))
    entry = next(pack for pack in tag["masterTagPacks"] if pack["type"] == table)
    need(Path(entry["fileName"]).name == entry["fileName"], "mod_invalid")
    _replace(plain, _decrypt(_read(Path(pack_dir) / entry["fileName"], 4 * 1024 * 1024), bytes.fromhex(entry["cryptoKey"]), aes_cbc or _aes_cbc))
    try:
        message = message_factory.GetMessageClass(schema.pool.FindMessageTypeByName("master." + table))
        with closing(sqlite3.connect(plain)) as database:
            return {row.id: row.name for row in (message.FromString(raw) for raw, in database.execute(f'SELECT "data" FROM "{table}"'))}
    finally:
        plain.unlink(missing_ok=True)


class ModService:
    """``tables`` and ``names`` are called with a table when the page first asks for the outfits."""

    def __init__(self, root, platform, *, tables, names=None, log=None, beside=False):
        self.beside = beside  # Whether the tables of this run can have outfits beside the originals: only the viewing account has them.
        self.store, self.platform, self.language = ModStore(root), platform, "ja"
        self.drafts = DraftStore(root)
        self.layer = ModLayer(self.store, platform)
        self.gateway, self._tables, self._names, self._log = None, tables, names, log or (lambda text: None)
        self._catalog, self._shared, self._lock = None, None, threading.Lock()
        self._change, self._asked, self._since, self._sent = threading.Lock(), None, None, (None, 0)

    def attach(self, gateway, language):
        """Take the finished list of files, after ``layer`` has changed it."""
        self.gateway, self.language = gateway, language
        if gateway is not None:
            try:
                self.layer.tidy(gateway.cache.root)
            except OSError:
                self._log("이전 의상 모드의 사본을 정리하지 못했습니다.")
        if self.layer.active:
            self._log(f"의상 모드 적용: 파일 {len(self.layer.active)}개")
        if self.layer.skipped:
            self._log(f"의상 모드의 파일 {len(self.layer.skipped)}개는 이 게임 자료에 없어 적용하지 않았습니다.")

    def apply(self):
        """Serve the mods as they are now. When that fails, they wait for the next start of the server."""
        if not getattr(self.gateway, "manifest", None) or not hasattr(self.gateway.manifest, "change"):
            return
        with self._change:
            try:
                if self.layer.refresh(self.gateway.manifest):
                    self._log(f"의상 모드를 바꿨습니다: 파일 {len(self.layer.active)}개")
            except (OSError, ValueError):
                self._log("의상 모드의 변경은 다음 시작 때 적용됩니다.")

    def _live(self):
        """How far the last change is: ``idle`` without one, ``waiting`` for a game, ``sent`` to a running one, or ``done``."""
        manifest = self.gateway.manifest if self.gateway is not None else None
        if not getattr(manifest, "changed", False):
            return "idle"
        if manifest.delivered == manifest.revision:
            return "done"
        return "sent" if self._started() and time.monotonic() - self._asked < PRESENT else "waiting"

    def _started(self):
        """Whether the game has read its list already. One that starts now does that by itself.

        The game may be older than this server, which starts again without it when a setting changes.
        """
        return self._asked is not None and (self.gateway.manifest.delivered is not None or self._asked - self._since > STARTING)

    def revision(self):
        """For the client of the game: the number of the list that it should fetch now, otherwise 0."""
        now = time.monotonic()
        if self._asked is None or now - self._asked > PRESENT:
            self._since = now
        self._asked = now
        live, wanted = self._live(), getattr(self.gateway.manifest, "revision", 0)
        if live == "sent":
            return wanted
        if live != "done":
            return 0
        # Sent is not yet received: the connection may have broken. A client whose game holds this list does nothing.
        if self._sent[0] != wanted:
            self._sent = wanted, now
        return wanted if now - self._sent[1] < AGAIN else 0

    def status(self):
        rows = self.store.rows()
        wanted = [row for row in rows if row["enabled"] and row["platform"] == self.platform]
        return {"platform": self.platform, "language": self.language, "available": self.gateway is not None,
                "active": self.layer.active, "skipped": self.layer.skipped,
                "restart": _signature(wanted) != _signature(self.layer.rows) or self.beside and self.layer.outdated,
                "live": self._live(), "beside": self.beside, "drafts": self.drafts.rows(),
                "mods": [{**row, "objects": [{"name": item["name"], "bytes": item["bytes"]} for item in row["objects"]]} for row in reversed(rows)]}

    def _names_of(self, table):
        if self._names is None:
            return {}
        try:
            return self._names(table)
        except Exception:  # Also those of a platform's AES. The Japanese names are always there.
            self._log("의상 이름의 번역을 읽지 못해 일본어 이름을 보여 줍니다.")
            return {}

    def catalog(self):
        """Every character, outfit and hair of the installed game that has a 3D file."""
        with self._lock:
            if self._catalog is None:
                need(self.gateway is not None, "mod_resources_missing")
                self._catalog = self._make_catalog(self.catalog_files())
            return self._catalog

    def _make_catalog(self, files):
        people, hairs = {row["id"]: row for row in self._tables("Character")}, {row["id"]: row for row in self._tables("Hair")}
        costumes, words = self._tables("Costume"), {table: self._names_of(table) for table in ("Character", "Costume", "Hair")}
        name = lambda table, row: words[table].get(row["id"]) or row["name"]
        faces = {match[1] for file in files if (match := re.match(r"mdl_chr_(.+)_face\Z", file))}
        characters, bodies, heads, skins = {}, {}, {}, {}
        for row in sorted(costumes, key=lambda row: (row["order"], row["id"])):
            person, hair, asset = people.get(row["characterId"]), hairs.get(row["defaultHairId"]), row["bodyAssetId"]
            if person is None or asset in bodies or f"mdl_chr_{asset}_body" not in files or original_name(f"mdl_chr_{asset}_body"):
                continue
            key = person["assetId"]
            base = key + "-base-00"
            head = hair["hairAssetId"] if hair and f"mdl_chr_{hair['hairAssetId']}_hair" in files else base
            characters.setdefault(key, {"id": key, "name": name("Character", person), "color": person.get("color") or "888888",
                                        "face": hair["faceAssetId"] if hair and hair["faceAssetId"] in faces else base, "order": person.get("order", 0),
                                        "motion": "abcde"[(person.get("personalityType") or 1) - 1:][:1] or "a", "rest": f"mot_all_chr_{key}_idle-001_pose" in files})
            bodies[asset] = {"asset": asset, "character": key, "name": name("Costume", row), "hair": head,
                             "thumb": f"img_cos_thumb_{asset}" in files}
        for row in sorted(hairs.values(), key=lambda row: (row["order"], row["id"])):
            person, asset = people.get(row["characterId"]), row["hairAssetId"]
            if person is not None and asset not in heads and person["assetId"] in characters and f"mdl_chr_{asset}_hair" in files and not original_name(f"mdl_chr_{asset}_hair"):
                heads[asset] = {"asset": asset, "character": person["assetId"], "name": name("Hair", row), "thumb": f"img_hair_thumb_{asset}" in files}
        for row in sorted(hairs.values(), key=lambda row: (row["hairAssetId"] != row["faceAssetId"], row["order"], row["id"])):  # A face has no name or picture: those of a hair with it.
            person, hair, asset = people.get(row["characterId"]), heads.get(row["hairAssetId"]), row["faceAssetId"]
            if person is not None and hair and hair["character"] == person["assetId"] and asset in faces and asset not in skins and not original_name(f"mdl_chr_{asset}_face"):
                skins[asset] = {"asset": asset, "character": person["assetId"], "name": hair["name"], "hair": hair["asset"], "thumb": hair["thumb"]}
        return {"characters": sorted(characters.values(), key=lambda row: (row["order"], row["id"])), "bodies": list(bodies.values()), "hairs": list(heads.values()), "faces": list(skins.values()),
                "dances": self._dances(files)}

    def _dances(self, files):
        """The songs of the game with a dance. A 360° LIVE has one of its own beside that of the song."""
        places = {}
        for song, place in sorted(match.groups() for file in files if (match := DANCE.match(file))):
            places.setdefault(song, []).append(place)
        if not places:
            return []
        words, rows = self._names_of("Music"), sorted(self._tables("Music"), key=lambda row: (row["order"], row["id"]))
        # Versions for other singers have rows of their own and the same dance.
        return [{"id": song, "name": words.get(row["id"]) or row["name"], "round": song != row["assetId"], "places": places.pop(song)}
                for row in rows if row["assetId"] for song in (row["assetId"], row["assetId"] + "-360") if song in places]

    def original(self, name):
        """The untouched file of the game, also while a mod replaces it. It is fetched once when it is missing."""
        need(type(name) is str and (NAME.match(name) or MOTION.match(name) or DANCE.match(name) or name in LOOK), "mod_object_unsupported")
        need(self.gateway is not None, "mod_resources_missing")
        record = _SHADERS if name == _SHADERS.name else self.layer.originals.get(name) or next(
            (record for record in self.gateway.manifest.objects.values() if record.kind == "assetbundle" and record.name == name), None)
        need(record is not None, "mod_original_unknown")
        need(record.size <= MAX_OBJECT, "mod_size_limit")
        try:
            with self.gateway.cache.open_verified(record) as stream:
                raw = plain_bundle(stream.read(), name)
        except OctoCacheError:
            raise ModError("mod_original_missing") from None
        need(raw.startswith(b"UnityFS\0"), "mod_bundle_invalid")
        return raw

    # ---- HTTP ----

    def _reply(self, handler, status, body, content_type="application/json; charset=utf-8", headers=()):
        handler.send_response(status)
        for key, value in (("Content-Type", content_type), ("Content-Length", str(len(body))), ("Cache-Control", "no-store"),
                           ("X-Content-Type-Options", "nosniff"), ("Cross-Origin-Resource-Policy", "same-origin"), *headers):
            handler.send_header(key, value)
        handler.end_headers()
        handler.wfile.write(body)

    def _json(self, handler, value, status=200):
        self._reply(handler, status, json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode())

    def _fail(self, handler, code):
        self._json(handler, {"error": code}, 404 if code in _MISSING else 409 if code in _CONFLICTS else 503 if code == "mod_resources_missing" else 400)

    def _own(self, handler, *, change):
        """Only a page of this server on this device; another site cannot send the header without asking first."""
        return (handler._loopback() and _HOST.match(handler.headers.get("Host", "")) is not None
                and (not change or handler.headers.get("X-Idoly-Mods") == "1"))

    def get(self, handler):
        path = urlsplit(handler.path).path
        if not self._own(handler, change=False):
            self._json(handler, {"error": "loopback_required"}, 403)
            return
        parts = [unquote(part) for part in path[len(ROUTE):].split("/")[1:]]
        try:
            if parts[:1] == ["app"] and len(parts) == 2:
                from .mod_editor_page import page
                file = parts[1] or "index.html"
                body = page().get(file)
                if body is None:
                    self._json(handler, {"error": "not_found"}, 404)
                else:
                    self._reply(handler, 200, body, _TYPES[file.rsplit(".", 1)[-1]], (("Content-Security-Policy", _POLICY),))
            elif parts in ([], [""]):
                self._json(handler, self.status())
            elif parts == ["revision"]:
                self._json(handler, {"revision": self.revision()})
            elif parts == ["catalog"]:
                self._json(handler, self.catalog())
            elif parts[0] == "original" and len(parts) == 2:
                self._reply(handler, 200, self.original(parts[1]), "application/octet-stream")
            elif parts[0] == "item" and len(parts) == 3:
                self._reply(handler, 200, self.store.read(parts[1], parts[2]), "application/octet-stream")
            elif parts[0] == "draft" and len(parts) == 2:
                self._json(handler, self.drafts.read(parts[1]))
            elif parts[0] == "draft" and len(parts) == 3:
                self._reply(handler, 200, self.drafts.file(parts[1], parts[2]), "application/octet-stream")
            elif parts[0] == "export" and len(parts) == 2:
                row = next((row for row in self.store.rows() if row["id"] == parts[1]), None)
                need(row is not None, "mod_unknown")
                name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", row["name"]).strip(" .") or "mod"
                self._reply(handler, 200, write_zip(row, lambda file: self.store.read(row["id"], file)), "application/zip",
                            (("Content-Disposition", f"attachment; filename=\"idoly-mod-{row['id']}.zip\"; filename*=UTF-8''{quote(name + '.zip')}"),))
            elif parts[0] == "backup" and len(parts) == 2:
                rows = {row["id"]: row for row in self.store.rows()}
                chosen = [key for key in dict.fromkeys(parts[1].split(",")) if key]
                need(bool(chosen) and all(key in rows for key in chosen), "mod_unknown")
                buffer = io.BytesIO()
                with ZipFile(buffer, "w", ZIP_STORED) as archive:  # One ZIP of the mod's own ZIPs, which the page reads back one by one.
                    for number, key in enumerate(chosen, 1):
                        row = rows[key]
                        name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", row["name"]).strip(" .") or "mod"
                        archive.writestr(ZipInfo(f"{number:02d} {name}.zip"), write_zip(row, lambda file, row=row: self.store.read(row["id"], file)))
                self._reply(handler, 200, buffer.getvalue(), "application/zip",
                            (("Content-Disposition", f"attachment; filename=\"idoly-mods-{len(chosen)}.zip\""),))
            elif parts[0] == "share" and len(parts) == 2 and self._shared is not None and parts[1] == self._shared[0]:
                self._reply(handler, 200, self._shared[1], self._shared[2], (("Content-Disposition", "attachment"),))
            else:
                self._json(handler, {"error": "not_found"}, 404)
        except ModError as error:
            self._fail(handler, error.code)
        except (OSError, ValueError, KeyError):
            self._fail(handler, "mod_storage_failed")

    def post(self, handler):
        size = handler.headers.get("Content-Length", "")
        if not self._own(handler, change=True):
            self._json(handler, {"error": "loopback_required"}, 403)
            return
        if handler.headers.get("Transfer-Encoding") is not None or not re.fullmatch(r"[0-9]{1,10}", size):
            self._json(handler, {"error": "content_length_required"}, 411)
            return
        whole, picture = handler.path == ROUTE + "/add", handler.path == ROUTE + "/share"
        draft, part = handler.path == ROUTE + "/draft", re.fullmatch(re.escape(ROUTE) + r"/draft/([0-9a-f]{16})/file", handler.path)
        if int(size) > (MAX_ZIP if whole else MAX_OBJECT if picture or part else MAX_TEXT if draft else 4096):
            handler.close_connection = True  # The body stays unread.
            self._json(handler, {"error": "mod_size_limit"}, 413)
            return
        raw = handler._body_bytes(int(size))
        if raw is None:
            self._json(handler, {"error": "mod_upload_incomplete"}, 400)
            return
        try:
            if picture:  # The apps save a file from an address, so a file of the page waits here, one at a time.
                kind = next((kind for start, kind in SHARED if raw.startswith(start)), None)
                need(kind is not None, "mod_invalid")
                self._shared = secrets.token_hex(8), raw, kind
                self._json(handler, {"path": "share/" + self._shared[0]})
                return
            if whole:
                row, objects = read_zip(raw)
                need(row.get("platform") == self.platform, "mod_platform_differs")
                known = self.catalog_files()
                need(all((original_name(name) or name) in known for name, _ in objects), "mod_original_unknown")
                saved = self.store.add(row.get("name"), self.platform, objects, row.get("note"))
                self.apply()
                self._json(handler, {"id": saved["id"], **self.status()})
                return
            if part:
                self._json(handler, {"file": self.drafts.keep(part[1], raw)})
                return
            row = json.loads(raw.decode("utf-8"))
            need(type(row) is dict, "mod_invalid")
            if draft or handler.path == ROUTE + "/draft/remove" and set(row) == {"id"}:
                self.drafts.save(row) if draft else self.drafts.remove(row["id"])
                self._json(handler, {"drafts": self.drafts.rows()})
                return
            if handler.path == ROUTE + "/enable" and set(row) == {"id", "enabled"}:
                self.store.enable(row["id"], row["enabled"])
            elif handler.path == ROUTE + "/remove" and set(row) == {"id"}:
                self.store.remove(row["id"])
            else:
                self._json(handler, {"error": "not_found"}, 404)
                return
            self.apply()
            self._json(handler, self.status())
        except ModError as error:
            self._fail(handler, error.code)
        except (OSError, ValueError, RecursionError):
            self._fail(handler, "mod_storage_failed")

    def catalog_files(self):
        need(self.gateway is not None, "mod_resources_missing")
        return {record.name for record in self.gateway.manifest.objects.values() if record.kind == "assetbundle"}


def handles(target):
    path = unquote(urlsplit(target).path)
    return path == ROUTE or path.startswith(ROUTE + "/")
