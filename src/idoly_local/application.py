"""Shared game request handling for desktop and embedded mobile transports."""
from __future__ import annotations

import logging
from pathlib import Path
from google.protobuf.message import DecodeError
from . import codec
from .client_errors import ClientRefusal
from .rpc import RpcCode, RpcFailure
from .state import State
from .catalog import FixtureStore

LOG = logging.getLogger(__name__)

# 2100-01-01 UTC. The recovered title treats a zero refund start/end as
# unbounded, so zeros would expose the official refund flow. A future window
# keeps it inactive; shopInvalidStartDatetime=0 closes paid-shop entry.
LOCAL_REFUND_DATETIME_MS = 4102444800000


class _CapturedTraining:
    """Gives Home the season of a private image training capture, if there is one that can be shown.

    A capture fits one account with exactly its photos of that day. Home must open all the same when they have changed;
    the training screen still says what is wrong. While dream_training.py runs, nobody looks at the capture.
    """

    def __init__(self, dream, training):
        self._dream, self._training = dream, training

    def home_info(self, snapshot):
        if self._training is not None and self._training.enabled:
            return None
        try:
            return self._dream.home_info(snapshot)
        except (RpcFailure, ValueError):
            LOG.warning("Home opens without the captured image training, which does not fit this account")
            return None


