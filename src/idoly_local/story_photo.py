"""Photos of story episodes and card stories.

The game plays the story, lets the player stop it for shots, and saves each
chosen shot with a request of its own (0x59cfb4c). An episode is released for
that once, for one ticket (0x6658ad0); a card story needs none (0x599dd04).
The photos themselves are made by photo_create.py. See docs/photo-saving.md.
"""
from __future__ import annotations

from .card_growth import function_open
from .feature_context import Feature
from .grants import STORY_TICKET, Resource
from .photo_create import PhotoCreation, Scene, Shot
from .rpc import RpcCode, RpcFailure

# --- Local rules ---
# Officially a ticket came from events and a monthly exchange for event medals. Neither brings one here, so every
# first login of a day brings DAILY_TICKETS while fewer than MOST_TICKETS are held. The exchange booth sells
# another one a month (shop_catalog.py). The media account always holds MOST_TICKETS and uses none up.
DAILY_TICKETS, MOST_TICKETS = 1, 30
_EVENT = "ストーリー"  # The kind of place that a photo names. No capture shows the official word.
# A shot without a known idol belongs to the idol of the card, or else to the idol that the masters name for it
# (Setting.storyPhotoShootingDefaultCharacterId). The help says that the idol and the picture may differ.

_ACTIVATE, _CHECK, _CREATE = ("/api.Photo/" + name for name in (
    "ActivateStoryEpisodeShooting", "CheckStoryEpisodeShooting", "CreateStoryEpisodeShootings"))
_CARD_CHECK, _CARD_CREATE = "/api.Photo/CheckCardStoryShooting", "/api.Photo/CreateCardStoryShootings"
_ROUTES = frozenset((_ACTIVATE, _CHECK, _CREATE, _CARD_CHECK, _CARD_CREATE))
_LIST = "/api.Photo/ListShooting"
_LOCK = 37  # FunctionLock: main area 2.
TICKET_POINTS = 7  # PointType
_UNREAD = 1  # StoryStatusType. A row without a status could not be read any more (story_reads.py).
_TABLES = ("Setting", "Condition", "FunctionLock", "Item", "Character", "Card")


def _fail(reason, code=RpcCode.FAILED_PRECONDITION):
    raise RpcFailure(code, "Local story photo: " + reason)


