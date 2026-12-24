"""The goods case: five cases, five sets, songs, photos and the free catalogue of goods.

The player gets goods from the catalogue, puts them into a case in the editor of
the game, saves the case with a preview and photographs it. The original server
also showed the cases of other players, sold goods for medals and gave rewards
for likes. None of that exists here: the gallery answers truthfully that there
is nobody, and nothing pays for a like. See docs/goods-case.md.

``showcase_layout.py`` checks how the goods stand. Pictures and photos go
through the shared steps of ``photo_create.py``: the first preview of a case takes
one of the reserved picture ids, and every later one replaces the picture under
the same id (0x4448f70).
"""
from __future__ import annotations

import base64
from collections import Counter
import hashlib
import unicodedata
import zlib

from . import grants
from .feature_context import Feature
from .grants import Resource, write_results
from .periods import Period, jst_date
from .photo_create import PhotoCreation, Scene, Shot
from .rpc import RpcCode, RpcFailure
from .runtime_facts import Text
from .showcase_layout import EMPTY, check_goods, check_layout, read, write

# ---- Local rules: no source has them. Change them here, and in docs/goods-case.md. ----
CASES, SETS = 5, 5  # The original condition below proves a fifth case; the number of sets is a guess.
CASE_CONDITIONS = {5: "cd-showcase-005-view"}
COPIES = 10  # Of each kind of goods, once and for all. The original catalogue took medals that nothing gives here.
TAGS = 3  # How many hashtags a case shows: those of most of its goods. The game itself sends none.
# All frames, and every song that is out, belong to the account with the first look at the page.
SHOP, SHOP_COLORS = "shop_top_goods", ("7DBBE8", "3F86BF")
TEXTS = {
    "shop": Text("グッズカタログ", "굿즈 카탈로그", "Goods Catalogue"),
    "goods": Text("無料です。1種類につき10個まで受け取れます。", "무료입니다. 한 종류에 10개까지 받을 수 있습니다.",
                  "Free, up to 10 of each kind."),
    "case": Text("ケース{}", "케이스 {}", "Case {}"),
    "set": Text("マイセット{}", "마이 세트 {}", "Set {}"),
}
# ----------------------------------------------------------------------------------------

_TOP, _SAVE, _DETAIL, _SAVE_SET, _DELETE_SET, _APPLY_SET, _RENAME_SET, _CHECK_PREVIEW, _CHECK, _CREATE = (
    "/api.Showcase/" + name for name in (
        "Top", "Save", "SaveDetail", "SaveMyset", "DeleteMyset", "ApplyMyset", "RenameMyset", "CheckThumbnailShooting",
        "CheckShooting", "CreatePhoto"))
# The pages of other players. All of them take an empty list as an empty page or a short notice (0x442e0ec, 0x4467fa4).
_VISITS = frozenset("/api.Showcase/" + name for name in (
    "GalleryTop", "SearchFriendRecommendList", "SearchHashtagList", "Get"))
_ITEMS, _BUY = "/api.Shop/ListItem", "/api.Shop/Purchase"
_ANSWERED = _VISITS | {_TOP, _SAVE, _DETAIL, _SAVE_SET, _DELETE_SET, _APPLY_SET, _RENAME_SET, _CHECK_PREVIEW, _CHECK,
                       _CREATE, _ITEMS, _BUY}  # Not Like and Display, which need the case of another player.
_MASTERS = ("ShowcaseToy", "ShowcaseFrame", "ShowcaseMusic", "ShowcaseHashtag", "ShowcaseSetting", "FunctionLock",
            "Condition", "Music", "Item", "Character")
_DOCUMENT = "showcase"
_LOCK = 40  # FunctionLockType_Showcase
_GALLERY_TUTORIAL = 43  # Starts on the first page (0x4492638) and leaves only the button to the other players.
_SHOP_TYPE = 1003  # DefaultShowcaseToyShop. The page looks for one and fails without it.
_ITEM = "shop_item_"  # Before the identity of the goods.
_EVENT = "グッズケース"  # The eventName of a photo, Japanese in every language like those of the other scenes.


def _fail(reason, code=RpcCode.FAILED_PRECONDITION):
    raise RpcFailure(code, "Local goods case: " + reason)


def check_showcase(document) -> None:
    """Refuse layouts that this version, or the editor of the game, could not read."""
    if document.get("version") != 1 or set(document) != {"version", "cases", "sets"}:
        raise ValueError("unknown goods cases")
    for name, most in (("cases", CASES), ("sets", SETS)):
        layouts = document[name]
        if type(layouts) is not dict or not set(layouts) <= {str(number) for number in range(1, most + 1)}:
            raise ValueError("unknown goods case")
        for layout in layouts.values():
            check_layout(layout)


def _row(rows, number):
    return next((row for row in rows if row.number == number), None)


def _text(text, limit, what, *, blank=False):
    """Refuse what the fields of the game do not send. It counts a text in UTF-16 units."""
    if (not blank and not text.strip() or len(text.encode("utf-16-le", "surrogatepass")) // 2 > limit
            or any(unicodedata.category(char) == "Cc" and not (blank and char in "\r\n\t") for char in text)):
        _fail("this " + what + " is empty, too long or has control characters", RpcCode.INVALID_ARGUMENT)
    return text


