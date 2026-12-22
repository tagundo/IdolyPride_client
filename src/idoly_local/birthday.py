"""The player's own birthday: three idols, one scene and one decoration each.

The scenes, images and decorations are original, and the 6.1.1 client fixes how
the screen works: exactly three idols, the first of whom greets the player at
the login. How long the event lasts, who comes and what the short lines say was
known to the official server alone. The local answers stand together in the
table below and are described in docs/birthday-event.md.
"""
from __future__ import annotations

from calendar import isleap
from datetime import date
import re
from typing import NamedTuple

from .client_errors import ClientError, ClientRefusal
from .feature_context import Feature
from .grants import DECORATION, Resource, write_results
from .periods import jst_date
from .profile_directory import ProfileDirectory
from .profile_preferences import preference_master_rows
from .rpc import RpcCode, RpcFailure

# ---- Local rules: no source has them. Change them here, and in docs/birthday-event.md. ----
EVENT_DAYS = 7  # From 00:00 JST of the birthday.
NOTICE_DAYS = 7  # How long before the birthday Home announces it once.
OUTFIT = "cos-{}-casl-00"  # What the idols wear on the screen: the basic outfit that all of them have.
BANNER_ORDER = 1  # The place in the event list of Home.
TEXTS = {
    # Beside each idol on the birthday screen, in two short lines. A label, not words of the idol.
    "bubble": {"ja": "誕生日\nストーリー", "ko": "생일\n스토리", "en": "Birthday\nStory"},
    "notice_title": {"ja": "誕生日イベントのお知らせ", "ko": "생일 이벤트 안내", "en": "Birthday event"},
    "notice_button": {"ja": "注力アイドルを設定する", "ko": "메인 아이돌 설정", "en": "Choose Main Idols"},
    "closed": {"ja": "誕生日イベントの開催期間外です。", "ko": "생일 이벤트 기간이 아닙니다.",
               "en": "The birthday event is not open."},
}
# --------------------------------------------------------------------------------------------

# The screen has three places. It reads one idol for each, and an empty reply breaks it (0x513aa54).
_PLACES = 3
_TOP, _WATCH, _REWARD, _LOG, _NOTICED = ("/api.Birthday/" + name for name in (
    "Top", "SetWatched", "ReceiveReward", "OutputWatchedLog", "SetWatchedRemindInfo"))
_REGISTER = "/api.Profile/UpdateBirthday"
_DOCUMENT = "birthday"
_LOCK = 32  # FunctionLockType_Birthday, which also shows the field in the profile (0x4326118).
_FAVORITES = 109  # LinkType_ProfileFavoriteCharacter.
_BANNER, _NOTICE_IMAGE, _SCENE = "img_banner_l_user-birthday", "user-birthday-advance-notice", "userhbd_01_"
_GIFT = re.compile(r"deco-user-birthday-([a-z]+)-01")


def check_birthday(document):
    """Refuse a record that this version did not write."""
    if (set(document) != {"version", "notice", "years"} or document["version"] != 1
            or type(document["notice"]) is not int or not 0 <= document["notice"] <= 9999
            or type(document["years"]) is not dict):
        raise ValueError("unknown birthday record")
    for year, row in document["years"].items():
        if re.fullmatch(r"[1-9][0-9]{3}", year) is None or type(row) is not dict or set(row) != {"idols", "watched"}:
            raise ValueError("unknown birthday year")
        for names in row.values():
            if type(names) is not list or any(type(name) is not str or not name for name in names):
                raise ValueError("invalid birthday idols")
        idols, watched = set(row["idols"]), set(row["watched"])
        if (len(row["idols"]) != _PLACES or len(idols) != _PLACES
                or len(row["watched"]) != len(watched) or not watched <= idols):
            raise ValueError("invalid birthday idols")


def _birthday(profile, year: int) -> date | None:
    """The registered birthday in this year. The original help moves 29 February to the 28th in a common year."""
    month, day = profile.birthMonth, profile.birthDay
    if (month, day) == (2, 29) and not isleap(year):
        day = 28
    try:
        return date(year, month, day)
    except (ValueError, OverflowError):
        return None  # 0/0 while nothing is registered.


class _Idol(NamedTuple):
    order: int
    scene: str
    costume: str
    decoration: str


class _Event(NamedTuple):
    """One birthday. Its year is part of each identity, so an old request never touches a new event."""

    year: int
    idols: list[str]
    watched: list[str]

    def identity(self, idol: str) -> str:
        return f"{self.year}-{idol}"

    def unwatched(self) -> list[str]:
        return [self.identity(idol) for idol in self.idols if idol not in self.watched]