class Application:
    def __init__(self, schema, state: State, fixtures, profile="local", master_response: bytes | None = None,
                 master_dir=None, *, experimental_main_live=False, live_engine=None,
                 dream_catalog_path=None, pvp_catalog_path=None,
                 photo_scene_access=None, photo_image_urls=None, media_mode=False, media_settings=None,
                 event_settings=None, love_display_text=None, runtime=None):
        if type(experimental_main_live) is not bool:
            raise ValueError("Experimental main live must be an explicit boolean")
        if type(media_mode) is not bool:
            raise ValueError("Media mode must be an explicit boolean")
        self.schema = schema
        self.state = state
        self.fixtures = fixtures
        self.profile = profile
        self.master_response = master_response
        self.media_mode = media_mode
        self.media_master_version = None
        if master_response is not None:
            try:
                self.media_master_version = schema.response_type("/api.Master/Get").FromString(
                    master_response).masterTag.version
            except DecodeError:
                raise ValueError(("Media" if media_mode else "Client") + " client master response is malformed") from None
            if not self.media_master_version:
                raise ValueError(("Media" if media_mode else "Client") + " client master response has no version")
        self.media_stories = None
        self.media_panorama = None
        self.company_reads = None
        self.excursions = None
        if media_mode:
            from .media_stories import MediaStories
            from .media_panorama import MediaPanorama
            from .company import CompanyReads
            from .excursion import Excursions
            self.media_stories = MediaStories(schema, state, profile, master_dir)
            self.media_panorama = MediaPanorama(schema, state, profile, master_dir)
            self.company_reads = CompanyReads(schema, state, profile, master_dir, media_mode=True)
            self.excursions = Excursions(schema, state, profile, master_dir, media_mode=True)
            if photo_scene_access is None:
                from .media_scenes import prepare_media_scenes
                photo_scene_access = prepare_media_scenes(master_dir)
        from .feature_routes import FeatureRoutes
        from .gameplay import Gameplay
        from .quest import Quest
        from .tutorial_replay import TutorialReplays
        from .tutorial_progression import TutorialProgression
        from .tutorial_messages import TutorialMessages
        from .lessons import OrdinaryLessons
        from .social import SocialInbox
        from .story_catalog import StoryCatalog
        from .story_reads import StoryReads
        from .appearance import Appearance
        from .profile_names import ProfileNames
        from .profile_messages import ProfileMessages
        from .profile_emblems import ProfileEmblems
        from .profile_preferences import ProfilePreferences
        from .photo_preferences import PhotoPreferences
        from .profile_favorites import ProfileFavorites
        from .profile_top import ProfileTop
        from .profile_directory import ProfileDirectory
        from .card_level_missions import CardLevelMissions
        from .dream import Dream
        from .dream_training import DreamTraining
        from .pvp import Pvp
        from .photo_shooting import PhotoShootings
        from .photo_names import PhotoNames
        from .home_talk import HomeTalks
        from .profile_layout import ProfileLayout
        self.features = FeatureRoutes(schema, state, profile, master_dir, media_mode=media_mode,
                                      live_engine=live_engine if experimental_main_live else None, runtime=runtime)
        features = self.features.context
        self.lessons = OrdinaryLessons(schema, state, profile, master_dir, features=features)
        self.social = SocialInbox(schema)
        self.stories = StoryCatalog(schema, master_dir)
        self.story_reads = StoryReads(schema, state, profile, master_dir, story_catalog=self.stories,
                                      fixtures=self.fixtures, extra_fixture=self._story_extra_fixture,
                                      event_fixture=self._story_event_fixture, features=features)
        self.appearance = Appearance(schema, state, profile, master_dir)
        self.profile_names = ProfileNames(schema, state, profile)
        self.profile_messages = ProfileMessages(schema, state, profile)
        self.profile_emblems = ProfileEmblems(schema, state, profile, master_dir)
        self.profile_preferences = ProfilePreferences(schema, state, profile, master_dir)
        self.photo_preferences = PhotoPreferences(schema, state, profile)
        self.profile_favorites = ProfileFavorites(schema, state, profile, master_dir)
        from .love import Love
        self.love = Love(schema, state, profile, master_dir, event_settings=event_settings,
                         media_mode=media_mode, display_text=love_display_text)
        self.dream = Dream(schema, state, profile, master_dir, catalog_path=dream_catalog_path)
        self.pvp = Pvp(schema, state, profile, master_dir, catalog_path=pvp_catalog_path)
        self.photo_shootings = PhotoShootings(schema, state, profile, master_dir,
            scene_access=photo_scene_access, image_urls=photo_image_urls, media_mode=media_mode,
            media_settings=media_settings)
        self.photo_names = PhotoNames(schema, state, profile)
        self.home_talks = HomeTalks(schema, state, profile, master_dir, media_mode=media_mode, features=features)
        self.profile_layout = ProfileLayout(schema, state, profile)
        self.main_lives = None
        if experimental_main_live:
            from .main_live import MainLives
            self.main_lives = MainLives(schema, state, profile, master_dir, engine=live_engine, enabled=True,
                                        features=features)
        # Media-only entry markers may put Home beyond the first main area.
        # Its gallery has no passive reward accrual; ordinary lesson clocks
        # support the first area and must remain exclusive to normal play.
        self.gameplay = Gameplay(schema, state, profile, master_dir,
                                 lessons=None if media_mode else self.lessons, stories=self.stories,
                                 story_extra_fixture=self._story_extra_fixture,
                                 dream=_CapturedTraining(self.dream, features.feature(DreamTraining)))
        # One catalog: the largest tables take tens of megabytes per copy. And one parsed account for all of Home.Enter.
        self.gameplay.catalog, self.gameplay._snapshot = features.catalog, features.glance
        self.profile_top = ProfileTop(schema, state, profile, self.gameplay.catalog)
        self.profile_directory = ProfileDirectory(schema, state, profile, self.gameplay.catalog,
                                                  self.profile_preferences)
        self.card_level_missions = CardLevelMissions(schema, state, profile, master_dir)
        self.tutorial_progression = TutorialProgression(schema, state, profile, master_dir)
        self.tutorial_messages = TutorialMessages(schema, state, profile, master_dir)
        self.tutorial_replays = TutorialReplays(schema, state, profile, master_dir)
        self.quest = Quest(schema, state, profile, master_dir, tutorial_replays=self.tutorial_replays,
                           pvp=self.pvp, features=features)
        self.public_fixtures = FixtureStore(Path(master_dir).parent / "public-fixtures", schema) if master_dir is not None else None

    def _story_extra_fixture(self):
        """Use the same account eligibility for Home, lists and read actions."""
        if self.media_mode:
            return None
        from .story_reads import _private_story_permissions
        return _private_story_permissions(self.schema, self.fixtures, "/api.Story/ListExtra")

    def _story_event_fixture(self):
        if self.media_mode:
            return None
        from .story_reads import _private_story_permissions
        return _private_story_permissions(self.schema, self.fixtures, "/api.Story/ListEvent")

    def _fill_love_home(self, raw):
        """Apply only configured Love fields; otherwise preserve captured wire bytes."""
        result = self.schema.response_type("/api.Home/Enter").FromString(raw)
        if "loveInfo" not in result.DESCRIPTOR.fields_by_name:
            return raw
        info = self.love.home_info()
        changed = False
        # Only explicit local sidecar ownership can replace a captured delta.
        # Imported UserLove rows without that state retain their original policy.
        common_field = result.DESCRIPTOR.fields_by_name.get("commonResponse")
        if common_field is not None and "updatedData" in common_field.message_type.fields_by_name:
            update = result.commonResponse.updatedData
            if "loves" in update.DESCRIPTOR.fields_by_name:
                owned = [row for row in update.loves
                         if self.state.love_progress(self.profile, row.loveId) is not None]
                if owned:
                    snapshot = self.state.snapshot(self.profile)
                    if snapshot is None or snapshot[1] != self.schema.fingerprint:
                        raise RpcFailure(RpcCode.FAILED_PRECONDITION, "Local Love account snapshot is not ready")
                    current = self.schema.response_type("/api.User/Get").FromString(snapshot[0])
                    by_id = {row.loveId: row for row in current.loves}
                    for row in owned:
                        if row.loveId not in by_id:
                            raise RpcFailure(RpcCode.FAILED_PRECONDITION, "Local Love progress is inconsistent")
                        if row.SerializeToString() != by_id[row.loveId].SerializeToString():
                            row.CopyFrom(by_id[row.loveId])
                            changed = True
        event_field = result.DESCRIPTOR.fields_by_name.get("eventInfo")
        has_events = event_field is not None and "loveEventInfos" in event_field.message_type.fields_by_name
        if info is None:
            if result.loveInfo.SerializeToString():
                result.ClearField("loveInfo")
                result.loveInfo.SetInParent()
                changed = True
            if has_events and result.eventInfo.loveEventInfos:
                result.eventInfo.ClearField("loveEventInfos")
                changed = True
            return result.SerializeToString() if changed else raw
        love, events = info
        result.loveInfo.CopyFrom(love)
        if has_events:
            result.eventInfo.ClearField("loveEventInfos")
            result.eventInfo.loveEventInfos.extend(events)
        return result.SerializeToString()

    def handle(self, path, raw, context):
        method = self.schema.methods.get(path)
        if method is None or method.client_streaming or method.server_streaming:
            context.abort(RpcCode.UNIMPLEMENTED, "Unsupported local RPC method")
        # Deserialize here so malformed traffic maps to INVALID_ARGUMENT instead
        # of gRPC's generic INTERNAL serializer failure. Never log request bodies.
        try:
            plain = codec.decode(raw)
            self.schema.request_type(path).FromString(plain)
        except (ValueError, DecodeError):
            context.abort(RpcCode.INVALID_ARGUMENT, "Malformed encrypted protobuf request")
        response_type = self.schema.response_type(path)
        LOG.info("RPC %s", path)
        # Auth.Login deliberately ignores firebaseIDToken: this is a single local
        # profile, with no online token validation, refresh, or credential storage.
        if path == "/api.Auth/Login":
            token, profile = self.state.login(self.profile)
            result = response_type(gameAuthToken=token)
            result.userPublic.serverUserId = profile["server_id"]
            result.userPublic.publicUserId = profile["public_id"]
            return result.SerializeToString()
        if path == "/api.System/Check":
            result = response_type(keepAliveTimeMilliseconds=60000, keepAliveTimeoutMilliseconds=20000)
            result.maintenanceInfo.inMaintenance = False
            result.reviewInfo.inReview = False
            return result.SerializeToString()
        if path in ("/api.System/GetMetadata", "/api.System/CheckApp"):
            return response_type().SerializeToString()
        if path == "/api.Refund/GetTerm":
            # TitlePresenter calls this immediately after System.Check, before
            # Auth.Login. It is an anonymous schedule query, not account data.
            # Local profiles have no official cash purchase/refund operations.
            return response_type(startDatetime=LOCAL_REFUND_DATETIME_MS,
                                 endDatetime=LOCAL_REFUND_DATETIME_MS,
                                 shopInvalidStartDatetime=0).SerializeToString()
        # These title-screen text APIs are anonymous in the Toolkit's observed
        # official flow, and may be needed before a local login is possible.
        if path in ("/api.Master/Rule", "/api.Master/GetHelpCategory"):
            response = self.fixtures.get(path, plain)
            if response is None and self.public_fixtures is not None:
                response = self.public_fixtures.get(path, plain)
            if response is not None:
                return response
            context.abort(RpcCode.UNIMPLEMENTED, "No local text fixture for " + path)
        metadata = dict(context.invocation_metadata())
        if not self.state.authenticated(metadata.get("x-auth-token", ""), self.profile):
            context.abort(RpcCode.UNAUTHENTICATED, "Local Auth.Login is required")
        if path == "/api.Master/Get" and self.master_response is not None:
            return self.master_response
        if path == "/api.Master/GetVersion" and self.media_master_version is not None:
            return self.schema.response_type(path)(version=self.media_master_version).SerializeToString()
        if self.media_stories is not None:
            try:
                media_response = self.media_stories.handle(path, plain)
            except RpcFailure as failure:
                context.abort(failure.code, failure.details)
            except ValueError:
                context.abort(RpcCode.FAILED_PRECONDITION, "Media story catalog is not ready")
            if media_response is not None:
                return media_response
        # An explicit imported User.Get is authoritative account data. Never
        # replay a legacy capture over it, including when replacing sandbox.
        # Other capture-backed routes retain their documented replay behavior.
        if path == "/api.User/Get" and (self.state.starter_version(self.profile) == 0
                or self.state.has_love_progress(self.profile)):
            snapshot = self.state.snapshot(self.profile)
            if snapshot is None or snapshot[1] != self.schema.fingerprint:
                context.abort(RpcCode.FAILED_PRECONDITION, "Imported local profile is not ready for this schema")
            return snapshot[0]
        # Media ownership is the dedicated database's live state. Captured
        # account responses must not shadow it or undo a media selection.
        if path.startswith("/api.Love/"):
            try:
                response = self.love.handle(path, plain)
            except RpcFailure as failure:
                context.abort(failure.code, failure.details)
            except ValueError:
                context.abort(RpcCode.FAILED_PRECONDITION, "Local Love catalog is not ready")
            if response is not None:
                return response
        response = None if self.media_mode else self.fixtures.get(path, plain)
        if response is not None:
            if path != "/api.Home/Enter":
                return response
            try:
                return self._fill_love_home(response)
            except RpcFailure as failure:
                context.abort(failure.code, failure.details)
            except (ValueError, DecodeError):
                context.abort(RpcCode.FAILED_PRECONDITION, "Local Love Home data is not ready")
        if path == "/api.User/Get":
            snapshot = self.state.snapshot(self.profile)
            if snapshot is not None:
                payload, schema_sha256 = snapshot
                if schema_sha256 != self.schema.fingerprint:
                    context.abort(RpcCode.FAILED_PRECONDITION, "Profile snapshot uses a different schema; import it with the current schema")
                return payload
        request_ids = [value for key, value in context.invocation_metadata() if key == "x-app-request-id"]
        request_id = request_ids[0] if len(request_ids) == 1 else None
        try:
            if path in ("/api.Story/ListEvent", "/api.Story/ListExtra"):
                captured = (self._story_extra_fixture() if path == "/api.Story/ListExtra"
                            else self._story_event_fixture())
                if captured is not None:
                    return captured
            response = self.features.handle(path, plain, request_id)
            if response is None:
                response = self.gameplay.handle(path, plain)
            if response is not None and path == "/api.Home/Enter":
                response = self.features.fill_home(self._fill_love_home(response), self.main_lives)
            if response is not None and self.media_stories is not None and path == "/api.Home/Enter":
                home = response_type.FromString(response)
                self.media_stories.fill_home(home)
                if self.photo_shootings is not None:
                    self.photo_shootings.fill_home(home)
                response = home.SerializeToString()
            if response is None:
                response = self.home_talks.handle(path, plain, request_id=request_id)
            if response is None:
                response = self.dream.handle(path, plain)
            if response is None:
                response = self.pvp.handle(path, plain)
            if response is None and self.company_reads is not None:
                response = self.company_reads.handle(path, plain)
            if response is None and self.excursions is not None:
                response = self.excursions.handle(path, plain)
            if response is None:
                response = self.photo_shootings.handle(path, plain)
            if response is None and self.media_panorama is not None:
                response = self.media_panorama.handle(path, plain)
            if response is None:
                response = self.photo_names.handle(path, plain)
            if response is None:
                response = self.profile_layout.handle(path, plain)
            if response is None:
                response = self.lessons.handle(path, plain, request_id=request_id)
            if response is None:
                response = self.social.handle(path, plain)
            if response is None:
                response = self.stories.handle(path, plain)
            if response is None:
                response = self.story_reads.handle(path, plain, request_id=request_id)
            if response is None:
                response = self.appearance.handle(path, plain)
            if response is None:
                response = self.profile_names.handle(path, plain)
            if response is None:
                response = self.profile_messages.handle(path, plain)
            if response is None and path == "/api.Photo/SwitchLock":
                if request_id is None:
                    raise RpcFailure(RpcCode.INVALID_ARGUMENT,
                                     "One x-app-request-id is required for a photo toggle")
                response = self.photo_preferences.handle(path, plain, request_id=request_id)
            if response is None:
                response = self.profile_preferences.handle(path, plain)
            if response is None:
                response = self.profile_emblems.handle(path, plain)
            if response is None:
                response = self.profile_favorites.handle(path, plain)
            if response is None:
                response = self.profile_top.handle(path, plain)
            if response is None:
                response = self.profile_directory.handle(path, plain)
            if response is None:
                response = self.card_level_missions.handle(path, plain)
            if response is None and self.main_lives is not None:
                if path == "/api.Quest/Start" and request_id is None:
                    raise RpcFailure(RpcCode.INVALID_ARGUMENT, "One x-app-request-id is required for a local live")
                response = self.main_lives.handle(path, plain, request_id=request_id)
            if response is None:
                response = self.tutorial_progression.handle(path, plain)
            if response is None:
                response = self.tutorial_messages.handle(path, plain)
            if response is None:
                response = self.tutorial_replays.handle(path, plain)
            if response is None:
                response = self.quest.handle(path, plain)
        except RpcFailure as failure:
            if path == "/api.Photo/CheckExpressionShooting":
                try:
                    context._photo_expression_facts = self.photo_shootings.expression_rejection_facts(
                        path, failure.code, plain)
                except Exception:
                    # Advisory diagnostics cannot replace the original error.
                    pass
            if isinstance(failure, ClientRefusal):
                context.set_trailing_metadata(failure.metadata)
            context.abort(failure.code, failure.details)
        except ValueError:
            context.abort(RpcCode.FAILED_PRECONDITION, "Local profile or master catalog is not ready for this action")
        if response is not None:
            self.features.observe(path)
            return response
        context.abort(RpcCode.UNIMPLEMENTED, "No local handler or response fixture for " + path)