class Showcases(Feature):
    """For /api.Showcase/* and the shop of its goods."""

    documents = {_DOCUMENT: check_showcase}

    def __init__(self, context):
        super().__init__(context)
        # An older payload lacks some of them, and a reduced protocol the requests.
        self._complete = (_TOP in context.schema.methods and context.master_dir is not None
                          and context.catalog.available(*_MASTERS))
        self._changes = {_DETAIL: self._save_detail, _SAVE_SET: self._save_set, _DELETE_SET: self._delete_set,
                         _RENAME_SET: self._rename_set}
        self._names, self._offers = None, {}

    # Requests.

    def handle(self, path, plain, request_id):
        if not self._complete or path not in _ANSWERED:
            return None
        if path in (_ITEMS, _BUY):
            return self._shop(path, plain, request_id)
        if path in _VISITS:
            return self._visits(path, plain)
        if path == _APPLY_SET:
            return self._apply_set(path, plain)
        if path in self._changes:
            # The game names all of them. A repeated one would be harmless, but its reply would lack the rows.
            return self.context.mutate(path, plain, self._changes[path], request_id=request_id,
                                       receipt=request_id is not None)
        photos = self.context.feature(PhotoCreation)
        if path == _TOP:
            reply = photos.open_scene(path, plain, self._top, shooting=False)
        elif path == _SAVE:
            reply = photos.save_preview(path, plain, request_id, self._new_preview, self._save)
        elif path == _CHECK_PREVIEW:  # Its picture replaces the preview, and no request follows (0x448e630).
            reply = photos.open_scene(path, plain, self._check_preview, shooting=False)
        elif path == _CHECK:
            reply = photos.open_scene(path, plain, self._scene)
        else:
            reply = photos.create_photos(path, plain, request_id, lambda request: [
                Shot(row.assetId, row.itemId, row.mainCharacterId) for row in request.createPhotoParams], self._scene)
        if reply is None:
            _fail("this game client cannot save the picture of a case")
        return reply

    def fill_home(self, home, snapshot):
        """For the marks of the menu: a case that was never opened, and a catalogue that was never seen (0x440cc88)."""
        pictures, now_ms = self.context.runtime.photo_pictures, self.context.now_ms()
        if self._complete and pictures is not None and pictures.ready and self._open(snapshot, now_ms):
            home.unlockedShowcaseNumbers.extend(self._cases(snapshot, now_ms))
            home.showcaseToyShopIds.append(SHOP)
            home.notiShowcaseShopItem.shopId = SHOP

    def on_login(self, tx, login):
        if self._complete and not tx.snapshot.HasField("showcaseLike"):
            self._like_count(tx)

    @staticmethod
    def _like_count(tx):
        """The client reads this row without asking whether it is there: on Home (0x442e450) and on the first page
        (0x4491568), which would not open. An account from the very start of the official game may lack it. Nobody
        can be liked here, so it stays as it is; without 30 hearts Home does not show its button to the gallery.
        """
        tx.snapshot.showcaseLike.SetInParent()
        tx.touch(tx.snapshot.showcaseLike)

    # What is open.

    def _open(self, snapshot, now_ms) -> bool:
        return self.context.conditions.function_open(_LOCK, snapshot, now_ms)

    def _require_open(self, snapshot, now_ms):
        if not self._open(snapshot, now_ms):
            _fail("it opens after area 12")

    def _cases(self, snapshot, now_ms) -> list[int]:
        return [number for number in range(1, CASES + 1)
                if self.context.conditions.satisfied(CASE_CONDITIONS.get(number, ""), snapshot, now_ms)]

    def _songs(self, now_ms) -> list[str]:
        """The songs of the original list that are out, in its order."""
        musics = self.context.catalog.ids("Music", required=True)
        return [row["musicId"] for row in sorted(self.context.catalog.rows("ShowcaseMusic", required=True),
                                                 key=lambda row: row["order"])
                if row["musicId"] in musics and int(musics[row["musicId"]]["releaseTime"]) <= now_ms]

    def _setting(self) -> dict:
        return self.context.catalog.rows("ShowcaseSetting", required=True)[0]

    def _default_name(self, kind, number) -> str:
        """Also saved with a new row: the client would show an empty saved name (0x443b734)."""
        return self.context.runtime.text(TEXTS[kind]).format(number)

    # The first page.

    def _top(self, tx):
        """The page keeps this reply for all of its screens.

        The client does not name the request, so a lost reply cannot be repeated.
        Every row that a first call brings is therefore sent each time.
        """
        self._require_open(tx.snapshot, tx.now_ms)
        snapshot, response = tx.snapshot, tx.response
        songs, owned = self._songs(tx.now_ms), {row.showcaseMusicId for row in snapshot.showcaseMusics}
        if new := [song for song in songs if song not in owned]:
            self.context.grants.grant(tx, [Resource(grants.SHOWCASE_MUSIC, song, 1) for song in new])
        tutorial = next((row for row in snapshot.tutorials if row.tutorialType == _GALLERY_TUTORIAL), None)
        if tutorial is None:
            tutorial = snapshot.tutorials.add(tutorialType=_GALLERY_TUTORIAL)
        tutorial.step = max(tutorial.step, 1)
        self._like_count(tx)
        tx.touch(tutorial, *snapshot.showcaseMusics, *snapshot.showcases, *snapshot.showcaseMysets)

        color, background = SHOP_COLORS
        shop = response.shops.add(id=SHOP, type=_SHOP_TYPE, name=self.context.runtime.text(TEXTS["shop"]), order=1,
                                  colorCode=color, backgroundColorCode=background, resetTimingType=Period.NEVER)
        shop.noticeInfo.SetInParent()  # The screens read none, but the official reply is said to have one always.
        layouts, open_cases = self._document(tx)["cases"], self._cases(snapshot, tx.now_ms)
        for number in range(1, CASES + 1):
            case = response.showcaseInfos.add(
                number=number, defaultName=self._default_name("case", number),
                unlockConditionId=CASE_CONDITIONS.get(number, ""), isUnlocked=number in open_cases)
            write(layouts.get(str(number), EMPTY), case.layoutInfo)
        for number in range(1, SETS + 1):
            response.mysetInfos.add(number=number, defaultName=self._default_name("set", number))
        for frame in sorted(self.context.catalog.rows("ShowcaseFrame", required=True), key=lambda row: row["order"]):
            response.frameInfos.add(id=frame["id"], isUnlocked=True)
        response.showcaseMusicIds.extend(songs)

    # Cases.

    @staticmethod
    def _document(tx) -> dict:
        return tx.load(_DOCUMENT) or {"version": 1, "cases": {}, "sets": {}}

    def _case(self, tx):
        """The saved row of the asked case, or a new one."""
        self._require_open(tx.snapshot, tx.now_ms)
        number = tx.request.number
        if number not in self._cases(tx.snapshot, tx.now_ms):
            _fail("this case does not exist or is not open", RpcCode.INVALID_ARGUMENT)
        row = _row(tx.snapshot.showcases, number)
        if row is None:
            row = tx.snapshot.showcases.add(number=number, name=self._default_name("case", number), isOpen=True,
                                            showcaseFrameId=self._setting()["showcaseFrameDefaultId"])
        return row

    def _layout(self, tx) -> dict:
        """The layout of a request for its frame, or a refusal that leaves everything as it was."""
        frame = self.context.catalog.ids("ShowcaseFrame", required=True).get(tx.request.frameId)
        if frame is None or not tx.request.HasField("layoutInfo"):
            _fail("a known frame and a layout are required", RpcCode.INVALID_ARGUMENT)
        layout = read(tx.request.layoutInfo)
        try:
            check_layout(layout)
            check_goods(layout, self.context.catalog.ids("ShowcaseToy", required=True),
                        {row.showcaseToyId: row.amount for row in tx.snapshot.showcaseToys},
                        frame["showcaseToyPutCountLimit"])
        except ValueError as error:
            _fail(str(error), RpcCode.INVALID_ARGUMENT)
        return layout

    def _new_preview(self, request) -> str:
        """The reserved id of a first preview; empty when the picture has replaced the one of the case.

        A game that never saw the reply to its first save names the same id again.
        """
        row = _row(self.context.read().showcases, request.number) if request.assetId else None
        return "" if row is not None and row.thumbnailAssetId == request.assetId else request.assetId

    def _save(self, tx):
        row, layout = self._case(tx), self._layout(tx)
        row.thumbnailAssetId = tx.request.assetId or row.thumbnailAssetId
        if not row.thumbnailAssetId:
            _fail("the first save of a case needs a preview", RpcCode.INVALID_ARGUMENT)
        row.showcaseFrameId = tx.request.frameId
        del row.hashTagIds[:]
        row.hashTagIds.extend(self._tags(layout))
        tx.touch(row)
        document = self._document(tx)
        document["cases"][str(row.number)] = layout
        tx.store(_DOCUMENT, document)

    def _tags(self, layout) -> list[str]:
        catalog = self.context.catalog
        toys, tags = (catalog.ids(table, required=True) for table in ("ShowcaseToy", "ShowcaseHashtag"))
        counts = Counter()
        for _number, toy, count in layout["goods"]:
            counts.update({tag: count for tag in toys[toy]["hashTagIds"] if tag in tags})
        return sorted(counts, key=lambda tag: (-counts[tag], tags[tag]["number"]))[:TAGS]

    def _save_detail(self, tx):
        """Also before the first save of the layout: the sheet opens from the editor of a new case (0x44540a8)."""
        row, request, setting = self._case(tx), tx.request, self._setting()
        name = _text(request.name, setting["showcaseDetailNameLimit"], "name")
        comment = _text(request.comment, setting["showcaseDetailDescriptionLimit"], "comment", blank=True)
        if request.musicId and all(song.showcaseMusicId != request.musicId for song in tx.snapshot.showcaseMusics):
            _fail("the account does not have this song")
        row.name, row.comment, row.musicId, row.isOpen = name, comment, request.musicId, request.isOpen
        tx.touch(row)

    # Sets.

    def _set(self, tx, *, create=True):
        self._require_open(tx.snapshot, tx.now_ms)
        number = tx.request.number
        if not 1 <= number <= SETS:
            _fail("there is no such set", RpcCode.INVALID_ARGUMENT)
        row = _row(tx.snapshot.showcaseMysets, number)
        if row is None and create:
            row = tx.snapshot.showcaseMysets.add(number=number, name=self._default_name("set", number))
        return row

    def _save_set(self, tx):
        row, layout = self._set(tx), self._layout(tx)
        row.showcaseFrameId, row.isSave = tx.request.frameId, True
        tx.touch(row)
        document = self._document(tx)
        document["sets"][str(row.number)] = layout
        tx.store(_DOCUMENT, document)

    def _rename_set(self, tx):
        row = self._set(tx)
        row.name = _text(tx.request.name, self._setting()["ShowcaseMysetNameLimit"], "name")
        tx.touch(row)

    def _delete_set(self, tx):
        row, document = self._set(tx, create=False), self._document(tx)
        if row is not None:
            tx.delete("showcaseMysets", row)
        if document["sets"].pop(str(tx.request.number), None) is not None:
            tx.store(_DOCUMENT, document)

    def _apply_set(self, path, plain) -> bytes:
        """Give the editor a saved set. Nothing changes before the case itself is saved."""
        request, response = self.context.request(path, plain), self.context.schema.response_type(path)()
        row = _row(self.context.read().showcaseMysets, request.number)
        layout = (self.context.document(_DOCUMENT) or {"sets": {}})["sets"].get(str(request.number))
        if row is None or layout is None:  # Of an imported set only the name is known.
            _fail("this set holds no goods")
        response.commonResponse.SetInParent()
        response.frameId = row.showcaseFrameId
        write(layout, response.layoutInfo)
        return response.SerializeToString()

    # Pictures.

    def _saved(self, tx):
        """The row and the layout of a case that has goods, and a preview that a later one may replace."""
        row = self._case(tx)
        layout = self._document(tx)["cases"].get(str(row.number), EMPTY)
        if not layout["pieces"] or not row.thumbnailAssetId:
            _fail("this case holds no goods yet")
        return row

    def _check_preview(self, tx):
        self._saved(tx)

    def _scene(self, tx) -> Scene:
        """Nobody is in the picture, so it counts for no idol; the game names one whose goods it shows (0x448877c)."""
        row, films = self._saved(tx), self.context.catalog.ids("Item", required=True)
        for shot in getattr(tx.request, "createPhotoParams", ()):
            if films.get(shot.itemId, {}).get("isPhotoShootingCharacterOnly"):
                _fail("this film is only for the photo of an idol")
        return Scene(row.name, _EVENT, ())

    # Other players.

    def _visits(self, path, plain) -> bytes:
        """There is nobody to visit. The game shows an empty page with its way back, or a short notice."""
        self.context.request(path, plain)
        response, now_ms = self.context.schema.response_type(path)(), self.context.now_ms()
        response.commonResponse.SetInParent()
        fields = response.DESCRIPTOR.fields_by_name
        if "termInfo" in fields:
            _year, month, day = jst_date(now_ms)
            response.termInfo.month, response.termInfo.day = month, day
            response.termInfo.hour = (now_ms + 9 * 3_600_000) // 3_600_000 % 24
        if "isAlwaysEmpty" in fields:  # The page then stops asking for more.
            response.isEndHashtagSearchList = response.isAlwaysEmpty = True
        return response.SerializeToString()

    # The catalogue.

    def _shop(self, path, plain, request_id) -> bytes | None:
        request = self.context.request(path, plain)
        if path == _BUY:
            return (self.context.mutate(path, plain, self._buy, request_id=request_id, receipt=True)
                    if request.shopItemId.startswith(_ITEM + "toy-goods-") else None)
        if request.shopId != SHOP:
            return None
        snapshot, now_ms = self.context.read(), self.context.now_ms()
        self._require_open(snapshot, now_ms)
        response = self.context.schema.response_type(path)()
        response.commonResponse.SetInParent()
        owned = {row.showcaseToyId: row.amount for row in snapshot.showcaseToys}
        # Serialized messages that are joined are one message with the rows of all.
        return response.SerializeToString() + b"".join(
            self._offer(toy, max(COPIES - owned.get(toy["id"], 0), 0))
            for toy in self.context.catalog.rows("ShowcaseToy", required=True))

    def _offer(self, toy, left) -> bytes:
        """A reply with this row alone, kept because the game reads all 995 again after each one it takes."""
        identity = toy["id"]
        if (identity, left) not in self._offers:
            reply = self.context.schema.response_type(_ITEMS)()
            # Without a thumbnail of its own the client shows the one of the reward (0x44978c0).
            reply.shopItems.add(
                id=_ITEM + identity, name=self._toy_names().get(identity, toy["name"]),
                description=self.context.runtime.text(TEXTS["goods"]), rewardId=f"rd_auto;showcase_toy;{identity};1",
                purchaseLimit=COPIES, leftCount=left, order=toy["order"], resetTimingType=Period.NEVER, unlocked=True)
            self._offers[identity, left] = reply.SerializeToString()
        return self._offers[identity, left]

    def _buy(self, tx):
        self._require_open(tx.snapshot, tx.now_ms)
        identity = tx.request.shopItemId.removeprefix(_ITEM)
        if identity not in self.context.catalog.ids("ShowcaseToy", required=True):
            _fail("these goods are not in the catalogue", RpcCode.INVALID_ARGUMENT)
        if any(row.showcaseToyId == identity and row.amount >= COPIES for row in tx.snapshot.showcaseToys):
            _fail("the account has enough of these goods")
        write_results(self.context.grants.grant(tx, [Resource(grants.SHOWCASE_TOY, identity, 1)]), tx.response.rewards)

    def _toy_names(self) -> dict[str, str]:
        """The names in the language of the game. The client takes the one in the catalogue from the server."""
        language = self.context.runtime.language
        if self._names is None:
            toys = sorted(self.context.catalog.ids("ShowcaseToy", required=True))
            known = hashlib.sha256("\n".join(toys).encode()).hexdigest() == _NAMED_TOYS
            names = (zlib.decompress(base64.b85decode(_NAMES[language])).decode().split("\n")
                     if known and language in _NAMES else ())
            self._names = dict(zip(toys, names))
        return self._names


