# Foundation for restored features

How to add a restored gameplay feature to the ordinary account. The foundation
gives every feature one transaction, one retry rule, one stat formula, one
reward helper and one dispatch list, so features can be written side by side.

## Who edits which file

The second round was split by topic, and all of it is merged. Every topic owns the files of one row,
their tests, and one page in `docs/`. A test file belongs to the topic that owns the module it tests,
so `tests/test_quest*.py` belong to `lives`; the last column names those that the file name does not show.

| Topic | Files | Also |
| --- | --- | --- |
| `engine` Live engine, photos and live bonuses in units | `native-live-engine/`, `live_prepare.py`, `live_engine.py` | the ruleset name, `tools/release_platform_builds.py`, `macos-server/tests/test_engine.py`, and in `android-server/ci/` `qa_skip_upgrade.py`, `test_skip_upgrade_qa.py`, `test_native_main_live_qa.py` |
| `lives` Main lives, battles, fans, replays, daily lives and bulk play | `main_live.py`, `main_live_rules.py`, `quest.py`, `live_opponents.py`, `live_replays.py`, `daily_live.py` | `main_live_qa.py`, `live_rejection_diagnostics.py` and its test |
| `shops` Shop, coin market, booths | `shops.py`, `shop_catalog.py` | `NOTICE` entry for the booth list |
| `gacha` Stone and ticket banners | `gacha.py`, `client_master_patch.py` | |
| `messages` New conversations | `message_arrivals.py`, `messages.py`, `tutorial_messages.py` | `lesson_qa.py`, `tutorial_qa.py`, the account checks in `android-server/ci/qa_emulator.py` and `macos-server/engine.py` |
| `growth` Level assist, card reset, accessories | `card_support.py`, `accessories.py`, `card_growth.py` | |
| `company` Salary, VENUS rank | `salary.py`, `venus_rank.py` | |
| `photos` Saving photos on the server | `photo_store.py`, `photo_create.py`, `photo_shooting.py`, `assets.py` | `account_manager.py`, `state.py`, `tools/rpc_coverage.py`, the photo test in `tests/test_event_application.py`, the size of an account ZIP in the apps (see [Limits](#limits)) |
| `client` Photo upload and Korean labels in the game | `client-presentation/`, `ios_presentation.py` | the pin and gateway tools in `tools/`, `ios-unified/presentation_candidate.py` |

- `birthday.py` (`docs/birthday-event.md`, document `birthday`) and `fish_heaven.py`
  (`docs/fish-mini-game.md`, document `fish_heaven`) follow local rules only. No source holds the
  official ones, so every invented value stands in one block at the top of its module.
- `lives` and daily lives share their code, so one owner does them in that order. Both changes of the
  game client add rows to the same pinned profile, so `client` has one owner as well.
  `tests/main_live_kit.py` belongs to `lives`; `engine` reads it.
- `live_rejection_diagnostics.py` turns the exact refusal texts of `main_live.py`, `main_live_rules.py` and
  `live_prepare.py` into log reasons; a text it does not know is logged as "unclassified". `engine` reports
  every refusal text that it adds, changes or removes in `live_prepare.py`, and `lives` brings the table up to date.
- The ruleset name has one source, `native-live-engine/source-manifest.json`. A new name is an edit of the
  `engine` files only: `live_engine.RULESET` repeats it, a test compares the two, and the packaging tests and
  `build-server-apps.yml` read it from there. `live_input.py` is pinned and keeps its own older name.
- Do not edit the foundation files for one feature: `application.py`, `feature_context.py`,
  `feature_routes.py`, `restored_masters.py`, `restored_master_data.py`, `conditions.py`, `periods.py`,
  `card_projection.py`, `grants.py`, `client_errors.py`, `runtime_facts.py`, `tutorial_gates.py`, `missions.py`,
  `gifts.py`, `h2_server.py`, `ios_host.py`, `tests/feature_kit.py`, `tests/test_feature_routes.py`. Report a gap instead.
- Three topics have a place in `app_runtime.py`: `gacha` after `select_sorted_master_tag` and
  `photos` beside `phone_subtitles`, both as shown under [Facts of the running server](#facts-of-the-running-server),
  and `lives` the log text about the live switch.
- Never edit a file listed in `SOURCE_COMPONENTS` of `tools/latest_server_data_pin.py` or
  `COMPONENTS` of `tools/korean_server_data_pin.py`. Both `load_pin()` checks must pass.
- `card_level_missions.py` must stay importable: the pinned `gameplay.py` imports
  `initialize_mission`, `mission_master` and `saved_mission` from it, and the media account, where
  `missions.py` is off, still raises and lists its one achievement there.
- `social.py` keeps its empty `Gift` lists. The media account still needs them, and
  `gifts.py` answers first for the ordinary account.
- Only the integrator edits `README.md`, `docs/gameplay-status.md`, `docs/client-setup.md`, the text of
  `docs/original-client-baseline.md`, this page and the owner guides `docs/restoration-round-*.md`.
- What the live switch covers is said in eight places of the apps: `experimental_main_live_notice` in the four
  `android-server/app/src/main/res/values*/strings.xml`, `macos-server/App.swift`, `macos-server/cross/appkit_ui.c`,
  `ios-unified/web/index.html` and, with the same Korean text as key, both translations in `ios-unified/web/app.js`.
  `ios-unified/README.md` and `macos-server/README.md` repeat it. To find them:
  `grep -rnE '영역 1~125|areas 1 to 125|エリア1〜125'`.

### Merging without the problems of round 1

| What collided | Rule now |
| --- | --- |
| The RPC table and its counts, changed by everybody | They are generated. Write the scope notes of your RPCs in `docs/rpc-scopes/<topic>.json` and run `tools/rpc_coverage.py --master-dir ...`. After a merge conflict take either side of `docs/rpc-coverage-6.1.1.csv` and of the counts, and run it again. |
| `FEATURES`, the iOS module list and the two startup lists | Complete before the topics start. A further module is a gap to report. |
| One list of unanswered RPCs in `tests/test_feature_routes.py` | Gone. That file tests the foundation only. |
| Exact reply tests that broke when another feature added rows | Compare the rows of your own collections, and use `assert_reply_covers_changes` for the rest. |
| Tests that failed because another feature woke up in the kit | `settle`, `on_login` and `fill_home` must do nothing without their masters (`catalog.available(...)`). Pass your tables through `Kit(tables=...)`; `feature_kit.py` stays small. An embedded table is available everywhere, so ask for a shipped one as well. |
| Device checks that compare whole accounts | `main_live_qa.py` accepts missions, notices, messages and schedules of other features. Say in your report which rows you add to other replies. |
| Rules that only the finished round shows | Keep the order of `FEATURES`: it is the order of `on_login` and `settle`. |

Commit generated files last and in their own commit. Merge order: `engine`, `lives`, `growth`, `shops`,
`gacha`, `company`, `messages`, `photos`, `client`. `messages` comes late because it judges what the
others change. `client` works with any server, and without `photos` it shows the game's own save error.

## A feature

A feature is a subclass of `Feature` (`feature_context.py`) in the ordered list
`FEATURES` of `feature_routes.py`. Main lives keep `Quest.Start` in `main_live.py` and the lists in
`quest.py`, because they need the live switch; `LessonClock` in `lessons.py` follows area changes.

```python
class Gifts(Feature):
    media = False                       # True also runs it for the media account
    home_snapshot = True                # False when fill_home does not use the snapshot
    observes = frozenset()              # RPCs of older handlers to follow
    documents = {"gifts": check_gifts}  # feature documents it owns, with their checks
    emits = frozenset()                 # later events that it really sends, see below
    tutorials = frozenset()             # TutorialType numbers that it can play to the end
    announces = frozenset()             # those of functions that work while their tutorial stays finished

    def handle(self, path, plain, request_id): ...   # reply bytes, or None to pass on
    def fill_home(self, home, snapshot): ...         # add Home.Enter fields; read only
    def on_login(self, tx, login): ...               # join the Home.Login transaction
    def settle(self, tx): ...                        # end of every ctx.mutate transaction
    def observe(self, path): ...                     # after an RPC in `observes` was saved
```

`self.context` is the shared `FeatureContext`. The older handlers `main_lives`, `quest`, `lessons`,
`story_reads` and `home_talks` receive the same object as `self.features`; the last three also get
`request_id` in `handle`.

Reading the account for `fill_home` takes a noticeable part of Home.Enter on a phone. The media
account skips it, because its only Home feature, the diary, sets `home_snapshot = False`; there
the snapshot is None. `MainLives.fill_home` joins the same call while the live switch is on.

Features run after captured fixtures and before every older handler. `on_login`
and `settle` run in list order: the lesson clock pays before missions count an action, and
gifts look at title conditions last. `settle` also runs for logins and for the claims
themselves. It must be cheap and repeatable: judge the snapshot, not the call that led there.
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
the player. A feature that restores a function names the tutorial in `tutorials`; nobody edits the
table. Accounts that already have the finished row do not see it again. The name also lets the notice of the
VENUS office about that function arrive as a conversation (`message_arrivals.py`), so one feature alone names it.
Where only the tutorial is missing, `announces` lets the notice come without it.

| Tutorial | Opens after | Named by |
| --- | --- | --- |
| 2, 46, 48 photo, expression and 360 shooting | area 2 | `PhotoCreation`, only once the running game client can upload |
| 8 daily lives | area 5 | nobody, because the start of the tutorial has not been read completely; `DailyLives` announces it |
| 12 VENUS rank | area 5 | `VenusRank` |
| 16 accessory fusion | area 6 | `Accessories` |
| 10 level assist, 19 card reset | area 8 | `CardSupport` |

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
| `language`, `ja`, `ko` or `en` | `app_runtime.py` itself, from the language setting | `shops.py` and `gacha.py`, for texts that no master holds | The texts are Japanese, as the original ones |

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
`shops`, `market`, `exchange`, `messages`, `salary` and `photos`. Put a `version` number in each and declare it in `documents` of the owning class, together with a
function that checks every field:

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

| Source | How missions see it |
| --- | --- |
| Card level-ups | `card_level_up(card_id, levels)`, from `grow_card` |
| Star-ups, by pieces or by duplicates | `card_rarity_up(card_id, levels)`, from `grow_card` |
| Skill level-ups | `skill_level_up(card_id, levels)`, from `card_growth.py` |
| Live clears | `live_clear(quest_id, count)`, from the lives |
| Profile setting | `profileSet` in the `missions` document, noted by `Missions.observe` after the profile RPCs |
| Login days | `on_login`; `totalCount.loginCount` |
| Manager level, card level reached | `user.managerLevel`, `cards[].level` |
| Main-area clears | `quests[].lastClearedTime`, `areas[].clearQuestCount` |
| Lifetime gold | `totalCount.pointGoldAmount` |
| Accessory rarity | `accessories[]` with the `Accessory` master |
| Reliability | `characters[].reliability` |
| Mission-clear parents | Inside `missions.py` |
| Accessory fusion | `accessory_fusion(count)`, from `growth` |
| Photos taken | `photo_shoot(count)`, from `photos`, which also raises `totalCount.photoShootCount` |
| Best photo quality, all photos taken | `photos[].level`, `totalCount.photoShootCount` |

The rows of the last three lines stay hidden while no feature names the event in `emits`, because
nothing could move them. `Accessories` always names its own, `PhotoCreation` only where pictures can be stored. A daily play sends `live_clear` with its number of plays. The market needs no
event: its missions (types 31 and 32), like types 50 and 64, occur only in event missions, which stay hidden.
Types 7 (daily clears in an area) and 51 (accessory limit break) also occur in one and four missions of the
office, category 3. `missions.py` leaves the office out; whoever restores it needs a source for both.

Only actions that the snapshot cannot show later are events. `emit` rejects an
unknown name, a missing field and a count below one.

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
- photos: PhotoAbility, PhotoAbilityTarget, PhotoAllInOne, PhotoExpressionStagePosition, PhotoFacial,
  PhotoRarityLevel, and PhotoAbilitySet without the 2,131 sets that only a photo recipe names
- company and login: Salary, CompanySalarySetting, HierarchyReward, HierarchyDivisionReward, LoginBonus,
  LoginBonusText, Telephone
- Gacha and GachaButton with ten banners: the three ticket banners, the beginner banner
  `gacha-beginner-21-1126` and the six memorial banners of 2026-10-30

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
`photoShootTotalCount`, `satisfyCondition(s)`, `notSatisfyCondition(s)`. Any other kind, an empty setting
or a missing identity has no known answer and never satisfies a condition, even when negated;
`conditions.unsupported(condition_id)` lists the reasons. This reproduces the official
mission lists of two captures: 55 of 55 rows, and 55 of 56 where the last row needs an idol
obtained later in that session.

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
```

`grant` checks every reference and limit before the first change, so a refused reward leaves the
snapshot untouched. For a partial claim, `check` the rewards accepted so far plus the next one,
skip it on RpcFailure, and `grant` the accepted ones in one call. One call also merges equal
rewards into one result, as the official server does. For an action that must not fail because a
balance is full, `grant(tx, resources, truncate=True)` pays up to each limit and marks the result.
`gifts.post(tx, resources, days)` sends rewards to the gift box of an ordinary account instead.

- Reward kinds: item, card, card rarity EXP, accessory, character, costume, hair, photo pose, story, gold,
  stone, PvP and guild medals, manager EXP, emblem, decoration, anime, game and group story points, and
  hierarchy fixed points. Everything else raises UNIMPLEMENTED: photos, photo recipes, goods, paid stones.
- Cost kinds: item, free stone, gold, both medals and the story points.
- `roll` pays a reward for several plays. Where every entry has the amount 0, as in the 17 film rewards of
  the daily lives, each play brings one piece of one entry. Mixed lists stay refused.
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
activity level 1 with the default outfits of the master, although one capture shows a higher
level and one more outfit.

## Refusals that a screen understands

An `RpcFailure` shows the general error dialog. `ClientRefusal` (`client_errors.py`) also carries the client's
own error number, and optionally a dialog action and a text:

```python
raise ClientRefusal(RpcCode.FAILED_PRECONDITION, "the stock was replaced", ClientError.MARKET_ITEM_EXPIRED)
```

Use it only where the calling screen reacts to that number: 3013 and 3014 for the market, 3019 for a missing
replay, 3011 for a stone shortage in the gacha. Read the reaction in the client first; the general handler
(`0x47727ac`) treats 3010 and numbers up to 1005 in its own way. `kit.error_metadata` shows in a test what
the game would receive.

## Agreements between topics

**Battle.** `live_prepare.prepare(..., opponent=Opponent(user, cards))` adds the other side: an
`api.LiveUserInfo` with index 2 and lanes 6 to 10, whose cards need display idol and costume, and one row of
scoring facts for each lane. `lives` builds it from `live_opponents.py`; `engine` keeps the signature.
`prepare` reads only `id`, `quest` and `reference_chart_id` of the live, so a daily live can be passed as well.
The engine result keeps its shape; `lives` fills `detailLogId` and `isDisplayDetailAvailable`.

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
| used, the `assetId` of a photo of the account with `imageType` 2 | 200 for the bytes that are already stored, so that a repeated upload succeeds; 409 for other bytes, and for an imported photo whose picture is not here |
| any other | 404 |

A create RPC moves the id from the list into the new photo in one transaction, so a repeated upload always finds it
in one of the first two rows. A broken body is answered with 400, a missing `Content-Length` with 411, a too
large one with 413 and another type with 415. The library treats every status except 200 as a failed upload.

`<name>` matches `[A-Za-z0-9_.~-]{1,128}`. The URL of a picture is this address. Its content never changes once the
photo exists, because the game caches by URL. `Photo.GetImageURL` returns it for every owned photo of type 2 and 3 and never
fails a batch. The five RPCs that create a photo check that both files of every shot exist before the first
change. Pictures are files, not table rows: a new account table would stop account management in older apps.
The account data in a ZIP holds at most 64 MiB, so `photos` gives pictures their own size rule and a clear refusal.
`PhotoCreation` is asked before `photo_shooting.py`, so it opens the scenes of the ordinary account by itself;
`media = True` lets the media account save its photos as well.

**Banners.** The server may list a banner whose period is over only while the patched Condition pack is served.
`client_master_patch.py` holds the one list of reopened conditions for both sides, and puts it into
`context.runtime.reopened_conditions` only when the patched tag is really used.

**Home.** Each topic fills its own fields: `shops` the shop and booth identities and the free-item badge,
`gacha` `gachaInfos`, `company` `payslip`, the VENUS notice and `eventInfo.generalEventInfos`.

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
need `tx.context.cards.apply(row, assist_level)` in a first `kit.mutate`. Cover for every action:
success, unowned and unknown identities, limits, unchanged bytes on failure, exact retry, reused
identity with a different body, restart, unknown protobuf fields and the other account.

Do not commit captures or client data. Real-data tests read these variables and skip without them:
`IDOLY_LATEST_SERVER_DATA` (the pinned ServerData.zip), `IDOLY_TEST_MASTER_DIR` (a `master-json`
directory) and `IDOLY_OFFICIAL_USER_GET_DIR` (decoded official `User.Get` files).
The release workflow sets the first two, builds the live engine, runs every `tests/test_*.py` that
names one of these inputs and fails when such a test is skipped for another reason than a private input.

## Limits

- The iOS app allows 160 modules (`MAX_PROJECT_MODULES` in `ios-unified/prepare_runtime.py`), 10 MiB of
  source and 2 MiB per file; 137 modules are in use. A new module must be added to `project_modules` in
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
  `MAX_PICTURES` in `photo_store.py` says so. `photo_create.py` refuses a scene before an album reaches it, because no
  route deletes a photo and an account with more pictures could never be exported again.
  `MAX_ARCHIVE` in `account_manager.py` says so, and `ios_host.py` reads it there. The apps repeat the number in
  `AccountTransfers.java`, `android_server_runtime.py`, `macos-server/engine.py`, `ios-unified/native/IdolySettings.m` and
  the text `accounts_too_large` of the four `strings.xml`. `tests/test_photo_account_zip.py` compares them all, because an
  app with a smaller number refuses its own export.