class StoryPhotos(Feature):
    """The five story requests of /api.Photo, and the tickets that release an episode."""

    media = True

    def __init__(self, context):
        super().__init__(context)
        self._complete = context.catalog.available(*_TABLES)

    def _photos(self) -> PhotoCreation | None:
        """The feature that makes photos, while the running game client can save them."""
        photos = self.context.feature(PhotoCreation) if self._complete else None
        return photos if photos is not None and photos.can_save else None

    def handle(self, path, plain, request_id):
        photos = self._photos() if path in _ROUTES or path == _LIST and self.context.media_mode else None
        if photos is None:
            return None
        if path == _LIST:  # The first page of every photo; photo_shooting.py answers it and names the tickets.
            if self._held(self.context.read()) < MOST_TICKETS:
                self.context.mutate(path, plain, self._stock)
            return None
        if path == _ACTIVATE:
            return self.context.mutate(path, plain, self._activate, request_id=request_id, receipt=True)
        if path in (_CHECK, _CARD_CHECK):
            return photos.open_scene(path, plain, self._scene)
        return photos.create_photos(path, plain, request_id, self._shots, self._scene)

    # Tickets.

    @staticmethod
    def _held(snapshot) -> int:
        return sum(row.amount for row in snapshot.points if row.pointType == TICKET_POINTS)

    def _bring(self, tx, tickets):
        self.context.grants.grant(tx, [Resource(STORY_TICKET, "", tickets)])

    def _stock(self, tx):
        self._bring(tx, MOST_TICKETS - self._held(tx.snapshot))

    def on_login(self, tx, login):
        if (login.first_today and self._photos() is not None and self._held(tx.snapshot) < MOST_TICKETS
                and function_open(tx, _LOCK)):
            self._bring(tx, DAILY_TICKETS)

    def _activate(self, tx):
        self._open(tx)
        part, story = self._episode(tx)
        row = next((row for row in tx.snapshot.stories if row.storyId == story), None)
        if row is None:
            row = tx.snapshot.stories.add(storyId=story, statusType=_UNREAD)
        if not row.isUseActivatePhotoShootingStoryTicket:
            if not self.context.media_mode:
                self.context.grants.consume(tx, [Resource(STORY_TICKET, "", 1)])
            row.isUseActivatePhotoShootingStoryTicket = True
        tx.touch(row)

    # Scenes.

    def _open(self, tx):
        if not self.context.media_mode and not function_open(tx, _LOCK):
            _fail("the photos of stories are not open yet")

    def _episode(self, tx) -> tuple[dict, str]:
        """The part and the Story identity of the requested episode, when the account can read it."""
        request, catalog = tx.request, self.context.catalog
        part = catalog.ids("StoryPart", required=True).get(request.storyPartId)
        episode = next((row for chapter in (part or {}).get("chapters", ())
                        if (chapter["chapter"], chapter["route"]) == (request.chapter, request.route)
                        for row in chapter["episodes"] if row["episode"] == request.episode), None)
        if episode is None:
            _fail("unknown story episode", RpcCode.INVALID_ARGUMENT)
        satisfied = self.context.conditions.satisfied
        if not episode["isReleased"] or not all(satisfied(row.get(name, ""), tx.snapshot, tx.now_ms)
                                                for row in (part, episode)
                                                for name in ("viewConditionId", "unlockConditionId")):
            _fail("this story episode is not open yet")
        return part, episode["storyId"]

    def _card_story(self, tx) -> tuple[dict, str]:
        """The card and the Story identity of the requested card story, when the account can read it."""
        request = tx.request
        master = self.context.catalog.ids("Card", required=True).get(request.cardId)
        stories = master["stories"] if master is not None else ()
        if not 0 < request.number <= len(stories):
            _fail("unknown card story", RpcCode.INVALID_ARGUMENT)
        story = stories[request.number - 1]["storyId"]
        card = next((row for row in tx.snapshot.cards if row.cardId == request.cardId), None)
        saved = next((row for row in tx.snapshot.stories if row.storyId == story), None)
        # A reset card keeps the row of a story that it cannot show any more.
        if card is None or (saved.isInvalid if saved is not None else story not in self.context.cards.stories(card)):
            _fail("this card story is not open yet")
        return master, story

    def _scene(self, tx) -> Scene:
        """Check the story as before the scene, also when its photos are saved."""
        self._open(tx)
        of_card = tx.path in (_CARD_CHECK, _CARD_CREATE)
        master, story = self._card_story(tx) if of_card else self._episode(tx)
        row = next((row for row in tx.snapshot.stories if row.storyId == story), None)
        if not of_card and (row is None or not row.isUseActivatePhotoShootingStoryTicket):
            _fail("this story episode has not been released with a ticket")
        cast = ()
        if tx.path in (_CREATE, _CARD_CREATE):
            shots, films = tx.request.createShootingParams, self.context.catalog.ids("Item", required=True)
            if any(films.get(shot.itemId, {}).get("isPhotoShootingCharacterOnly") for shot in shots):
                _fail("a film for photos of one idol cannot be used in a story")
            if row is None:
                row = tx.snapshot.stories.add(storyId=story, statusType=_UNREAD)
            row.isPhotoShot = True
            tx.touch(row)
            shown = {shot.mainCharacterId for shot in shots}
            if len(shown) == 1 and shown <= self.context.catalog.ids("Character", required=True).keys():
                cast = tuple(shown)
        return Scene(master["name"].replace("\n", ""), _EVENT, cast)

    def _shots(self, request) -> list[Shot]:
        idols, cards = (self.context.catalog.ids(table, required=True) for table in ("Character", "Card"))
        owner = cards.get(getattr(request, "cardId", ""), {}).get("characterId")
        usual = owner or self.context.catalog.setting().get("storyPhotoShootingDefaultCharacterId", "")
        return [Shot(row.photoImageId, row.itemId, row.mainCharacterId if row.mainCharacterId in idols else usual)
                for row in request.createShootingParams]