class Birthdays(Feature):
    """Opens the birthday screen for a week a year and gives its decorations once."""

    documents = {_DOCUMENT: check_birthday}

    def __init__(self, context):
        super().__init__(context)
        self._loaded = None
        self._condition = ""
        self._profiles = ProfileDirectory(context.schema, context.state, context.profile, context.catalog, None)

    @property
    def _idols(self) -> dict[str, _Idol]:
        """Every idol that has a scene and a decoration; {} while a master is missing."""
        if self._loaded is None:
            self._loaded = self._load()
        return self._loaded

    def _load(self):
        catalog = self.context.catalog
        if _TOP not in self.context.schema.methods or not catalog.available(
                "Character", "Costume", "FunctionLock", "Condition"):
            return {}
        try:
            decorations = preference_master_rows(catalog, "Decoration")
        except RpcFailure:
            return {}  # A payload of another version.
        characters, costumes, idols = catalog.ids("Character"), catalog.ids("Costume"), {}
        for row in decorations:
            found = _GIFT.fullmatch(row["id"])
            master = characters.get("char-" + found[1]) if found is not None else None
            if master is not None:
                outfit = OUTFIT.format(found[1])
                idols[master["id"]] = _Idol(master["order"], _SCENE + found[1], outfit if outfit in costumes
                                            else master["defaultCostumeId"], row["id"])
        locks = [row["unlockConditionId"] for row in catalog.rows("FunctionLock") if row["type"] == _LOCK]
        if len(idols) < _PLACES or len(locks) != 1:
            return {}
        self._condition = locks[0]
        return idols

    def handle(self, path, plain, request_id):
        if path == _REGISTER:
            return self._register(plain)
        answers = {_TOP: self._top, _WATCH: self._watch, _REWARD: self._receive, _LOG: self._log,
                   _NOTICED: self._noticed}
        if path not in answers:
            return None
        if not self._idols:
            raise RpcFailure(RpcCode.FAILED_PRECONDITION, "Local birthday: the original tables are missing")
        return self.context.mutate(path, plain, answers[path], request_id=request_id, receipt=path == _REWARD)

    def on_login(self, tx, login):
        self._greet(tx.response, tx.snapshot, tx.load(_DOCUMENT), tx.now_ms)

    def fill_home(self, home, snapshot):
        event = self._event(snapshot, self.context.document(_DOCUMENT), self.context.now_ms())
        if event is not None:
            info = home.eventInfo.homeBirthdayInfo
            info.bannerAssetId, info.order = _BANNER, BANNER_ORDER
            info.isRemainingUnwatched = bool(event.unwatched())
            info.isRemainingReceivableReward = bool(self._waiting(event, snapshot))

    def _year(self, snapshot, now_ms, days: range) -> int | None:
        """The year of the birthday that was this many days ago, while the original function is open."""
        if self._idols and self.context.conditions.satisfied(self._condition, snapshot, now_ms):
            today = date(*jst_date(now_ms))
            for year in (today.year - 1, today.year, today.year + 1):
                birthday = _birthday(snapshot.profile, year)
                if birthday is not None and (today - birthday).days in days:
                    return year
        return None

    def _event(self, snapshot, document, now_ms) -> _Event | None:
        """The birthday of this week. The idols are settled when the first scene is watched."""
        year = self._year(snapshot, now_ms, range(EVENT_DAYS))
        if year is None:
            return None
        saved = document["years"].get(str(year)) if document is not None else None
        if saved is None:
            return _Event(year, self._choose(snapshot), [])
        return _Event(year, **saved) if set(saved["idols"]) <= self._idols.keys() else None

    def _open(self, tx) -> _Event:
        event = self._event(tx.snapshot, tx.load(_DOCUMENT), tx.now_ms)
        if event is None:
            # The client shows the text and loads Home again (0x4771bc4).
            raise ClientRefusal(RpcCode.FAILED_PRECONDITION, "Local birthday: the event is not open",
                                ClientError.CONDITION_INVALID, message=self._text("closed"))
        return event

    def _choose(self, snapshot) -> list[str]:
        """The player's favourites in their order, then the idols with the most reliability.

        A new local account starts with five favourites that nobody chose. The client adds none to a list of
        three or more (0x4319718), so a longer list is still that start, at most with one removed.
        """
        reliability = {row.characterId: row.reliability for row in snapshot.characters}
        others = sorted(self._idols, key=lambda idol: (-reliability.get(idol, -1), self._idols[idol].order))
        favorites = snapshot.profile.favoriteCharacterIds
        chosen = [idol for idol in favorites if idol in self._idols] if len(favorites) <= _PLACES else []
        return list(dict.fromkeys(chosen + others))[:_PLACES]

    def _waiting(self, event, snapshot) -> list[str]:
        """The idols whose decoration can be received. An owned one is never given again."""
        owned = {row.decorationId for row in snapshot.decorations}
        return [idol for idol in event.idols if idol in event.watched and self._idols[idol].decoration not in owned]

    def _text(self, name) -> str:
        return TEXTS[name][getattr(self.context.runtime, "language", "ja")]

    def _scene(self, info, event, idol):
        info.birthdayId, info.advAssetId = event.identity(idol), self._idols[idol].scene

    def _greet(self, response, snapshot, document, now_ms):
        """What the client opens by itself: the scene of the first idol, or the notice before the birthday.

        The screen then lets the second and the third idol come in one after the other (0x5136eb0), so only the
        first one greets. The client logs in again when it returns to Home after a greeting (0x5673fe0). Another
        greeting in that reply would send the player back to the screen.
        """
        event = self._event(snapshot, document, now_ms)
        if event is not None:
            if not event.watched:
                self._scene(response.birthdayAdvInfo, event, event.idols[0])
            return
        year = self._year(snapshot, now_ms, range(-NOTICE_DAYS, 0))
        if year is not None and (document is None or document["notice"] != year):
            notice = response.birthdayRemindInfo
            notice.assetId, notice.linkType = _NOTICE_IMAGE, _FAVORITES
            notice.description, notice.linkTitle = self._text("notice_title"), self._text("notice_button")

    def _register(self, plain):
        """The registration itself stays in profile_directory. On the right day its reply opens the event."""
        document = self.context.document(_DOCUMENT)  # An unreadable record is refused before the date is saved.
        response = self.context.schema.response_type(_REGISTER).FromString(self._profiles.handle(_REGISTER, plain))
        self._greet(response, self.context.read(), document, self.context.now_ms())
        return response.SerializeToString()

    def _top(self, tx):
        event = self._open(tx)
        for idol in event.idols:
            row = tx.response.birthdayInfos.add(text=self._text("bubble"), costumeId=self._idols[idol].costume)
            self._scene(row.birthdayAdvInfo, event, idol)
        tx.response.unwatchedAdvBirthdayIds.extend(event.unwatched())
        tx.response.receivableRewardBirthdayIds.extend(map(event.identity, self._waiting(event, tx.snapshot)))

    def _watch(self, tx):
        """The client reports a scene before it plays. The first report settles who comes this year."""
        event = self._open(tx)
        idol = next((idol for idol in event.idols if event.identity(idol) == tx.request.birthdayId), None)
        if idol is None:
            raise RpcFailure(RpcCode.INVALID_ARGUMENT, "Local birthday: this idol does not come this year")
        if idol not in event.watched:
            event.watched.append(idol)
            document = self._document(tx)
            document["years"][str(event.year)] = {"idols": event.idols, "watched": event.watched}
            tx.store(_DOCUMENT, document)
        tx.response.unwatchAdvBirthdayIds.extend(event.unwatched())
        tx.response.receivableRewardBirthdayIds.extend(map(event.identity, self._waiting(event, tx.snapshot)))

    def _receive(self, tx):
        waiting = self._waiting(self._open(tx), tx.snapshot)
        if not waiting:
            raise RpcFailure(RpcCode.FAILED_PRECONDITION, "Local birthday: nothing can be received")
        gifts = [Resource(DECORATION, self._idols[idol].decoration, 1) for idol in waiting]
        write_results(self.context.grants.grant(tx, gifts), tx.response.rewards)

    def _log(self, tx):
        """Whether a scene was skipped. Nothing depends on it, so it is not kept."""
        opened = {_Event(year, **row).identity(idol)
                  for year, row in self._document(tx)["years"].items() for idol in row["watched"]}
        if tx.request.birthdayId not in opened:
            raise RpcFailure(RpcCode.INVALID_ARGUMENT, "Local birthday: this scene was not opened")

    def _noticed(self, tx):
        """The client reports the notice before it opens. After midnight there is nothing left to remember."""
        year, document = self._year(tx.snapshot, tx.now_ms, range(-NOTICE_DAYS, 0)), self._document(tx)
        if year is not None and document["notice"] != year:
            tx.store(_DOCUMENT, {**document, "notice": year})

    @staticmethod
    def _document(tx) -> dict:
        return tx.load(_DOCUMENT) or {"version": 1, "notice": 0, "years": {}}