# The names of all goods in the order of their identities, from the language packs that the game itself downloads:
# table ShowcaseToy of data/original-master/languages. tests/test_showcase.py compares them.
_NAMED_TOYS = "3f0482c0a27b83b22ba34cba413740c26f8e016d157eb02418a359e2c9deecfb"
_NAMES = {
    "ko": (
        "c-qBXUw0ctmVf6{wDn>*XU?Aab2#(3hZ&e1b_2rzvpejYA%ggj*g3Yd;CYgzwoz<_$V9RgTXs4i$2KT~V#|p{l*t3%1nt0ys&)1&?7h{JrS7"
        "_2b*r5OP6&3_y}!Qo@7ArVzCT30<?j}qexcyEJSX)^>ID&g@;l|p@0BO7Do<Whp8P?1@^8wMKPpdNSDyU4^5j31C+CzWZzxaRRG$1vdGeO><"
        "j=~Jx0NUFC{Ny1p8Q35@}J6+|5Bd(ReAEB^5nmjClkt(e^s9RaC1+2_WdS2YA-wfcO`Kz=kI46|4~VN+w#jDv7dMRvg_|O?Im`ay++2rnUTe"
        "nS|W+Hs@UnkbNIpW+Z8`sx0lG){mo)OTXXv5iumdPEVq{Ucxq<K{0M8&ZbHi<6o6nG-L57P`fzS)#{5WRE7*Q+3vv1@o>*>KOF)gG6R`!_O-"
        "CG-)IN9`5|^eg%$gsKtc5`ZzdY4qFiPCdV56g8t3eEury~J_5Sm%q;pNFeZ<1)Y2E#+#sl&8*s>S`~qPXrlILg(2)RcwiS+))@coq^cGj3*r"
        "A~`J|d!Ug>2;9kIZ|I*^Yv8P)v6BcvS3`>g&JKnAJI_L*zjc6Z4=n>_VANAB4&Es0O=u^_uX_GggCU`H_RgeVIq;95AMfnIOpr|p1z^BxZPK"
        "Wk+wtK&{neJ(t%z2sn|l}(88ttdojISL`|!#|=ls;7^Wp5A!&LOQbN)`j0S_T=?DWf3M-(zJPy9_VedU_duQtIVBMK<?j$N_Wam04R-)IWAB"
        "34Td%x2;3`8yTI|EePn+GcBDCU`K*T&LGQ0GHzDB@PT`vAd2qV!sXkA%vqYmd>Q8<8*TT`!)Z5Ng~`Y`(D+k7t;Z<)Tm7N0Z&)Bd3++iZorE"
        "j(e`|=1(O5D68z$dMuzGM5@^5BYgDl#d&geyK?Z;F+Z~bhjH>hL59ZPf&ZR}?-1NmoqxkRU(o-Khf4Z{p3+IjL^E1;QU09eHSL#<<u(A%8a?"
        "k_Y){8+`7O*QZ%Gxbr@54|1wMOWL?Ph=5g~{dwYXay(f3!E{lDgHvS-A;V8%^J>qCIZQ-ztRw)bPhiQN1gRQU*<`Yh{V)m6QF|wm5eCyLm@k"
        "gHc$?`%4w*7!bbi?~t8Jp@2qzV{g!C;Lx!0Vz~{CDsI%E70hOo4|)$_7Q(~^oorK1&g(aOM~~#>T&wmPt`P*M>uRmPTo8BeQtpL*an;|fi#y"
        "<hw+nr@0i!wGPilziOunC9g!Xn8E~K50W~VM1<%xbhEj22uUCY;n1p$MJU1&@<FAiD|u*x{5+yU2*a?s2~7n4vsE%3S0X+bcx<jNk(=cOZqZ"
        "ZF>j?B@cK676m2X&WW6hSLnD7`jh!d;)$sWi;V-qxYZ%vsyZyQ@`!I9#~<nK;;0#M;P9{M$x|ydi$_;hNc<rFUYBk1*xbY(Y^Rw0h|<G0Tz0"
        "w^@h{?M@uyF{^knZeS!RxGn4)VFh7}5%ZA<HI#4}uS8@S5s$z|$3tfihd0JY%dyW1VdFc?^uz|wy*XbSKgWtA$?UL+BmwMS&S?urN%W$MX2s"
        "U~d_SWv6$W{rhm4d%r9BS2ET-8x=r686w!4QLW=UxjUicnXRTRVES9hP$R39oFUj<u<+%W(=zO19BE?qDOr(DNMeMNQU6oxCw%&^b_R8M!=e"
        "h^=qr)T=jrZ%Ot6xXu+`o19MJeyM|zR5tJ;Lq965+F2Kkd;Rj^&jXlSf+;C$igPpwujJ^IP@DN^fM#qlf2##<G{AAeB=kF5xMQw@peU7CR>>"
        "iYQ}<R~#@*RQKbINT6ki{}AC4p*DUhQR3sgaM7}9cpCiW_Fjc6PQujcPA%NPKb^gDHWv;~T|5WWvTop+|^ol9v&AcgyrtsVFy19%7<cbZ_fj"
        "2t1ZT&<-PNYSW?qpjYf93Bc_IMsn5Gc;?6Ba*lo8<ZNA$?3|}9S#;4#h=5b0alkL$jV6u;T5j56}koKYJhiz0e7P|n43@;vjxYl9P{^vFZNf"
        "8Vrj>ycX=*7pPpHe^@Y%SetLc(J!jMc$@kOq3(nNc{3l^?;!ufP4uhhUL6hi|pv3gb$@A%{IR`5D!Sw8vd9D&J8{TKVqk_m4Ct!<QgyjpTy4"
        "r7KHDOU3xGz7KhlwP;gxnDt>q$J6oqr#KX|vs7ZwVV02xh;4uB*4qRhAJ9Ok3DmUAb%&{|k1<M{~1RV7CAHN;)0#BX~AQb~YBIqJl)<;&TOX"
        "5{KXJ9+<EO#>&m!$z6Ij1@d#VQ|FyerWY=NGnr1$oS#=k{JaNY@pxF`)?l|0t$xcBZcVO^k3G4;2zC$-t}*{8I6<3>#$msF)1ca@4ZHyE3s2"
        "XRU~bEhW(B=0J@0~ZQ2@cnS2h6dEC;cTY;3(AI)rQ$w%D@KHm*XbETamBDmY!-ls!0*XD6iw)E|#x#$NnW=YBU=?B;UaY|D94e(+PK{^Yxd|"
        "J=)WGld^3x4KJz|MBEOcWM8p_F8wT(9N#>Z)g3-&Ao2sn%?H|t-@G!aYruQBF5p~(&V!T5ygtQUci<ASnf*)6D@bu@a~l&25j&j*=M`AaV-t"
        "r7eu0mu)%eDuxr_DM9wmzXVv7oc3NswCR`|6H{wOvdbk_Q-^EiE41h{92I{ZehCfh=Ow7KMta-cIJE_aj2NN}j=3pL}4G5j(j0VC81yp;j{P"
        "P6DxCeKu5axj!2>y2ZOM4UMR>&Xpj-nf92y!3Q<V4OZ=OYwI*a3O4vAxzA#tMV|GgR=)<p@yp)`MQnWl_qYNex9=VtVCd?|5mj)gP^~cy@K;"
        "p6~9&?1U)OgOjS!;lXIrVYJ=Pc3{%uv8BJUE=R!bA$sjd{7*L6u7`(C;xLbA2B(X)@s+qr9JjDDAv9l;2a&=<IS4N&B8S!e<-+g`wCY)EQ}6"
        "!$)WwU_Gaor`EIMz#^2Tds1qjxmX>rFgc32;pJZdBxz4W5TmMlu?)Tn_aOSCVGdN+nfPz7{Hy~lanqlG3SF$k3kifmIJ2M6aTUKzqWxe~Q=u"
        "-0lTnVP+vo^cjFnRPCJ-3#;j7V+JC7`@??-mLpK%eWZzOR#-y;OoPeJvcz{{wQ0AohC>);#xzr3*xIoJDku(B;A*?C>5(ib)+nbf6e6Zpm_Y"
        "ONYwE<%%wd;M1QzFbHkTIczO^VHwBwJ4T8U$ml_XRqL9J3AC(|lSUb_ZcH=W2#sa$I(`z8nbcZdy)zDS>^lU=3JAQc+b%&Q6I<>X7zvjuX1p"
        "OC+$W0@N!qAb24OQ5!h8i1|HgLIkmm$`@WDvytF}+onMMh0xpUzVZPj{x0$lewEa%T^Vu;X8qaeMz}$!|Q0ner4$uhj~A>ojPn<Uv>tlt?r~"
        "sHb3D;F1My6o<=N4Nqq(HHk9_NGkG}`s)L5^r`2HHW{29_V5aD`~VMJ2p;p~VC&{auFi<B0AM<-c<@4m!FK6XMYHG(<8^RByL&;r-eO>-=&="
        "=)rWm%6BP=N7R0WoXh&Pf=G*}nORe}b>b4;vwb8O4_&Xt+@3)3@cmOf}5v?rhetKtAw>PA(@1gv+Dg_kaj5E(c2cS_<$ZD0tj_aPken+$rM4"
        "@)`vL|@pb!*ugEPL$*2u^UUZH{zgnGB_)6D^l;s!?|W~Qr!e-DTv;X1tsz>?rLy}sEtRoyYkd%r^Uj!?)u(fxhRT5n9r`bQDs#GqE@_I0so!"
        "#f*W(O7u>nR=Jlu?Y;@NB?IHs$1pw0R%QXuk(L?wHzq$U=U6HNAqS%4?n_>WoBM&Md*W4!jfCFW-<a?pWkN6<RNuldl>PXjdx;p~n#WiS?Dj"
        "*pF=rIaKCQW*DLdm2_F|ro%lwP}-{%C4u0Vn0Tsq>4mC(5d3=tLRMKX%uRI-+q14rFjLHGXK7&j&4Te(ULOxz}FB^OwPH^R`?X@PJY-5}c~z"
        "RdykReSBspc~XvJzd5W>Lv96wliI<xIQZ~TAQkyg3)ZWphJ>#-WuS@rU$lEC&EW6RHc^j4jl5y0UXvJkJjKY!<0;7v^MfF2kip-;t&-ujT1)"
        "p{KL_3_xPiNV7b3{uZ{pJ$;@#v4Oh!i7_0F@?4fX}W-wrq@zmvfcwp=k(_Th<KE6dg4dM{60AtDHQQ}x3=dNjx)qb4yLc#8f>)h~N;UY+jRG"
        "2Vh0OrE#IERht{@Nm<G8t=iXh^tGl@vXmqV=$-ud{s2=$(R>Qsz$_7XgPMXQg-n!LVmCa4P~w%?SmpG6IoUbpDI@LnpduMW;N)Na`07@{1(O"
        "V$)djW#kZ#Brp`~#r(ZJ2fj7h8X1m}l%sTJQUNOo4aq9BrMdzJ`skwRQ53_UW|4GkHyrlnNPhUz~O2}y~CFG5k5_t;RQrc2NPHQP4Z?u%ihR"
        "~MMmJ)JWO9^?Cr7{I0{3~gTEYQ7N3K-jkPTVjF(5*v@Y8!}FF<C9sM#8_67RdtL`=x;CZB)LAwv@DmlGB++$(t;ta#pmZq@|Rc&QeO=WT{M)"
        "3I9skA`5gcmje7A9AwdG?j{YLH<aRaT_DZz_(}?nwlvP;D{=;pugEhjRT6!)rE!)jat2Ekd84J#l%e<{+Qz7m*1)K+ai)f{l473Ivoj>2otG"
        "g=yR|&XW73u~*787(zm^B`=AI=}rAz`by-bSg`<hfST1}^AnFMI7X;H1!v<ky>Dmh--(m402$Qc}{B5#~g(QL8!B6?m$g|t&EDs1e1eJYw-O"
        "7}Y<r|on?KE~2Eo+_e3Kj+Dxs0=T$RvRRvhz)PJ<@DU%$z7+Pufv`XFTz<!+B`cBLMk@hF2yuKlXb_d0yFuJ1%_8a&<Iu6FX!b|sXUu?@Jp<"
        "Ah1(>|L_Tf<@$>n3gJ=9JzkaDR`dn;qTcV)YB?q$94LO1=41KB~uNM4_K^~qiagc?e<PWm6V$uk0+F<BVR*Pb(6I`?4;xzi^GYXa<HBqrAVT"
        "PiDLnbP^Rrx_tse{Yx?ch_=+s%m-Pk-{2i_;&Zo#`3pjoF#m4=&8j%A^6_t2H^2taoctC0Y91j7b(4BXN>v6fb|0g+-@P@~ZRjnlHZyk?vI5"
        "Anz!5i~Nd^`Iw3>FD;X$X2{NDVd#@Id1lz;YVr_y*_O{6%b38)Gsuv~$peW^=ZvZkk}!{(!>PWRhw1qXc^lF8VihoQI&8{pz0pg={(-;I>76"
        "v=)HK<n^lOyi7heNY8Y!(dKQnz9KL(w@G&O%=0{)4W4CS5DBFse67-e}6i~(Q*Wo|NR%&U1hsWHk{sj157HRmY86u4dWcW)0qN%3#C1{)SWT"
        "<WLl+K)Sr|9Md9E`59Y*xy}-#U7^WzjT+@{;zW@#W&B8K+A>E=h3o_u}G)2Z+~r8Ew}wI&d#JSE;@5l(=&@$SDU7`Or!nTad}y~2_}L$S(j~"
        "NTqbT5Ajoo+pZ($e?@gHLsTirTFUaLBIS5qh!53e&e0-WOEgzfh8w1Zy`la>N++VtJ7%9Lp?G={^Ouq*|r{5gLOL&;GRCi84Ba5ogiL`5V`H"
        "g$7>Tj%1GL`V_H}~5?eh*HQQmNN2U}n&<H^BzcXD_ob^hwOT2C&R!=GBc%Y3A7zo7v1#k4tc7DJyx-yvo92yo0$_!3FT@Fx6wH66Eye>C+$*"
        "YxJpk;Be)#b^2{CM5N$JsUrk34I7MFtHZ|7KWgGI^Q$<csBOD-7B>e#m(0!5kICs~=^9hJSxunL@MhUzO7v!eX!5;z%@IxeW@%B`-%-Uuf;F"
        "849xET43r>q0Q^H4TE4Z&7TD4pBYu7QK1rK}gx$>LgQT9!v7W=|})x$G<(JDA{(^-j?q_WRr+9);&Jw|@;(Iwct(ek}2-qQDuGV*)I1B`kAD"
        "yApx64@CD?0oikCpY-cAQd_#m5#1-AOjFgTf~D@Iy_KQu7~HW`@3>4FI$Uafj+U`tZvG$XBc2iv+riV>E=4!+|_Qj-OWDk=8oZK+kAUQRoEH"
        "x=6+>jvAR~5gwN1cWA2*odeCpY{<TZxC$0w6Wb9reFYa_OEi5<y3#HazvysP8F;Hcgi+C^vWgsPPJ%VK}$Th>{a6FsHi|ekqy~Bkx@C~pq^t"
        "1ykh<Nq^mbwKA0k2hJxd^Px*~Imy|9M4<XV}_&9)h0<Pe*USYhNDA0Sn85?0~>iQ}~Amr=zoZ&mHbE<$fu}1k#ZwZ~$~13M_p-l>)0iT1Ewy"
        "L0V!3UYo}9E3gb0WMYQ~KL#ZjmIrYaxy~e_Y+!*9+zY&}<x?=I_r*3$3`T7oA%j^thL^#th?&~uM{?HhFJbEJ;C3mvACiGKtonE+C=Q!EL>}"
        "RTxj9X|4-AC$V(&pG_<L{$0##zEs>~7Qnlp$Wlzl>k|3O}k49|Rmts0&K7BVT5F8J@8y_4eL)0d&Y`g;w}R36qRjPITd(n$R;*JP|FLo+8xM"
        "xS69t|6{4yjR0tVbJ8#SQs0Q%VuF}K^>`up#hED7UqUDP+XX_`7{-#v9Q?$adZF}p0t|si^%Pwj7Y$~+*RX;CqteD`2-IT<l#W@Wd&?%CYk!"
        "U$n7pqj1*;M%9VZ|FDJm+v4J$q8!P|~0S8MzhKGaKicC5V7MPKhgM(sCr}49aGO0Rv_T9fKH<`$UPz~+|I$Sd_(%UKxP5|%|A^Q8E7;=wp=J"
        "Vczwpcs(p|aeswD1kzwz`??j(_ycz|)f-qMe<0glnOI;+!WxO$H}}w_HaM+BW${nFvg{b<^{ha8bB)CR{uNs|gz>p4@~B!Q?nm;No~Swi+;U"
        "9RH+>BOE8_QXQkIfEi@9=A148HlTX`6fTUOMulw*n@xp{$R<_cA~LvD*idm4E9~0YFs(2_*@P=xJPq#(x1JxT7w4VX51mWtOS5x}^r31Z-WC"
        ">)j=qHhpkr}i>Bo?{uyl2tE-V0=+J&XcVR+%$U_<osGa*{gzOeA{`;K-6mz~?yFbK|VaQkKa$dB4!s4OLQoCUJ$GfjESDA$X=+hD0%P|=vda"
        "2Z~7&d<$WW{DdJY|H?99vicMJe>`r-Oa2vj21AH+b}FK@zgvQ2p!`Mqak#}H_A#vkej4>Cq<d}B3HKISw(F<#Z#XQPA6oYzy1vD$3syV{LHs"
        "&*>_j~8WJ9!{iD-M=sMVn?zH5nWS?H1nc#=jOPC~g*c|(80YA>eW1>49Sbn&jm4q#b*NQCCAYR*9@%```?_tgNTEokI`7t|*$8E+~8X=yx$|"
        "l4}bWAElk^UqTqDXm?2~nguiG%`D8{X46N}8l{0a*<1DM|H`NQk6jNhB0drSP7rL?`wVBpFFkA(bp7nUF%}VJ{J(+^{Sr=`oTC#n4wImWv^l"
        "NGeBCJ|q%SDH-e~Na6&J5LRyuD*9bf+_{U%l4oEfu*A}F6WE#+&r)DrK^|X$Ev$jLz_#hw90u0a=du~tTCC?a&>L#Sa9|6h=Q^-O)3P2|*OA"
        "SCV2!L{La@b(aw6F3)9eTd+sed~pn<h#Owiewj5|Sx$Yw#X1kv#!*xD1%j9`nz<VdiEHM1pH8_MEMutg;q6s#+&;Zm@#CdI0tLt*hN*aGO87"
        "HrY9oD0^bS+FlyW3#vuo;#}YoqK>NM-VgxM7z&QISDI-b@S-?A*|uzm?AVl1}+DaCdKMt)G_fp7y$^T2cyn7=Yvt0$Nr$}A39sxW&m2TL6~d"
        "A;)O87*f2!cw~v90ApxM4mLZ9Oe1e7q=sc<hdtidJAxYisXcjCta8}OwOoR<*>KHS1LlV1VNE|d!2I2*yW*h~B`ITHU1|yO}%V5%A5HuKH8b"
        "{S&e7BCYffa<XNfd0+v~&u#V3x!R)-|Un7OZWIBU`WqilJSwg^3a{ST_obia~?QBw)~;O;~a%SVC!76>O1ceg#_;6VrliQ|UMtY;7~JFWAGy"
        "^DyYfRFr+e_PqoTg9gID$Y9ir<7O}_nphglHk<hxj2HxSgHeaza4_2%$L3(tOmTP}j6>au;lU1z%k^M$UZCY%umUo$FW4Dn=3&U)>gLwE*}L"
        "7`SKZv<8Q2)?D#_(#uv{O{bmpUDWw681@H5yolND2g{+hy;6~Puw%a33S7R!`i3&iJ4ux`CL_JpJ+MtKyhao7w9&u~)Nb17K2JBwAp7M0Jhp"
        "hvbMNU(&`P$k$Ru}KqbYdgBr8e>p^{eJynzml=9v5rf@x+CIP6>N>-@hjM(8kiPr;Z)8A>oLM+U(nt?TktU0;Aj{btYBzv1}g|lmImEMibv0"
        "2)!qi820N@6$_6VCg}lM4vCT9Ny3GKa7l93;VMyR(Fu4-=fNa(TKBSI6f#2i|CIyRT({d_U;IP>hEXJ0ZXMz3MgPG{S7Al_dz!r%nKd?n%(j"
        "eHvng|gr@oZTPEWc~9in9~*Az0U$WJa*=35p{@|IOMN=?(0`<B1LuVCg9j64YEvevkl<NrR98Sx<<N1TdBwApsbVBtZw9h}j?kpqAqxiGf_U"
        "gCy8o-h%|#W(I^LpfOwsN$PIFieL}V<wr<>9M6=HpcSH=3Hn2(B<u;ch#DRRODGMaf-Mrwtze6yVOg++BKa0<oBBy!ZYrPLI(~B8>}Icamu^"
        "1U{<^!g(p@Tdmp->|a2vh^%iBiFJA$(?FW4e;IT&;`J_DVC73?^%f|a74V!;YZOSWKz6id5cg<>XPuxlwJ6@#6121bSF1@?6JKKA-nL=ko!r"
        "lE|`RmhUQ!4@i>$iWuLlG4Gt&KBejme@v`2U}Yc5I$J9Hi!Dbx{Yl}AlT<!R`b_}_`w=Sp@6VDUPg*L@VCqOKk0yNQbBy#fLPvsv_UOk&LRy"
        "}5OqLTrCxx(lN5SQ6V(JIM-fR-auiJjB}b7!5OM+I0|gL6=0J!B%nd{V$;&{<k*o`ZTtKm)ebJCZfo@`zA%T`t`41>Lh2VgyTA0MZ*rNlA0`"
        "he<`v4^xLo7hIoJt!&)kEP0px#Sl{r5|q-h(PQB62E>l@b$Rtdtn`W2MAkAC<}>J|;{L?2&*R&ZA$cK|Cs@hVH0T4p<6mFib<$R|aROR2h<E"
        "rO|;nW?pFc#kFTJrb3A1SQ`_dM_8z;%D5UcD>|CSkjXJr2r7+-wxmZL1XE8-E-XN~W(w#Ga$y0=$5TLOkP8b?iv<OA2Dy+xu<8(+`hxIFViq"
        "XMo->PvWP<gMP}UcOo{&o;p?Ma$kN~;H5<t&GE+h~v>V&4gAg1=i^<UdWPhBWFztuQ{_5;scE-Ih~HZ)LTxv+o|AyFvLPAEJO!;u&@R4pYmP"
        "IeH+8J+R7k&Cnn9XFB<cvjJ{OiUO`!JSz&IziQ_mY&GZTrNC-lrWkaWzSA1+>#WN7uDitkdsHIdotOm<-IuipNa&GBRFjLGcUa$jvkpr!u2x"
        "1g<ksltA9H8p7Yk*ufO_Q=uM&L<M0uU#<t%+5QWT(IN;??+Dp!Fe);LIe);Lk<Ap1Qmz-ZIkKtb_{hNq%Z5^av{uKVa{6c@L;Ct>E$oHH0?|"
        "4D)L0gvn_WRA>hD!!Wpz?CKK)(6c@bK3`L9U9|!tzu}(q~g)Z&ZegRHHIfa2b`M;=zba5a2}>W1_K$SP))C9+DAJM1~Ab637G*Nvr|GD8W{M"
        "T+x%ss0(#eMp-;<1tN>1cAN~>sU$Kn3r|!mW|dI8Ky}y&WK>6MD?sjh6AWq2c;F0aPOYD2e{tLhV;Gy;nc<7fbAjU+IS!WR-wZR0F>?6RLGO"
        "`BPfNOP+9j?9yb#OPK_b*DF@W8w%#V=Il+t(Ke*MkY-+k|u>2t3sW#^{<_U7#LobvpK<uCtgtm^**`UvrF"
    ),
    "en": (
        "c-p;POK&7ca=!1csF{l-U<i13AuO;Lq1hyd)UanLc8|E@Te3UJu4Q#)yB<T;oTM2Tu%R_z9}KNedoTpU@Z)0G>$L^=pntNoCG5X&L}ooQvob"
        "QXXQ&k*iIo{&R6ZgjBOhPaDX%JCBxkIsl82LrKRVT)_pRrt^?YDGA6m~x*7IZQ`Ph0sv7SG+o}XCHr`Ge#dVXp>KeL|CtmjXx=X2|MZapuo="
        "jYb*r`Gd@_52I#`GxiTr`GcW>-i(=`S*YKwUzSiR}X)*pI#?ZmM8mcb<L9}Vv{y(!;(oFopW-{ZXsF3rq9=D!P0V_Cew9VvfXkSze$s0R@65"
        "lKI?|%ESxmCVI>0<PsEKV#4edv1<S)pPuVpqu^}swiyiWgS%dFp$&9D>lC??KBAnC~X*O=Cx5+uVtfBQFf83{UnYCP}xqz3QkLu^idcyKo*p"
        "26@xQCnt&sU;O&g(QbW3cWysJyq#Cos~ac|u-Yu$^+B-PCei&+AQE@Le*W!dOG60J*Q~d&)a*#7bagU)49^y#2a@0i&{i-sLDcyZPW%8>oEp"
        "qW0uC-5q%LinC3VJY!{AKBR>9)1q3hSd%OY_L65mheT5LR^%&QT-8~EfGbh>geTBoRbBACqcqF-DmfNeiZF4N%r|Mq=^`!GJUL3s3PlgE;5A"
        "iJtyz`q7o6Rc$!WSttJ3q{PsJ@lPsK~FfOGf{Odln>*%jF0RtNX~9-&9PtkRb(L;L~DmuY^TTrj{Ah;i$Qln`|^9w|FX=6qT3s&BNza>=$>n"
        "A@~kCoe=z0-uV@j3@gUTk#~#lcPGz;7N!Lfhg6Bz)nuntf8ujEuTEAt4GN!UFGTZx_Y3CPQ_9%2tC*@u@`WbRyADQ3PTJX97GH}TZ#?zjeza"
        "}cgHR-Q><!Ta$VY*QXP#g)4h;!qlYn*zSW_C`yASS%a<w3vId@5U8SJTt6;{n3i~R}+ZtX#aZ5C*W2m+lx=5j2=3AbF(L#UcsODK+fGy|O@V"
        "Ec9O$mmYLNg|ZjsG==FL{x%QkD{Y<OV`3Y2{c!!%+0-Bzbtr8)#2irE9@5T5!};DuV`$`zeGNdPz0cf@L>YoyEEk_4PV=4D~BbCu1r=FEbT&"
        "0TV9t%z`uU5A(IS&67*$XeiGQgq^@}<YlQ0M7HIeGwH8zSov_LX;s14ew<!aoqzKbv8cg|a-PA9!11N470>a77p&M+YaNF%rK8I*c`P>WD7V"
        "}M+$T&uS69ko9iwfr0!qY|{84hsbLbn)9wS+j^IOn<n>)1T*E~xY*x&)*zzq7dE?|nmrfeJCoLMzcIiSih%zh6zSZu2~e+i8?6`6qkJ?B>$U"
        "sf=aLC$`Cd1*~y-OCdBzW2)HEQ1yR|9b`VAHM5=mk^A&Fc5jB&^>^GDSNA9SaJd5R)?4oy`$e$h7U6C!!Tx&oE6{&(YZX|Toydbm~2tj55vh"
        "7IuPa1)7+~oPfqfeDa@`oRmorghAqs~XDKh1U>B(57zS14t$4<kH*(U#!2r`z**dZ{2RoA;JD&J{5G7#i{AG$=zMs`#@!<6j_>!j(elQ4H#0"
        "?lxusRbto}nBtdx%w|8su=f7SJB8p9tzew=_#jSV!=e*i&<sSH{?!iA{_ct^ysFg~?;Fu{F8nCKwl_Wp6LCf-`ml^~2$Ilon;RcMh}A7>bp@"
        "EYRElzi|l6>+GgUo}vRyKIM5`jzv`F6#BJjuuIEQY~c0fpVhp8SV;#Mt6Jv>!we6?HNXN8XdMo&5iwl@Jx3*Kf~XjldVbS*G+>x;RAa>L5jp"
        "~=!iy^1La#4{kRj#st$ac0fo;KW;UtSyfk+Y76IMuU$%D)#MAG0P%3D)VU*9{L7E)>HakF~GS1??XZRfSTqR{$vQS4oTe}^{AyDsnnp28%B3"
        "k`^^WR$jF*weR((4WxJZ?n`RJr2-tLJ_yB`ZFPN8Y^dhx%k;|i0tbvEh<gy8UiL5TA$RM8(ML5#nDBWJQf@GjayEw?Q%4Ze&V<+1Y3<oF;zt"
        "mS4GOLd0L6gb8(9+BW}*l47Us*LbI!0m35A;4;I@G)lfkk*!Efrgg<3VR;6|W>rmxNU^KSlEtz8jI)=lno!<L4+)wirzUrK<QdnJb59XL{x6"
        "Oc*>(Qo69t$YOeiQRD=rFl{MGtbuFy{OIoBz0b^VfH8-rT+Z&*Tq(``hn7|K~sa*MI-t*MD*M`LDkF^>6OJ_}B0L{kL~t{KNOZ`||FKU){a_"
        "@_)bioA18*`tI|;qF$$_5_nN2BjLGp3?+n2d9HfH6%XIDhEpMA<iC$oIRt-gKdP|J(@^rQb%xI2V*zV5@W2Ha?gl&N5ww3UZ3+Kxtctb0J;&"
        "%!88l!#PC^LNjfJGuJhI-K3Q??N3@&#7pk=|Y`CxMOp(bT?X}Dg^lcVv#8@;Zb8enmPU4^p{cGtZ^W&%SOm|hz2%?okO!K8}^zE{j|(e**NB"
        "bSC)smC>h*ebNd-3)UHWOZt{KHG;d7X$wi$G5&<Gbdtw<JMsk=jO~~N{{WqD?Y4xyP~MQ30y-~!(0R_jTJN*_mmQY+O|rwMs7@0xPApaG-%4"
        "QbSaW4yy|?-wk5==v@mXEU_%a3wXa&|>E)%!KZ1hX!s1{B;d5?oF+pg-<%ZOYIu0-@x?E5}U7t>7haO2eLlx{AqQ<Io@GyLym-cR!w!!Y|^^"
        "_KNbh<~{bO1g{W%Zqf9Dte2E{4*hsf>d|vjz-2Zh^wEek;N8o-r5&<~(Qs#1_^y)vZX@xGpJ4Ic!iFT*w9E8LYdPXcld$ptNn|t}8fY8GAeA"
        "aE9UPlsctk9eqLzPulG=V=dDz+e-*PWYbgNep3eO@wk9kqpDYEdu+K@gSX#gg9YD9o|lxObG~Jb+9f#PmsRp{4N=vkOiq#s`SSTz?t2`G&-("
        "rC&Xd%6=4(v3`rN}a1vQY`ePBv_A)v!x%tAzs%RAOqX_{7zIjr+vreG<sYIp(G8jUm0l^k7-$v(iize5Of9EPMPZICyNM_3_jHvJy{x!Bkdp"
        "sfPUUrozkDHmzEf)(pYmertyRc2)8E5|V_HX@fHq}tG!!fG;Ak(HW4)K*x*`78cMQU!rYg<IWfpGBPqjW=4X6F{|x0Bt7+j<|)tU>Gjf@cw7"
        "8Ucy2+0+x{ym#IL87vr>+5NIMRh7Ho0fW8}uF2Y|>IpQvHVn6Ew5E!JmSm9pW<3?OJqN>D$eoZ5?j5mS89%Z<`gwRPjl}g|`O3f%;L39n~8L"
        "O*VWrh#pXw@KQGQ=uft12U!@r{7qcbJhwg<M=|JCE%iFWT^9n0h{I0(f4)iUG}6bkXum6jB%N|AGVe)&U3hA@mE&R%px9H3TO-zYf%U2I1)v"
        "cd+{XN!%NTS1)j}do*(1V-4*A0yzKoO7y&Y@Gp#{)ZedsC8J5Xt!*x+wDWLPDRq>$Cu8kZav{4nWA@tEfH}<ORqc^?*^C!pxoyAjBu@@Ah%<"
        "3@!d4A5Q+tfz!QlD@ViS80anv}tS<xMKN~1fMQ2>+63=j5W(O`Au@?YW(ILFXyST|Ys2@uumFyIR5JovC1LOCdK0HVloDahm|;oeajM~~tz<"
        "CX(1%4>OIsi1guVF8nZ2Qan+mE(apOrgVgZdi;gBKV$(ad&~Uc7BtwN#}LE@FP4HXtaP;9g%x5UEd}rXduvZth8eHcLhv(NAKM5vW2Jhw%<u"
        "W?}<LoJmehiqc}SAMNP_%d(k62TK~#6J;k2D5a0@?us*_4=cA@2fR0|@!!umkU98gzJt+>wxnM;*^|f14rB}fOCZcr%LAQ$N+IVk#yTz))LV"
        "(Rc{L)>KFix8wgyQCI=slwKQ=gGPHzXJG+5#RGV~;c3>Lza75chE22NQ<|DftJKz@$j8Sp_jZG&h9$q+B~$;}Hc+T?L1Je(-_oo{IDCinAPA"
        "wx<-DRHzL0^-uclg;pNZvQ+jU?km|yX|R0yEmPvk09mp&UkQ7QWvC04N#13(&cewus9evxl|bm7)_qv=D3vTnn-Ai0gTq%MTV<$h^6ss5Y)O"
        "_w<$B((1VZmLFYr?5dCoCpiFk@)NruW~TmdFduE=)5%wE!0C{taiO!A_!b^7FN6_w+8uM&vtmzg<4^aBiEpUgso#gGg7SN%3Kv1jh~vWA4u("
        "Herm^62-ZiCtXMJ}|SF^p?p`7b=r}+1kAg>YfjE0pEP6%Z19K-Qsp`&CzWGnNrSM7F|>Pv?y<Xllwtrk!0?!bD~li?lSXwIlVXHD;?(d^8PN"
        "gl!nS@-C-ve=uX43WjqD5MZ>O1zXne&An7(UR;PX^Whe|z8^$$zYANGvElb2VYnYNj`*&W_*8^>`o%Dr<*X(s=RC$UOCc+|Vd_x}=ek_AU1*"
        "{(@>LN&`F1O}Y(U^y=ZY`2!Fpvz~Le_#X*=v~tZfS~VKvhFq6DrPuu^7C-#o4eZb1RXj=E-Bo<+vp#m-e`~Od}jDg@u!)K$JR%HdCuBc~@sa"
        "5*4Ugw|l$owyl1ki#^z1QZZEEV&>!qmo+-sp*sl@`9OAXK^(m(Qc9TQJGcwuB0O-_cP-t)g~LwpG9Fx@G3CKoS%ULG6=Rw%*^0q}Ocb!Xb{4"
        "#)N#H4ln<z0zj+hcQOQIJYUGAUPdEV@ufqfJ&v3no*#V1+1lnpn7=zO^@T8aV<7+XQlsh~j~B8I1E!xlfwt9EC`!^ogDb(D+~l9EAVB_~4;Q"
        "?;XcA@Ejs=NSX<ZD5EkJ3fZ5ru`v6p*)CUepKCI_k7)M64N?@q>cd^Vs#Lb<DMT_8U(~g>>waIvqRpU?kFAdbOvc19<Ym<(eI6(!-U8(18(h"
        "ZJp5EN>{`RNM;ZDhG^%mhTSH}g1JNRNkd-A^9aQ~-w2q->id}Fb2M^Q%EPu{9I;BV8@mDTcrJaF4Xf^M1a74;BW~{t13g+aEfK7CS5KE9|j#"
        "z?<9I}Vp5u}XlVR=^im0U}{%u{)fx!kaF{Q&-P$e5%OD^q8cyiBuXT4y*fR>nEWJzylAWKSM7LWNq6iM)_Dut`R*G3g}gDjQx+Ds?`Ijj{+O"
        "xSx$@go;f9;{zNTcC|U3jaeEPMU|YDDm+vNrEH4<mc`K^m7FNSGl91{!N!ZM&HBg-8ynTYP$5A+S_@svVT!>Sn-Me@tb`=E>~-W8U%TzVZXw"
        "lVB1bj|xcIzDY{MVdVxX>Qlolt8<%d>ca$yt^MqN^}sW2WT4lWE{!^~km8`ELDHFD5gdU?eRkq4bwdV_aq)LP6TG|95PlU!Prd6&+T8(VJ2h"
        "Oq=`+KeT*V5xE#iXk(_3DBg{I6w}@j3sd<>Z(7;9Y`~lRJ)2$TNWl;#*#$(V_Au<bj1g(xET(ZdP$2VBCmc6k@q8PUgtjfN#5MH_Z})04b0Q"
        "e)ZNSnKAg*&baWgF<D>A9<%{R=P%2Ck4<!|1@lZID#zO(dJRV<P9%W2L%FpvFCa){ujl^{6txFrJb{CskQlYwcbk1)9XP_;r%dOZ;^Sx()Tf"
        "kc1G6OHy2&|x`1QGHi+lY{N(v1jNjc=4SHsgrI*pwqV48{Rw9Pfw_H#kOeYh$#k@byPeJ(^+vJ>Pm{o!p~d)=55sKI>RTmLN?(vIM>SBTM#a"
        "clWZ}AAwHW;{7R>mkx25D7m~JF=N)gk%!M@$qa<15sk@`?612`vRk~`gQR3RX&<xH?joJMG$uT$jgHYJaRM)IGRaOe5R$4I+<r0`IJiRUX55"
        "y<@7y&pKyp(~-apnZ-nc~ryekS6CSC<!H)dYlz5b`WH{aa7`OCZ4zq@<=KX-5b4gTJlg5`ekP7JCaOhu4|MYY<jF4HA4SSqHt(}Wqm6ML)IV"
        "iSdA5ZPaaYK?bVKn!bHi3wb^_dX%B5E$Iz_H62X*Vva0TrL9QBa0CbiY-PrKzBR6E|im(V^D2}KdY-NdlTDghyIGX#T;YpRcsHoBdWF0Ex2S"
        "BcvD9l>o;`dt4n*HxhEjaIwKo1l6K}PDc%K@*XuhDn&nq*k7{z4`i&vv?m(mJJ7=fdnzg*NH89U}D};$8t`YL1n|u2>2P19mk<DAPCjf%E)^"
        "QHhM%!o~H;TGONFU}aNnM-kzXqXxn+K(FTP3x&V@(AwaKi*=V&wo`92)|ucx^DPOJ1=_ZKLZp;<k~!ppJ|7=BN~hotnK}XAnMq8=6Pz5hodL"
        "ZgD5Y%`JLzm7IXHfKdW%Dnm`^(hE`C(2#CihKX@*Jo4eX>3m?xY4kYiwMSWv$9a+gBIg<W#fv5xmTxrJL9TNPE(|6dMEGOEoB_sr8<P!q90g"
        "TBj`N<pp$!7poDv=;YE~&*2FE0_{t)qjxt~1TC3&bO0x02B?8#NI{Fx>gOb@7cIgG7NDPfYh=dOiG+;b9gT)=^-rzSdB3CQ1<vUz%btYql1f"
        "uZLvVjM@$h4pasoCYv(?K+N~I|Mh1H^pvWU^sl7uDWq?+_Hll$5V>&b&5ZSBbA@5MCKJe$)QiGLf%bykf4<!B+(a);2m@3RWi1rj<H8VXi6X"
        "nadQGmaabd;Y}1S>ffp7fkkqgfC(u)lotb=p6kUE=APGZG)J>TjH1N(TG-+wM<#CbE3fAypT88)74L>5tLCZ_mu>cE%_4)6A{pT~>P?5W`^2"
        "gsE1o1X|u?v!08e=IBT>M&Qbq;~K`mdbTN<7{TfShBYWiQewALo%qjY*FtIojc7M>_h=KuJC5$&UsNkwzauPw!Q@Wwjg#kgOv>`br+jfb3Pc"
        "czw_FRGymQ2?$2G({%x>=?%jhLDtD`fI*4f)YBnJkdH%2f{b8X|M>@sO6k+2aVaM&QRJN$8i<tM26J#J)o&^B!sb(wdMGlbr`U>3`2qt;X`r"
        "V#l-z_$j~1Izndpp4x}$AMB`JBs8+l7*gFRwzK3Rmlfo`eYT43$PAs^Ibcdu$6f+k^72saCptjvgp>DnLn@i6IT(rK8;z--SZ?dvrj5+-g5j"
        "){~*?7JHQlP;-~fmvw3c|k*GI0NHF7WrGqIfUEWN?4nv7RT?CI(>yld^qmf5MRd1(D;WdYdG0tPxcC{1dD6A_ag^CZg%vXPYQ@$zDZVv*!rX"
        "#_Bn7iDUgR8YV=hkHI#adb$`Ia4y81B$e|R3CVSo=!o?1y8-b*U4l$U?VtmpFm|m6NY;QTz;{5{ZQ8Kw^saoC2zi7<ZXkOH`G(|#nOON*;+R"
        "GzTp7F~fwR(?Wu)_FY1b_8n;IGnpRJ4L;dTX{)!(1P<utdFLW>EW9{8thlV!yh}jh5I^SRWDG)%!*|X|HZkg7@mWgB_8qQ&atkV*+VZmPzXj"
        "rni(!@_9s$jL2zei{!ISF$`x|1i)Z=OU@&oO)_05*`m9J(@i>BFx{kzg^~?2S0Hu7wu;CZv!G(KM%<)`9Gf>3&afFh;S7^+<4m5VISwQS?hP"
        "XyiqO)3HX|(W{DMXp<|es>aS`9u2rI!Kf_{bfZw#tS7#I0zj+k1+e5E6zvvd+n>0`k-b-6$OG3LXBzyvcU1S2>y;i87vG9e8C-b@H?GiZX%<"
        "K)uB6p~`qII#hKjT;kS+BiXRB$_xV^;MHNG|8)pEO*qmPU3WhK6?_UCHMuD$ii43Ly2t;jfR68QmtRp7&vi?0$d!o5<e>^0z>n2BEU3LCjuP"
        "9*@;jS$KG)%+L_1WERBB0s9jocT)*Fk^bTyHs0MfPhGN<{z#wv}@N<1U5Q_EVfdu$J?%pS<K%N)rq#%!21l7lhw%7<^3yEb3dCMBX7xLkwnL"
        "{yEraw*-g{BETQSjYASreyr2YyeK!ZFh)u5IH#T@wtW!?yVj-@J*`7yJ2}D0RdqZk$*@amNFpC_ElW44KCRAJKX|vQC1JN1mkmcrYaC$2VUF"
        "zpE1irujKB=xC-+j53|G6C>|u@5E>zcswyso6!@4fu@m10X@H`r}f03V+cM@Ju#mOiU1Nko(QCa(G!6pza<ofr9LYZ0d_NeB7iX;8;Vfl`0h"
        "{y%0UBiqWpv)4}_uyc_1E=kO$?b3weMRamXX-pb&YaNivZK6QC6l9r_joqX<pAQ;mYlG(RaQ1|FgZ?NkH@QRvNY?%sTP_xfM%-u(UDn}2)<x"
        "=^?vJFtEt9Q|(V<q%&erWqAuXd!S83ES2?@Q2(Rm67b82r$j_i2%D9KM}x4?oWiK2o_L;7AGGl^6fr?&%M}g95pDa)uTv4k@b$E3%Pa0uzw<"
        "u1P>?zxho?mrW!tOPz2t|5{kgZ@`WN)1(`z;I%p12TpL(yqNu(M@QU195aBOqg>eMcC=7Ivj=~@h{U{8Mqaj5!75S;IFm{4l^I(ivZfR>e8z"
        "~GQ@sh%j_^)_5b%j6Z6@(EKp&%}TEfmxdM;zKgjmaSj0%OQTK_w)wD2Via&MS!aP>llTaNe(iMPVs6P!!n33yK0pe>N;i+YW4@$kOe|^@%zy"
        "jW|2ofhQEDz{wbjZc@n?sw9bMkK9CihmV)V>60WNxy;siKyg^|8)$KGni>?_6cJxWi&N$ONLri<`g>`ywTU7QIh93!MJ)<VlYye((ce~!)fV"
        "xYwOCa#UtEjQMSpxPvM6!iVT)Ae`6OGMy_i&@D2z=iA{NLyeBCWZ1M#7^7$`+Iiov>wM=?0hm*8UH8W}0Jc>~{vi%}E)R9tvRK4u^9Z9Wwjr"
        ">Z9|_1b#slDp_TF_B_a=$xb&c@H}&2JYc0xo^6}F_vOp9m`#c(M7VDV!#wT>E5yL5_!fVf;_6Yt|1sz?m`B?y%&bL8Bk%|cthlN#DxlL+5Nk"
        "IVVzx2CfQMCa?Y<Zb*w=VrQGA~EhtkFiu~lMm<Egb4q#}79Wej`M5-{zNvR5N8%-hLD@$DLLQKW$BIZ@y9U_)O-6zYU$skf2GqlW{fsbXT+q"
        "^3)SEpE+S&~&{CRy|;GgC6A%p{W=W#$<)C^JhkpPZUz<1!h9CM!$lE?MoU@s!LQjg&++q+}o2`b?IQnQPIB?5gR+A*+!LijY+vjSh5_UgMC~"
        "t)opE%%V-O?V(H74MC-;>!_W8)%R_x?DY0;v$s1P`lswVN!h_BYNox)=+aJ){>ihxzFIG~Nm}=HNb~Dk1J>-ZHreW`zL0t!wTWiubnU41%2@"
        "`!+31vhR@*5{r3^i3iK?%+cr(<q-Sw9Ej@fOhZZ|d}Hcur<YqP}2H1(%tl$PL5xhhfGvn5ETsXtA#x8!!nRB47=wB+w4PbJ9_Xo-<&Mrmh`9"
        "(nhy)?oF4ZyWP{<h4oqykLvR=C#9A^Fa0pe&;NeqIon+HY&#+ymIm)hxR+?cC|2_>!^}DWvf)nGh3LQay$Feo%+Z)?<cbzfyPu}56`#Fv{un"
        "wS8Fqn-B)p0u;hSX99O={`|=0x<WDMo@S_U`>!We9Qh@2DnW5`BIe2#ZA~`!hIXE;F8R<%smBv?ihbBwjzerd7gXE`w^6ghYhJQcQa^@RQ_("
        "AexN7gATu3OYkt*jYerS%429|G({%sUsAI#BYccE}ulRzbtHl0W<QtDg~aQ7>!@{1eFkiIiEeEo2pq5fb!?LsZZw*%S4Uq0hN}s+>;yCu>&h"
        ")8&NMKbbREpKMGtfmAuO*a~MxS)7T6KM$qq4tr=v&Bgi?H8<*LUFq+F>9#ZLGc2E^)mrx-p=8rPbjh}77)q%P^H6WP+tl5gMCo>J6w-FxUFo"
        "hpVd%~-c8nkAIHSge(?nd2On0}#$j#Aaj!<*pEK2O8TtGoKn535?&l|-M(ZtVBo}MgTOw!ZCA@MYQ^;D#V)+i?@zi^iD{{gjHF<S"
    ),
}
