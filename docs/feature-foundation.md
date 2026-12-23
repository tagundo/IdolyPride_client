# Foundation for restored features

How to add a restored gameplay feature to the ordinary account. The foundation
gives every feature one transaction, one retry rule, one stat formula, one
reward helper and one dispatch list, so features can be written side by side.

## Which module holds what

Three rounds of restored features are merged. The table shows what the third one added: the modules of each topic, the
older files that belong to it, and its requests. Every topic also has one page in `docs/` and one file
`docs/rpc-scopes/<topic>.json`. A test file belongs to the topic that owns the module it tests, and
`tests/test_features_together.py` takes one account through all of them.

| Topic | Modules | Older files that belong to it | Requests |
| --- | --- | --- | --- |
| `towers` VENUS Tower, EX towers, high-score lives | `tower_live.py`, `contest_live.py` | `main_live.py`, `main_live_rules.py`, `quest.py`, `daily_live.py`, `live_opponents.py`, `live_replays.py`, `main_live_qa.py`, `live_rejection_diagnostics.py`, `tests/main_live_kit.py`, `docs/first-live-support.md`, `docs/rpc-scopes/lives.json`, the texts about the live switch | `Quest.ListTower`, `TowerTop`, `ListTowerRanking`, `ListContest`, `ListContestRanking`, `GetRankingLiveResult`; `Quest.Start` and `Quest.Top` |
| `lessons` Manager lessons 01 to 15 | `exercise.py` | `live_prepare.py`, `docs/live-local-rules.md` | `Exercise.*`, `Notice.Get` |
| `battle` VENUS battle against practice units | `practice_pvp.py` | `docs/venus-support.md`; `pvp.py` serves a private capture while the live switch is off | `Pvp.*` |
| `training` Image training | `dream_training.py`, `dream_plan.py` | `docs/event-preservation.md`; `dream.py` is pinned and serves a private capture while the live switch is off | `Dream.*`, `Quest.ListAsset` without a quest, `Photo.GetDreamBasePhotoEnhanceLevelInfos` |
| `jobs` Refresh, promotion, fan event | `activity_common.py`, `activity_tables.py`, `activity_refresh.py`, `activity_promotion.py`, `activity_fan_event.py` | none; `Activity.ReceiveLessonReward` and the instant lesson stay in `lessons.py` | the 16 job requests of `Activity.*`, `Tutorial.StartFanEvent`, `Tutorial.ReceivePromotionReward` |
| `office` Union check-in, staff, office | `guild.py`, `staff.py`, `company_growth.py` | `salary.py`; `company.py` keeps the media account | `Guild.List`, `Join`, `Top`; `Staff.*`; `Company.*`; `Story.ReadCharacterCompanyEnjoyStory` |
| `photos` Selling, quality, recipes, story photos | `photo_manage.py`, `photo_retouch.py`, `story_photo.py` | `photo_create.py`, `photo_shooting.py`, `photo_store.py`, `account_manager.py`, `shops.py`, `shop_catalog.py`, `docs/photo-saving.md`, `docs/shops.md` | `Photo.Delete`, `ExtendLimit`, `Enhance`, `Reroll`, `Retouch`, `SaleRecipe` and the five story requests |
| `outings` Outings and the daily photo report | `outings.py`, `photo_report.py` | `excursion.py`, `docs/rpc-scopes/outings.json` | `Excursion.*`, `Photo.CheckExcursionShooting`, `Photo.CreateExcursionShootings`, `Photo.Report` |
| `showcase` Goods case | `showcase.py`, `showcase_layout.py` | none | `Showcase.*`; `Shop.ListItem` and `Shop.Purchase` of its own shop |

- `towers`, `lessons`, `battle` and `training` all calculate lives with the same parts: see
  [Lives that are not main lives](#lives-that-are-not-main-lives).
- Left out: the VENUS Race, whose whole pace is known from no source; lessons 16 to 24, whose
  opponents were never recorded; union lives, the league and everything else that needs other players.
- A private capture of the VENUS or of image training holds only screens to read, of one season of the running official
  game. While the live switch is on, `battle` and `training` answer all of their requests instead, without a look at the
  capture; nothing of it is lost, and without the switch it is served as before. Home opens also when a capture does not
  fit the account any more. `tools/rpc_coverage.py` names the module of the live switch for these routes.
- `birthday.py` (`docs/birthday-event.md`, document `birthday`) and `fish_heaven.py`
  (`docs/fish-mini-game.md`, document `fish_heaven`) follow local rules only. No source holds the
  official ones, so every invented value stands in one block at the top of its module. The local rules of
  the third round are written in the same way and named as local in the page of the topic.
- `live_rejection_diagnostics.py` turns the exact refusal texts of `main_live.py`, `main_live_rules.py` and
  `live_prepare.py` into log reasons, for every request that starts a live; a text it does not know is logged as
  "unclassified". Whoever adds, changes or removes such a text brings the table up to date.
- The ruleset name has one source, `native-live-engine/source-manifest.json`; `live_engine.RULESET` repeats it and a
  test compares the two. `live_input.py` is pinned and keeps its own older name.
- While several topics are written side by side, do not edit the foundation files for one feature: `application.py`, `app_runtime.py`, `feature_context.py`,
  `feature_routes.py`, `restored_masters.py`, `restored_master_data.py`, `conditions.py`, `periods.py`,
  `card_projection.py`, `character_projection.py`, `grants.py`, `client_errors.py`, `runtime_facts.py`,
  `tutorial_gates.py`, `missions.py`, `mission_progress.py`, `gifts.py`, `photo_rules.py`, `state.py`,
  `h2_server.py`, `ios_host.py`, `tests/feature_kit.py`, `tests/test_feature_routes.py`. Report a gap instead.
- A change of the patched Condition pack in `client_master_patch.py` costs every player a download of 5.9 MB. Nothing in
  the third round was worth that; the mission screen of image training therefore shows the end of its last official season.
- Never edit a file listed in `SOURCE_COMPONENTS` of `tools/latest_server_data_pin.py` or
  `COMPONENTS` of `tools/korean_server_data_pin.py`. Both `load_pin()` checks must pass.
- `card_level_missions.py` must stay importable: the pinned `gameplay.py` imports
  `initialize_mission`, `mission_master` and `saved_mission` from it, and the media account, where
  `missions.py` is off, still raises and lists its one achievement there.
- `social.py` keeps its empty `Gift` lists. The media account still needs them, and
  `gifts.py` answers first for the ordinary account.
- In a round with several topics only the integrator edits `README.md`, `docs/gameplay-status.md`, `docs/client-setup.md`,
  `docs/protocol.md` with its list of requests that need `x-app-request-id`, the text of
  `docs/original-client-baseline.md`, this page and the owner guides `docs/restoration-round-*.md`.
- What the live switch covers is said in eight places of the apps: `experimental_main_live_notice` in the four
  `android-server/app/src/main/res/values*/strings.xml`, `macos-server/App.swift`, `macos-server/cross/appkit_ui.c`,
  `ios-unified/web/index.html` and, with the same Korean text as key, both translations in `ios-unified/web/app.js`.
  `ios-unified/README.md` and `macos-server/README.md` repeat it, and `app_runtime.py` writes a line of the server log.
  To find them: `grep -rnE '영역 1~125|areas 1 to 125|エリア1〜125'`. The manager lessons are 매니저 연수 everywhere, as in
  the Korean game texts.

### Merging without the problems of round 1

| What collided | Rule now |
| --- | --- |
| The RPC table and its counts, changed by everybody | They are generated. Write the scope notes of your RPCs in `docs/rpc-scopes/<topic>.json` and run `tools/rpc_coverage.py --master-dir ...`. After a merge conflict take either side of `docs/rpc-coverage-6.1.1.csv` and of the counts, and run it again. |
| `FEATURES`, the iOS module list and the two startup lists | Complete before the topics start. A further module is a gap to report. |
| Two topics that change one line of `Quest.Top` | Each fills its own fields in `fill_live_menu`. |
| One list of unanswered RPCs in `tests/test_feature_routes.py` | Gone. That file tests the foundation only. |
| Exact reply tests that broke when another feature added rows | Compare the rows of your own collections, and use `assert_reply_covers_changes` for the rest. |
| Tests that failed because another feature woke up in the kit | `settle`, `on_login` and `fill_home` must do nothing without their masters (`catalog.available(...)`). Pass your tables through `Kit(tables=...)`; `feature_kit.py` stays small. An embedded table is available everywhere, so ask for a shipped one as well. |
| Tests that fixed which tutorials, notices, events, areas, answers or office missions exist, and broke when a feature of another topic named one more | Such a test calls `quiet(monkeypatch, *keep)` of `feature_kit.py`: only the classes in `keep` name something. The files that nobody owns do so already, and `tests/test_features_together.py` looks only for a second owner. Set these attributes on the class, as a value or a property, not in `__init__`. |
| Device checks that compare whole accounts | `main_live_qa.py` accepts missions, notices, messages and schedules of other features. Say in your report which rows you add to other replies. |
| Rules that only the finished round shows | Keep the order of `FEATURES`: it is the order of `on_login` and `settle`. |

Commit generated files last and in their own commit.

A new worktree has no client descriptor, because `data/` is ignored: without `data/protocol/idolypride-6.1.1.pb`
almost every feature test is skipped and the run still looks green. Copy it first. The tests with the real calculator
need `IDOLY_LIVE_LIBRARY`, `IDOLY_LIVE_MASTER_DIR` and `IDOLY_LIVE_RULESET`. Name `tests/test_account_manager.py`
first in a run that contains `test_app_runtime.py`, `test_octo_app_runtime.py` or `test_main_live_runtime.py`.

## A feature

A feature is a subclass of `Feature` (`feature_context.py`) in the ordered list
`FEATURES` of `feature_routes.py`. Main lives keep `Quest.Start` in `main_live.py` and the lists in
`quest.py`, because they need the live switch; `LessonClock` in `lessons.py` follows area changes.

```python
class Gifts(Feature):
    media = False                       # True also runs it for the media account
    observes = frozenset()              # RPCs of older handlers to follow
    documents = {"gifts": check_gifts}  # feature documents it owns, with their checks
    emits = frozenset()                 # later events that it really sends, see below
    tutorials = frozenset()             # TutorialType numbers that it can play to the end
    announces = frozenset()             # those of functions that work while their tutorial stays finished
    answers = frozenset()               # condition kinds and empty conditions that `answer` decides
    areas = frozenset()                 # AreaType numbers whose quests it opens, for the missions about them
    office = False                      # True on the feature that shows the missions of the office
    mission_events = frozenset()        # EventMission rows that it runs, see `mission_period`
    pictures = {}                       # document: function that yields the picture ids of photos kept in it

    def handle(self, path, plain, request_id): ...   # reply bytes, or None to pass on
    def fill_home(self, home, snapshot): ...         # add Home.Enter fields; read only
    def fill_live_menu(self, top, snapshot): ...     # replace its part of Quest.Top; read only
    def answer(self, name, snapshot, now_ms): ...    # True, False, or None while nobody can know
    def mission_period(self, event, snapshot, now_ms): ...   # MissionPeriod(start_ms, unlocked) or None
    def on_login(self, tx, login): ...               # join the Home.Login transaction
    def settle(self, tx): ...                        # end of every ctx.mutate transaction
    def observe(self, path): ...                     # after an RPC in `observes` was saved
```

`context.feature(Missions)` finds another feature of the account, or None where it does not run.
All attributes except `documents`, `pictures` and `mission_events` may be properties, for example empty while the live switch is off.
`missions.py` reads `emits`, `areas` and `office` once, when the first action settles.

`self.context` is the shared `FeatureContext`. The older handlers `main_lives`, `quest`, `lessons`,
`story_reads` and `home_talks` receive the same object as `self.features`; the last three also get
`request_id` in `handle`.

Parsing the account takes most of the time of Home.Enter on a phone. The older handler, the lesson clock and
`fill_home` therefore share one object, `self.context.glance()`, which nobody may edit; a test compares it afterwards.
`MainLives.fill_home` joins the same call while the live switch is on.

Features run after captured fixtures and before every older handler. `on_login`
and `settle` run in list order: the lesson clock pays before missions count an action, and
gifts look at title conditions last. `settle` also runs for logins and for the claims
themselves. It must be cheap and repeatable: judge the snapshot, not the call that led there. With the pure-Python protobuf of the
phone apps, reading and writing the account take most of the time of an action, so it pays to keep saved rows few.
An exception in `settle` refuses the whole action, a login included.

`observe` is a second transaction after a reply that is already saved. When it fails, also
because the database is locked or full, that is only logged and the player still gets the reply.
So it may only record what a later call would find again, with `context.note(name, change)`: that
replaces one feature document and settles nothing else, because nobody receives a reply that
could carry the changed rows.

An older handler that calls `State.mutate_snapshot` settles nothing, for example `messages.py`. That
is only right while no mission, title or condition depends on what it saves; see
[its rules](messages-and-calls.md#with-the-other-features). A newly finished conversation raises
reliability, so `message_arrivals.py` must finish it through `mutate`.

A typical action:

```python
def handle(self, path, plain, request_id):
    if path != "/api.Item/Sell":
        return None
    return self.context.mutate(path, plain, self._sell, request_id=request_id, receipt=True)

def _sell(self, tx):
    cost = Resource(grants.ITEM, tx.request.itemId, tx.request.amount)
    self.context.grants.consume(tx, [cost])
    self.context.grants.grant(tx, [Resource(grants.GOLD, "", price * tx.request.amount)])
```

### Tutorials of functions that open

Home and the live menu start a tutorial as soon as its function opens. `tutorial_gates.py` stores the
tutorials of areas 2 to 13 and of manager level 100 as finished, because an unfinished one would trap
the player. That includes the outing (50), which the page of an idol in the office starts by itself.
A feature that restores a function names the tutorial in `tutorials`; nobody edits the table. Accounts that
already have the finished row do not see it again. The name also lets the notice of the VENUS office about that
function arrive as a conversation (`message_arrivals.py`), so one feature alone names it. Where only the
tutorial is missing, `announces` lets the notice come without it.

| Tutorial | Opens after | Named by |
| --- | --- | --- |
| 2, 46, 48 photo, expression and 360 shooting | area 2 | `PhotoCreation`, only once the running game client can upload |
| 8 daily lives | area 5 | `DailyLives`, while the live switch is on |
| 12 VENUS rank | area 5 | `VenusRank` |
| 16 accessory fusion | area 6 | `Accessories` |
| 10 level assist, 19 card reset | area 8 | `CardSupport` |
| 4 promotion, 3 fan event, 5 refresh | areas 3, 7, 9 | `Promotions`, `FanEvents`, `Refreshes`, each its own |
| 6 high-score lives, 9 VENUS Tower | areas 4, 6 | `ContestLives`, `TowerLives`, once their lists hold a row and the live switch is on |
| 7 VENUS battle | area 11 | `PracticeBattles`. It starts without a season too, so `Pvp.Top` must always have one |
| 11 union | area 12 | `Guilds` |
| 41 and 44 office | area 13 | `CompanyGrowth`, both together: Home starts 44 as soon as 41 is finished |
| 50 outing | area 13 | `Outings` |
| 42 goods case | area 12 | nobody: it stays finished |

Tutorials 14, 15 and 29 of the photo screens need only `Tutorial.Progress` and have no gate; `announces` may name 14
and 15 for their notices. Tutorial 43 starts on the first page of the goods case and leads to other players, so
`Showcase.Top` stores it as finished.

The attribute is read for every action and may be a property. These tutorials are plain information
pages except the three photo ones; `Tutorial.Progress` accepts them all. For 10 and 19 the first page is
enough to open the function (`GetLockStatus` `0x46a59cc`); the second one waits on the screen itself. Leave a
tutorial finished while its screen has not been read completely in the client.

### Area changes and the lesson clock

A live clears an area inside the `Quest.Start` transaction. The only place where the lesson clock
sees that in the same transaction is `LessonClock.settle(tx)`, which runs after every action:

1. Parse `tx.lesson`; None means that the clock has not started, so do nothing.
2. The current area is `Gameplay._current_area(tx.context, tx.snapshot)`. If it equals the
   clock's `currentAreaId`, do nothing.
3. Otherwise grant the pending steps at the old rate through `tx.context.grants`, assign
   `tx.lesson` a new clock for the new area that starts at `tx.now_ms`, and touch what changed.
   A full inventory must not fail here: ask `grants.check` first and drop what does not fit.

This is in place. Home.Enter shows a clock of another area as it is, and the next login or other
action repairs an account that is already past an area, because `settle` runs there as well. See
[the lesson rates](lesson-area-rates.md).

## FeatureContext

| Member | Meaning |
| --- | --- |
| `mutate(path, plain, change, *, request_id=None, receipt=False, ruleset=None) -> bytes` | Runs `change(tx)`, then every `settle`, commits everything together and returns the reply. |
| `read()` / `document(name)` | Current snapshot / feature document for a reply that changes nothing. |
| `load(name)` | The document as the running action sees it, or as saved outside of one. For `answer`. |
| `running` | The transaction `tx` of the running action, or None outside of one. |
| `feature(kind)` | Another feature of this account, or None. |
| `note(name, change)` | Saves `change(document or None)` for `observe`; no feature settles. |
| `request(path, plain)` | Parsed request, or INVALID_ARGUMENT. |
| `catalog`, `conditions`, `cards`, `grants` | The shared services below. |
| `now_ms()` | Unix milliseconds. Inside a transaction use `tx.now_ms`. |
| `live_engine` | The engine while the live switch is on, otherwise None. |
| `runtime` | What only the running server knows, see [below](#facts-of-the-running-server). |
| `schema`, `state`, `profile`, `master_dir`, `media_mode`, `features` | Plain attributes. |

`mutate` turns a malformed request into INVALID_ARGUMENT and any `ValueError`
into FAILED_PRECONDITION. An exception anywhere leaves the account unchanged.

Use `receipt=True` when the request does not say which state it wants (sell,
draw, claim, one more skill level). The client then sends `x-app-request-id`. An
exact retry gets the stored reply and does not run `change` again; a reused
identity with another body is refused. The newest 256 replies are kept per
account. `ruleset=live_engine.RULESET` marks a live: it always has a receipt, `change` must
set `tx.seed`, and the newest 32 replies are kept, compressed. A stored live reply
survives a ruleset rename, but not another master version.

Use `receipt=request_id is not None` where a repeated request would be harmless but answer without the rows of the
first one, as `Home.Login` and `Message.Finish` do. The client names only some requests: `Photo.ListShooting` has no
`x-app-request-id` (`0x4742d10`), so it sends its starting poses every time.

### Facts of the running server

A feature is built with the account alone. What `app_runtime.py` decides or owns reaches it through
`context.runtime`, one `RuntimeFacts` object (`runtime_facts.py`) for each start. `start` creates it before the
master tag is chosen and passes it to `Application`. No topic uses a module global for this, because
a global would leak between accounts and between tests.

| Field | Set by | Read by | While it is empty |
| --- | --- | --- | --- |
| `reopened_conditions`, a frozenset of condition identities | `gacha`, right after `select_sorted_master_tag` and not for the media account | `gacha.py`: a banner is open when its `viewConditionId` is in it, or satisfied | List, Draw and Home do not know the memorial banners |
| `photo_pictures`, the picture files, or None | `photos`, beside `phone_subtitles` | `photo_create.py`: the files of a shot, and whether the game client has asked for the route | No photo can be created and no photo tutorial is named |
| `language`, `ja`, `ko` or `en` | `app_runtime.py` itself, from the language setting | every feature, for texts that no master holds: write them as `Text(ja, ko, en)` of `runtime_facts.py` and send `context.runtime.text(text)` | The texts are Japanese, as the original ones |

```python
# app_runtime.py; `reopen_conditions` and `PictureFiles` belong to their topics
if not media_mode:
    master_tag = reopen_conditions(master_tag, archive / "assets" / "master", facts)
facts.photo_pictures = runtime._asset.photo_pictures = PictureFiles(root, state, schema, profile, media_mode)
```

The command line server, `tools/rpc_coverage.py` and most tests keep the empty fields. A test passes its own:
`Kit(tmp_path, runtime=RuntimeFacts(reopened_conditions=frozenset({"cd-..."})))`.

### The transaction `tx`

| Member | Meaning |
| --- | --- |
| `request`, `response` | Parsed request and the reply to fill. |
| `snapshot` | Parsed `User.Get`; edit it in place. Unknown fields survive. |
| `touch(*rows)` | Send these snapshot rows in `updatedData`, with their final values. |
| `delete(collection, row)` | Remove a row and send it in `deletedData`. |
| `load(name)` / `store(name, dict)` | This account's JSON document for a feature. |
| `lesson` | Serialized lesson clock, or None; assign bytes to replace it. |
| `settings` | Assign serialized `SettingInfo` to save it. |
| `starter_version` | 0 for an imported account, 1 or more for a local starter, None if unknown. |
| `now_ms`, `path`, `context`, `events`, `seed` | As named. |
| `emit(name, **values)` | Report an action to missions. |

Every changed row that the protocol can carry must be touched. Never call a
`State` method that writes inside `change`: the database is already locked.
Validate before the first edit when the caller may catch the error and go on.

Feature documents are JSON objects of at most 1 MiB, saved in
`profile_feature_state`. They are part of the account ZIP and are cleared by a
snapshot import. Names in use: `missions`, `login_bonus`, `gifts`, `gacha`, `diary`, `lessons`, `live_records`,
`shops`, `market`, `exchange`, `messages`, `salary`, `photos`, `birthday` and `fish_heaven`, and since the third round
`contest`, `tower`, `exercise`, `pvp`, `dream`, `activities`, `staff`, `company`, `outings`, `photo_report`, `showcase` and
`gacha_items`.
Do not add a key to an existing document: an older app accepts only the keys it knows and would refuse the login. A new
document does no harm there, which is why the draws of items have one of their own.
Put a `version` number in each and declare it in `documents` of the owning class, together with a function that
checks every field:

```python
def check_gifts(document):              # pure: no snapshot, clock or masters
    if document.get("version") != 1 or type(document.get("list")) is not list:
        raise ValueError("unknown gift box")

class Gifts(Feature):
    documents = {"gifts": check_gifts}
```

The foundation runs it on every `load`, `store` and `document`, where a ValueError becomes
FAILED_PRECONDITION, and on every account ZIP before its preview is accepted. Without the
declaration, an archive with a document that this version cannot read would replace a working
account and then block its login. The check must raise ValueError for a missing key or a wrong
type too. Names without an owner pass unchanged. An account that already holds an unreadable
document can still be exported and replaced.

### Events and mission progress

`mission_progress.py` holds one table with every kind of mission that something here can move. A kind that only an
event shows is counted from `tx.emit`; all others are read from the snapshot. `emit` rejects an unknown name, a
missing field, a count below one and an empty identity. A field ending in `_ids` is a tuple and may be empty.

| Event | Sent by | Moves (MissionType) |
| --- | --- | --- |
| `card_level_up(card_id, levels)`, `card_rarity_up(card_id, levels)` | `grow_card` | 12, 21 |
| `skill_level_up(card_id, levels)` | `card_growth.py` | 14 |
| `gold_gain(count)` | `grants`, for every coin of a reward | 35 |
| `live_clear(quest_id, count, score, character_ids)` | `record_clear` for a won main, daily, high-score or tower live | 11, 66; 6 and 80 in a high-score area, 7 in a daily one |
| `accessory_fusion(count)` | `accessories.py` | 28 |
| `photo_shoot(count, character_ids)` | `photo_create.py`; the idols that every one of these photos shows | 33, 68, and shows 24 and 34 |
| `photo_reroll(count)`, `photo_level_up(count)`, `photo_retouch(count)`, `item_used(item_id, count)` | `photos`. `item_used` only for `item-photo_reroll` | 25, 23, 62; shows 54 |
| `pvp_play(count, score, character_ids)`, `pvp_win(count)` | `battle`, the first also for a lost one | 45, 67, 81; 8 |
| `fan_event_start(character_ids)`, `refresh_start(character_ids)` | `jobs`, at the start | 69, 71 |
| `job_finish(job_id, level, character_ids)` | `jobs`, when a job is paid | shows 22; `photo_report.py` reads it in `settle` |
| `guild_check_in(count)`, `staff_train(count)`, `company_present(character_id, count)` | `office` | 46, shows 47; shows 39; 2301, 2302 |
| `dream_generate(count)`, `dream_clear(count, level)` | `training`; the level of the hardest cleared stage | 1601; 1603, 1605, 1606 |

Missions of an event stay hidden until a feature names it in `emits`, and those about daily, high-score and tower
quests until one names the area type in `areas`, because nothing could move them. Never send `live_clear` for a
training stage: its quest is a real main live. The feature keeps the lifetime counters that the snapshot has:
`totalCount.photoShootCount`, which `create_photos` counts, `photoRetouchCount` (`photos`), `staffTrainCount` and
`guildCheckInCount` (`office`), `activityFanEventCount`, `activityPromotionMinutes` and `activityRefreshCount` (`jobs`) and
`dreamAreaGenerateCount` (`training`). Unit power (27) has no known formula, and union lives (10) need
other players. The market needs no event: its missions (31 and 32), like 50 and 64, occur only in event missions.

**The office.** Its 2,736 missions share the table, the rows and `Mission.Receive`, by which the game claims a single one.
They sleep until a feature sets `office = True`, and `Mission.List` never shows them. Events count at once. What the
snapshot shows is read only at the login, in `Mission.Receive` and in requests of `/api.Company/`, as the
original game reports them when the office opens. An idol that the account does not have has no missions.

```python
missions = self.context.feature(Missions)
missions.settle(tx)                                              # when isSkipReportMissions is false
missions.fill_office(tx, "", category, target)                   # of the office; or an idol and its category
write_results(missions.claim(tx, list(tx.request.missionIds)), tx.response.results)
```

**Missions of a season.** A feature that runs an `EventMission` group names it in `mission_events` and tells its period.
`Mission.Event` and `Mission.Receive` then accept it although the masters call it over, and its rows begin again
when `start_ms` rises. The feature lists the event on its own screen; Home shows only the beginner missions.

## Masters

`context.catalog` is one `MasterCatalog` for the whole server. `rows(table)`,
`ids(table)`, `version()`, `main_areas()` and `hierarchy_grade()` work as before;
`setting()` returns the single `Setting` row. Rows are shared: never modify them.
`rewards()` serves the 35,196 `Reward` rows as `(resourceType, resourceId, amount)` entries. Do not
call `rows("Reward")`: the parsed table would stay in memory with over 60 MB, beside the game.

These original tables are not in the installed payload and are embedded in
`restored_master_data.py` instead:

- cards: ActivityAbility, CardDuplicateExp, CardDuplicateReward, CardEvolution, CardEvolutionLevel,
  CardEvolutionLevelRelease, CardRank, CardSupportRelease, AccessoryEnhancement
- lives: LiveAbility, LiveBonus, LiveBonusGroup, MusicMasteryLevel, MusicMasteryReward,
  MusicMasteryRewardSet, StaffLevel, FunctionLock
- more lives: QuestCharacterAdvantage, QuestContestRankingSeason, Exercise, ExerciseUser, ExerciseDeck, ExerciseCostume, and
  the card, photo and accessory groups of the lessons
- jobs: ActivityRefresh, ActivityPromotion, ActivityFanEvent, ActivityPerformance
- photos: PhotoAbility, PhotoAbilityTarget, PhotoAllInOne, PhotoExpressionStagePosition, PhotoFacial,
  PhotoRarityLevel, PhotoRetouchEnhance, and PhotoAbilitySet without the 2,131 sets that only a photo recipe names;
  those are `PhotoRecipeAbilitySet`, a name of our own, so that no draw can meet them
- `PhotoRecipe`, grouped: ask `catalog.photo_recipe(identity)` for one row and never `rows("PhotoRecipe")`. The 10,248
  recipes differ in three columns and take 2 MB instead of 11, and only once a recipe is used
- goods: ShowcaseToy, ShowcaseFrame, ShowcaseMusic, ShowcaseHashtag, ShowcaseSetting
- company and login: Salary, CompanySalarySetting, CompanyPoint, CompanyEnjoyObtainPointItemSetting, Guild,
  TotalStaffEnhanceAdvantage, StaffLevelLimitBreakRank, StaffTrainingReset, StaffTrainingResetGroup, HierarchyReward,
  HierarchyDivisionReward, LoginBonus, LoginBonusText, Telephone
- Gacha and GachaButton with eighteen banners: the three ticket banners, those for the pieces of promotions and fan
  events, one for each of four ranges of manager levels, the beginner banner `gacha-beginner-21-1126` and the six
  memorial banners of 2026-10-30

A shipped table always wins. An older payload fails closed; `catalog.available("LoginBonus")` lets a
feature stay off there. Rows that no master holds, such as booths, shops and NPC units, belong to the
module of their feature, with their source.

`tools/build_restored_masters.py --server-data ServerData.zip` regenerates the module and
[its provenance](restored-master-data.json) from the pinned archive; `--check`
only compares. Never put new files in `data/master-json`: installed apps verify its exact
table set.

## Conditions

`conditions.satisfied(condition_id, snapshot, now_ms, manager_level=None) -> bool`.
An empty identity is satisfied. `manager_level` replaces the saved level for daily and
weekly mission bands.

Supported kinds: `term`, `managerLevel`, `gameStartTerm`, `accumulationLoginDays`,
`clearArea`, `clearQuest`, `clearMission`, `itemAmount`, `obtainCharacter`, `obtainCard`,
`readStory`, `finishedMessage`, `fanAmount`, `reliability`, `activityLevel`, `startHours`, `tutorialStep`,
`obtainCostume`, `obtainEmblem`, `cardRarity`, `hierarchyDetailGradeId`, `highestSalary`,
`photoShootTotalCount`, `staffTrainTotalCount`, `companyEnjoyCharacterLevelGte`, `activityFanEventTotalCount`,
`activityFanEventBestScoreRank`, `activityPromotionTotalHours`, `activityRefreshTotalCount`, `pvpOpen`,
`satisfyCondition(s)`, `notSatisfyCondition(s)`. Any other kind, an empty setting
or a missing identity has no known answer and never satisfies a condition, even when negated;
`conditions.unsupported(condition_id)` lists the reasons. `conditions.function_open(lock, snapshot, now_ms)` asks whether the
original `FunctionLock` of a type is open, and `card_growth.function_open(tx, lock)` asks the same inside an action.

One action judges several hundred conditions on the same account. The conditions therefore look rows up in an index of
the snapshot, which notices rows that the action adds or removes; `mutate` and Home let go of it at their end. 1,540
conditions ask for step 1 of a mission that begins higher, as the ladders of the office do. Here they mean its first
step; the game itself is content with any saved row (`0x502d69c`).

The original server decided two things by itself, and a feature that knows them names them in `answers`:

- `pvpOpen`, whether a VENUS season is open: `PracticeBattles`. The daily missions from manager level 50 on ask for a battle while
  one is open and for a high-score live otherwise, so the answer must be a real no when none is open, and None, which hides
  both, while the live switch is off.
- A condition whose only setting is empty, for example `cd-dream-max-grade-s`: `DreamTraining` answers for the grades of
  image training and for the running season. Titles that wait for one then arrive by themselves.

`answer` asks `context.load(name)` for its document, so that it sees what the same action has just stored.

The kinds reproduce the official mission lists of two captures: 55 of 55 rows, and 55 of 56 where the last row
needs an idol obtained later in that session.

A `term` may lie before 1970: three conversations and one shelf banner of the original masters have negative
times. Only zero means unbounded, so these are over, as in the client. A test with the original masters makes
sure that no condition raises, because an exception in `settle` refuses the login. Judging all 986 conversations
with a condition takes about 6 ms on a computer.

Two differences from the client need care. The client takes an empty identity, an empty list and an
empty setting as true; here only the empty identity is. And an empty `unlockConditionId` of a
conversation means that another system starts it: 868 of 1,854 conversations have none, so deliver only
those with a condition.

The kinds above cover every condition of main areas, daily lives, function locks, VENUS rewards, the ten
banners and all conversations. Titles for the highest salary and for 30 photos arrive by themselves once
`user.highestSalary` and `totalCount.photoShootCount` are kept.

`jst_day(ms)`, `jst_week(ms)` (Monday 00:00) and `jst_day_end(ms, days)` are the only
calendar functions of this module. Compare day numbers, never 24-hour spans.

## Periods and limits

`periods.py` has the periods of shops, market, salary and daily counters: `Period.HALF_DAY`, `DAY`, `WEEK`
(from Sunday, as shops count it; missions count from Monday with `jst_week`), `MONTH` and `NEVER`. Apart
from `HALF_DAY` they have the numbers of the client's `ResetTimingType`.

```python
counters = document["counters"]                                  # in a feature document
if used(counters, item, Period.DAY, tx.now_ms) >= limit: ...
use(counters, item, Period.DAY, tx.now_ms)
nextResetTime = next_start(Period.DAY, tx.now_ms)                # 0 for NEVER: the client hides the timer
check_counters(document["counters"])                             # in the check of the document
jst_date(tx.now_ms); jst_time(2027, 1, 31, 12)                   # year, month, day; payday at noon
```

A counter remembers its period, so a clock that is moved back never returns a used chance. Rows of the
account that the client counts by itself, such as `areas[].dailyClearCount`, must be reset and sent at the
first login of a day: `on_login` with `login.first_today`.

## Cards

`context.cards` (`CardProjector`) derives every `UserCard` field numbered 100 or above from the
stored ones. It matches 116 card rows from the public captures, 4,756 fields.

| Call | Use |
| --- | --- |
| `project(card, assist_level)` | Derived values as a dict, including trained levels in effect. |
| `differences(card, assist_level)` | Wrong derived fields; empty for a valid card. For live decks. |
| `verify(card)` | FAILED_PRECONDITION when stored EXP and level, stars, rank or evolution disagree. |
| `apply(card, assist_level)` | Rewrite the derived fields. |
| `level_cap(card, manager_level)` | Manager, rarity and rank cap combined. |
| `levels`, `rarities`, `ranks` | Step to required total EXP. |
| `base_level(card)`, `assist_level(cards)`, `stories(card)`, `master(card_id)` | As named. |
| `normalize_starter(card)` | Add the rarity EXP that old local starters lack. Call it before computing a cost or comparing a card. |

The assist level is `snapshot.user.cardSupportLevel`. The six trained levels (`skillLevel1` to
`skillLevel4`, `liveAbilityLevel`, `activityAbilityLevel`) are stored facts. A card trained with
assistance keeps them without it, so a live must use the levels in effect from `project`.

`character_projection.py` does the same for idols: `audience_candidates` after every change of the fans, `job_level` for a
total job EXP, `bond_level`, the `average` of the `ordinary` idols, which memories and collaboration idols use, and
`refresh_bond_bonus(tx)`, which keeps `companyBonusParameterInfos` right. The client calculates the bonus by itself; the
lives of this server read the stored rows.

`grow_card(tx, card, total_exp=, rarity_total_exp=, rank_total_exp=, evolution_total_exp=) -> Growth(levels, rarities)`
is the only way to raise card EXP. It reprojects the card, opens card stories (also one that
`isInvalid` had locked again), raises the assist level, reprojects assisted cards, touches the
rows and emits the events. Check cost and cap first. It refuses a card that `verify` refuses,
because the projection would silently lower it. A new card row therefore needs `apply` once
before it can grow. Trained skill levels are stored fields: set them, call `apply`, then `touch`.

## Rewards and costs

```python
resources = grants.resources("rd_auto;item;item-card_skill;200")   # or a Reward id
granted = grants.grant(tx, resources)                              # all or RpcFailure
write_results(granted, tx.response.results)                        # RewardResult rows
paid = grants.consume(tx, grants.cost(consumption_id, times))
write_costs(paid, tx.response.consumptionResults)                  # ConsumptionResult rows
grants.missing(tx, resources)                                      # True when it cannot pay
grants.check(tx, resources)                                        # raises when grant would
grants.roll("rd-qt-daily-003-01", times=3)                         # three plays; draws candidates
grants.roll("rd-qt-area-1-001", times=3, chance=100)               # and here one in ten plays brings one
fixed, candidates = grants.split("rd-act-fan-01-lv3")              # for rules of its own
```

`grant` checks every reference and limit before the first change, so a refused reward leaves the
snapshot untouched. For a partial claim, `check` the rewards accepted so far plus the next one,
skip it on RpcFailure, and `grant` the accepted ones in one call. One call also merges equal
rewards into one result, as the official server does. For an action that must not fail because a
balance is full, `grant(tx, resources, truncate=True)` pays up to each limit and marks the result.
`gifts.post(tx, resources, days)`, or `until_ms=` for an exact end, sends rewards to the gift box of an ordinary
account instead.

- Reward kinds: item, card, card rarity EXP, accessory, character, costume, hair, photo pose, story, gold,
  stone, PvP and guild medals, manager EXP, emblem, decoration, anime, game and group story points, hierarchy
  fixed points, photo recipes, tickets for story photos, goods and music of the goods case, and office points.
  Everything else raises UNIMPLEMENTED: photos, paid stones, duty points.
- Cost kinds: item, free stone, gold, both medals, the story points and the ticket for story photos.
- Only kinds of the second round may go into the gift box: an older app refuses a box with a kind it does not know.
- All photo recipes together count against the limit of 400, one kind of goods against 10,000.
- Office points: `rd_auto;company_point;company_grade_point-enjoy-<idol>` raises the idol and the office and refreshes the
  bonus of every idol; `-trust` and `-salaly`, spelled as in the master, raise the office. The result shows the points of
  that kind before and after, which no capture proves. An idol that is not owned refuses its points.
- `roll` pays a reward for several plays. Where every entry has the amount 0, as in the 17 film rewards of
  the daily lives, each play brings one piece of one entry. A list that mixes amounts and zeros, as in the high-score lives,
  is refused unless the feature states its own `chance` in a thousand.
- The coins of 2,500 tower rewards have the identity `gold`; `resources` and `split` read them as ordinary coins.
- Items with a stated lifetime expire after 7 or 180 days at 23:59:59.999 JST.
- A new card brings its idol, default outfits, card outfit and first story. A copy adds
  `CardDuplicateExp` and pays medals by the rarity before that copy.
- A card cannot hold more rarity EXP than its last star needs. The rest of a copy becomes
  `item-card_limit_break`, one piece for one EXP, and is reported next to the medals.
- A copy of a card with evolution levels (the nine `link` cards) also adds `duplicateObtainExp`, up to the last
  level. A new level opens its skill, pays the outfit of `CardEvolution`, which belongs to the partner idol, and
  is reported in `increasedAfterEvolutionLevel`.
- Rarity EXP needs the owned card. What its last star cannot hold becomes Bloom Pieces, as for a copy.

Local policies, because no source settles them: items that expire first are spent first; only
free stones are spent; pieces for surplus rarity EXP go straight to the inventory, one for one
(the original gacha text states the conversion for gifts, but no rate); candidates without a weight are
equally likely; the masters alone give the evolution by copies, no capture shows such a draw; a new idol starts at
job level 1 with the default outfits of the master. The three idols of ⅢX start with the average job EXP and fans of the ordinary
idols, as the help says and one capture proves.

## Refusals that a screen understands

An `RpcFailure` shows the general error dialog. `ClientRefusal` (`client_errors.py`) also carries the client's
own error number, and optionally a dialog action and a text:

```python
raise ClientRefusal(RpcCode.FAILED_PRECONDITION, "the stock was replaced", ClientError.MARKET_ITEM_EXPIRED)
```

Use it only where the calling screen reacts to that number: 3013 and 3014 for the market, 3019 for a missing
replay, 3011 for a stone shortage in the gacha, 3002 when the opponent of a VENUS battle has changed, and 3020
when no season is open. Read the reaction in the client first; the general handler (`0x47727ac`) treats 3010 and
numbers up to 1005 in its own way. `kit.error_metadata` shows in a test what the game would receive.

## Agreements between topics

### Lives that are not main lives

| Part | Use |
| --- | --- |
| `main_live_rules.Live(quest, area, clear_score, manager_exp, rival=None)` | One stage. `quest` is a master row or a dict of the same form that no master holds, for a VENUS battle; a `Rival` makes it a battle, whose clear score is 0. |
| `main_live_rules.perform(context, snapshot, engine, live, deck_number, seed)` | Prepares a saved unit, calculates, checks the result and returns `(unit, result)`. The snapshot may be a copy that holds only a lent unit. |
| `main_live_rules.calculate(context, engine, live, prepared, sides)` | The second half alone, for an input that a feature has prepared itself. |
| `live_prepare.prepare(..., opponent=Opponent(user, cards))` | The engine input. It adds the live bonus and the favoured idols (`QuestCharacterAdvantageId`) of the quest for both sides. |
| `live_prepare.unit_assets(schema, snapshot, number, catalog)` | The looks of `Quest.ListAsset` without a quest. |
| `live_opponents.Rival(manager_level, card_level, fans, cards, name=...)`, `opponent(context, quest, rival)` | Any NPC line-up at any level. A practice unit has its own `name` and is never shown as a person. |
| `main_live_rules.record_clear`, `settle_clear` | What a clear pays. A tower or high-score live uses them; a lesson and a lost battle pay nothing of it. |
| `main_live_rules.raise_song(tx, music_id, owners, reward, plays=1)` | The part of a clear that belongs to the song: the account gets it, the mastery of the idols rises, and the stones are listed in `reward.musicMasteryRewards`. A won training stage does this and nothing else: its unit screen warns about a first play until the song is in `snapshot.musics` (`0x5440160`). |

The other side is an `api.LiveUserInfo` with index 2 and lanes 6 to 10, whose cards need display idol and costume, and one
row of scoring facts for each lane. Every start uses `mutate(..., ruleset=RULESET)` and sets `tx.seed`: `Quest.Start`,
`Exercise.Start`, `Pvp.Start` and `Dream.StartQuest` share the newest 32 kept replies. `context.live_engine` is None while
the live switch is off; then the feature answers nothing, names no tutorial and opens no `areas`. `PracticeBattles` stands before
`LiveReplays`, so it can take the analysis log of its own quest.

### Jobs, office and photos

- `activity_common.job_place(context, job_id, level)` names a job and its place for a photo of the report. `jobs` fills it.
- `dream_training.enhance_base(tx, photo, level)` raises a base with its material. `Photo.Enhance` in `photo_retouch.py` calls it for a
  photo with `isDreamBase`; for a base without an area of this server it refuses. Delete, Reroll and Retouch refuse every such photo.
- Whoever takes a photo out of the album calls `photo_rules.detach(tx, ids)` in the same transaction. `photo_rules.worn`,
  `is_name_card` and `ability_value` are shared as well.
- The page of an idol in the office is the entrance to the outings. `Company.EnjoyCharacterTop` belongs to `office`,
  tutorial 50 to `outings`.
- A bond bonus and staff levels need no change in the lives: `live_prepare` reads both from the account.

**Photos of other features.** `photo_create.py` belongs to `photos`, and `photos` may change how these work, for example
the limit of the album, but not how they are called. `photos` for story photos, `outings` and `showcase` answer their own
requests with them, in their own modules:

```python
photos = self.context.feature(PhotoCreation)
return photos.open_scene(path, plain, check)                   # a Check request; a page that must know the ids: shooting=False
return photos.create_photos(path, plain, request_id, shots, scene)
return photos.save_preview(path, plain, request_id, image, change)             # Showcase.Save
photos.check_album(tx, 5)                                                      # the daily report, whose photos have no upload
photo = tx.snapshot.photos.add(..., **photos.traits(tx.snapshot, tx.now_ms, rarity, quality, idol))
```

- `check(tx)` and `scene(tx)` refuse what is not open or not worn, and films that this scene does not allow. `scene` returns
  `Scene(place, event, cast)`, and `shots(request)` a list of `Shot(image, film, idol)`.
- The three requests answer None while the game client cannot save pictures. The feature then refuses by itself.
- They hold the lock of the uploads, check the uploads and the room in the album and in the ZIP, use up the films, draw the photos, count
  them, send `photo_shoot`, and send the ids of the next twenty pictures. Nobody else changes `user.nextPhotoImageIds`.
- The first preview of a goods case has a reserved id, `image(request)`, and `change(tx)` writes it into `thumbnailAssetId`. A later one
  is uploaded under that id, and `image` returns an empty text.
- `photo_create.py` keeps the outing requests of the media account and calls `Excursions._style` of `excursion.py` for them, so
  `outings` keeps that function. The picture of a photo of the report stays blank, as that of an imported photo; `photo_store.py`
  needs no change for it.

**Photo pictures.** The game client and the server meet at `http://127.0.0.1:8080/client/photo-images`, from
this device only.

| Request | Answer |
| --- | --- |
| `GET /client/photo-images` | 200 and a small JSON object. The library asks once after both of its hooks are installed. Only then may `PhotoCreation.tutorials` name the photo tutorials. |
| `POST /client/photo-images/<id>` and `<id>_t` | JPEG with `Content-Type: image/jpeg` and `Content-Length`; at most 8 MiB, the thumbnail 1 MiB. The answer depends on `<id>`, see below, and never has an empty body. |
| `GET /client/photo-images/<name>` | the bytes, or 404 |

| `<id>` of a POST | Answer |
| --- | --- |
| reserved, in the account's `user.nextPhotoImageIds` | 200; a later upload replaces an earlier one |
| used, the `assetId` of a photo of the account with `imageType` 2, also of a photo that a feature document keeps | 200 for the bytes that are already stored, so that a repeated upload succeeds; 409 for other bytes, and for an imported photo whose picture is not here |
| the `thumbnailAssetId` of a goods case | 200; every upload replaces the picture, because the game saves a case again under the same id and partly sends no request afterwards |
| any other | 404 |

A create RPC moves the id from the list into the new photo in one transaction, so a repeated upload always finds it
in one of the first two rows. A broken body is answered with 400, a missing `Content-Length` with 411, a too
large one with 413 and another type with 415. The library treats every status except 200 as a failed upload.

`<name>` matches `[A-Za-z0-9_.~-]{1,128}`. The URL of a picture is this address. Its content never changes once the
photo exists, because the game caches by URL; only the preview of a goods case changes, whose texture the game drops
by itself. `Photo.GetImageURL` returns it for every owned photo of type 2 and 3 and every goods case, and never fails a batch. The five RPCs that create a photo check that both files of every shot exist before the first
change. Pictures are files, not table rows: a new account table would stop account management in older apps.
`photo_store.album(snapshot, load)` knows every picture of an account: of its photos, of photos that a document names in
`Feature.pictures`, as the material of image training, and of goods cases. The account ZIP, the size rule and the cleaning use it.
The account data in a ZIP holds at most 64 MiB, so `photos` gives pictures their own size rule and a clear refusal.
`PhotoCreation` is asked before `photo_shooting.py`, so it opens the scenes of the ordinary account by itself;
`media = True` lets the media account save its photos as well.

**Banners.** The server may list a banner whose period is over only while the patched Condition pack is served.
`client_master_patch.py` holds the one list of reopened conditions for both sides, and puts it into
`context.runtime.reopened_conditions` only when the patched tag is really used.

**Home.** Each topic fills its own fields: `shops` the shop and booth identities and the free-item badge,
`gacha` `gachaInfos`, `company` `payslip`, the VENUS notice and `eventInfo.generalEventInfos`. In this round: `towers`
`currentTowerQuestId`, `lessons` `existsUnclearedExercise`, `battle` `pvpInfo`, `training` `eventInfo.dreamInfo`, `jobs` the three
job infos, `office` `companyInfo`, `outings` `isDisplayExcursionLink`, `showcase` the goods case and its shop.

## Tests

`tests/feature_kit.py` has small hand-written masters and a `Kit` with one account:

```python
kit = Kit(tmp_path, tables={"LoginBonus": [...]}, edit=lambda snapshot: ...)
reply = kit.rpc("/api.Gift/Receive", request_id="1", giftIds=["g"])
kit.refused(RpcCode.INVALID_ARGUMENT, kit.rpc, "/api.Gift/Receive", request_id="1", giftIds=["x"])
assert_reply_covers_changes(before, kit.snapshot(), reply)
app = kit.application(); kit.send(app, "/api.Home/Enter")      # the whole server
```

`kit.now` is the clock (`NOON` is a Saturday at 12:00 JST), `kit.reopen()` is a restart, and
`refused` also proves that the database did not change. Cards that a test adds or grows by hand
need `tx.context.cards.apply(row, assist_level)` in a first `kit.mutate`. `quiet(monkeypatch, Class)` leaves only
`Class` naming tutorials, events and the like, for a test about what the whole server does with them. Cover for every action:
success, unowned and unknown identities, limits, unchanged bytes on failure, exact retry, reused
identity with a different body, restart, unknown protobuf fields and the other account.

Do not commit captures or client data. Real-data tests read these variables and skip without them:
`IDOLY_LATEST_SERVER_DATA` (the pinned ServerData.zip), `IDOLY_TEST_MASTER_DIR` (a `master-json`
directory) and `IDOLY_OFFICIAL_USER_GET_DIR` (decoded official `User.Get` files).
The release workflow sets the first two, builds the live engine, runs every `tests/test_*.py` that
names one of these inputs and fails when such a test is skipped for another reason than a private input.

## Limits

- The iOS app allows 192 modules (`MAX_PROJECT_MODULES` in `ios-unified/prepare_runtime.py`), 10 MiB of
  source and 2 MiB per file; 163 modules are in use. A new module must be added to `project_modules` in
  `ios-unified/runtime_inputs.json` and to `STARTUP_FAILURE_FILES` in `ios_host.py` and
  `ios-unified/probe/smoke_probe.py` (a test compares them), must be imported from the server, and must
  not end in `_qa`, `_capture` or `_build`. Android packs every module by itself.
- The account ZIP has schema 3 and accepts schemas 1 and 2. An older app cannot list, export or
  restore accounts in a database that this version has opened, and opens Home only for accounts
  that have not cleared area 1. Say so in the release notes.
- Before `State` changes a database of an older app, it copies it once to
  `account-management/before-schema-3-<name>`. A new account table needs a new schema number, so
  that the next update makes its own copy.
- `State` lists the tables that never leave the device in `_LOCAL_TABLES`. Any other unknown
  table stops account management for the whole server, so a feature must not add one.
- An account ZIP holds at most 64 MiB of account data, 20,000 rows and 64 MiB of unpacked live replies.
- The ZIP itself may have 1 GiB, 896 MiB of it for the pictures of photos: roughly 1,700 of them at 0.5 MB each.
  `MAX_PICTURES` in `photo_store.py` says so. `photo_create.py` refuses a scene before an album reaches it, because
  an account with more pictures could not be exported again until photos are sold.
  `MAX_ARCHIVE` in `account_manager.py` says so, and `ios_host.py` reads it there. The apps repeat the number in
  `AccountTransfers.java`, `android_server_runtime.py`, `macos-server/engine.py`, `ios-unified/native/IdolySettings.m` and
  the text `accounts_too_large` of the four `strings.xml`. `tests/test_photo_account_zip.py` compares them all, because an
  app with a smaller number refuses its own export.
