# Foundation for restored features

How to add a restored gameplay feature to the ordinary account. The foundation
gives every feature one transaction, one retry rule, one stat formula, one
reward helper and one dispatch list, so features can be written side by side.
With only the stubs in place the server answers exactly as before.

## Who edits which file

| Work | New files | Existing files |
| --- | --- | --- |
| 1 Card growth, item sale | `card_growth.py` | `tutorial_progression.py` |
| 2 Main lives | `live_prepare.py`, `main_live_rules.py` | `main_live.py`, `quest.py`, `main_live_qa.py`, `native-live-engine/` |
| 3 Missions, login bonus | `missions.py`, `login_bonus.py` | `card_level_missions.py` |
| 4 Lessons, stories, talks | none | `lessons.py`, `story_reads.py`, `home_talk.py` |
| 5 Gifts, titles, gachas | `gifts.py`, `gacha.py` | none |
| 6 Diary, media collection | `diary.py`, `media_collection.py` | `media_profile.py`, `media_runtime.py`, `media_panorama.py`, `social.py` |

- Do not edit the foundation files for one feature: `application.py`, `state.py`,
  `feature_context.py`, `feature_routes.py`, `restored_masters.py`, `conditions.py`,
  `card_projection.py`, `grants.py`, `tests/feature_kit.py`. Report a gap instead.
- Never edit a file listed in `SOURCE_COMPONENTS` of `tools/latest_server_data_pin.py` or
  `COMPONENTS` of `tools/korean_server_data_pin.py`. Both `load_pin()` checks must pass.
- `card_level_missions.py` must stay importable: the pinned `gameplay.py` imports
  `initialize_mission`, `mission_master` and `saved_mission` from it, and the media account, where
  `missions.py` is off, still raises and lists its one achievement there.
- `social.py` keeps its empty `Gift` lists. The media account still needs them, and
  `gifts.py` answers first for the ordinary account.
- Only the integrator edits `README.md`, `docs/gameplay-status.md`,
  `docs/original-client-baseline.md` and the RPC coverage CSV. When an RPC is answered for the
  first time or by another module, run `tools/rpc_coverage.py`, write its `scope_limit` and correct
  the counts in `docs/original-client-baseline.md`; `tests/test_rpc_coverage.py` fails until then.

## A feature

A feature is a subclass of `Feature` (`feature_context.py`) in the ordered list
`FEATURES` of `feature_routes.py`. All features of this round are already listed;
items 1, 3, 5 and 6 answer their RPCs there. Item 2 has `MainLiveRules` for its login
repair, and keeps its RPCs in `main_live.py` and `quest.py`. Item 4 has `LessonClock` in
`lessons.py` for area changes, and keeps its RPCs in its three files.

```python
class Gifts(Feature):
    media = False                       # True also runs it for the media account
    home_snapshot = True                # False when fill_home does not use the snapshot
    observes = frozenset()              # RPCs of older handlers to follow
    documents = {"gifts": check_gifts}  # feature documents it owns, with their checks

    def handle(self, path, plain, request_id): ...   # reply bytes, or None to pass on
    def fill_home(self, home, snapshot): ...         # add Home.Enter fields; read only
    def on_login(self, tx, login): ...               # join the Home.Login transaction
    def settle(self, tx): ...                        # end of every ctx.mutate transaction
    def observe(self, path): ...                     # after an RPC in `observes` was saved
```

`self.context` is the shared `FeatureContext`. The handlers of items 2 and 4
receive the same object as `self.features`; `lessons`, `story_reads` and
`home_talks` also get `request_id` in `handle`.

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
[its rules](messages-and-calls.md#with-the-other-features).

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

### Area changes and the lesson clock

A live clears an area inside item 2's `Quest.Start` transaction. The only place where item 4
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
| `schema`, `state`, `profile`, `master_dir`, `media_mode`, `features` | Plain attributes. |

`mutate` turns a malformed request into INVALID_ARGUMENT and any `ValueError`
into FAILED_PRECONDITION. An exception anywhere leaves the account unchanged.

Use `receipt=True` when the request does not say which state it wants (sell,
draw, claim, one more skill level). The client then sends `x-app-request-id`. An
exact retry gets the stored reply and does not run `change` again; a reused
identity with another body is refused. The newest 256 replies are kept per
account. `ruleset="live-v5"` marks a live: it always has a receipt, `change` must
set `tx.seed`, and the newest 32 replies are kept, compressed. A stored live reply
survives a ruleset rename, but not another master version.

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
snapshot import. Reserved names: `missions`, `login_bonus`, `gifts`, `gacha`,
`diary`, `lessons`. Put a `version` number in each and declare it in `documents` of the
owning class, together with a function that checks every field:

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
| Skill level-ups | `skill_level_up(card_id, levels)`, from item 1 |
| Live clears | `live_clear(quest_id, count)`, from item 2 |
| Profile setting | `profileSet` in the `missions` document, noted by `Missions.observe` after the profile RPCs |
| Login days | `on_login`; `totalCount.loginCount` |
| Manager level, card level reached | `user.managerLevel`, `cards[].level` |
| Main-area clears | `quests[].lastClearedTime`, `areas[].clearQuestCount` |
| Lifetime gold | `totalCount.pointGoldAmount` |
| Accessory rarity | `accessories[]` with the `Accessory` master |
| Reliability | `characters[].reliability` |
| Mission-clear parents | Inside `missions.py` |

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
ActivityAbility, CardDuplicateExp, CardDuplicateReward, CardEvolution,
CardEvolutionLevel, CardEvolutionLevelRelease, CardRank, FunctionLock, LiveAbility,
LoginBonus, LoginBonusText, MusicMasteryLevel, MusicMasteryReward,
MusicMasteryRewardSet, PhotoAllInOne, StaffLevel, Telephone, and only the three ticket banners
of Gacha and GachaButton. A shipped table always wins. An older payload fails
closed; `catalog.available("LoginBonus")` lets a feature stay off there.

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
`readStory`, `finishedMessage`, `fanAmount`, `reliability`, `activityLevel`, `satisfyCondition(s)`,
`notSatisfyCondition(s)`. Any other kind, an empty setting or a missing identity has no known
answer and never satisfies a condition, even when negated;
`conditions.unsupported(condition_id)` lists the reasons. This reproduces the official
mission lists of two captures: 55 of 55 rows, and 55 of 56 where the last row needs an idol
obtained later in that session.

`jst_day(ms)`, `jst_week(ms)` (Monday 00:00) and `jst_day_end(ms, days)` are the only
calendar functions. Compare day numbers, never 24-hour spans.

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

`grow_card(tx, card, total_exp=, rarity_total_exp=, rank_total_exp=) -> Growth(levels, rarities)`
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
```

`grant` checks every reference and limit before the first change, so a refused reward leaves the
snapshot untouched. For a partial claim, `check` the rewards accepted so far plus the next one,
skip it on RpcFailure, and `grant` the accepted ones in one call. One call also merges equal
rewards into one result, as the official server does. For an action that must not fail because a
balance is full, `grant(tx, resources, truncate=True)` pays up to each limit and marks the result.
`gifts.post(tx, resources, days)` sends rewards to the gift box of an ordinary account instead.

- Reward kinds: item, card, accessory, character, costume, hair, story, gold, stone, PvP and
  guild medals, manager EXP, emblem, decoration, anime, game and group story points, and
  hierarchy fixed points. Everything else raises UNIMPLEMENTED.
- Cost kinds: item, gold and free stone.
- Items with a stated lifetime expire after 7 or 180 days at 23:59:59.999 JST.
- A new card brings its idol, default outfits, card outfit and first story. A copy adds
  `CardDuplicateExp` and pays medals by the rarity before that copy.
- A card cannot hold more rarity EXP than its last star needs. The rest of a copy becomes
  `item-card_limit_break`, one piece for one EXP, and is reported next to the medals.
- A copy of a card with evolution levels (the nine `link` cards) raises UNIMPLEMENTED. It would
  also open a skill and pay outfits. No reward or gacha of this round contains one.

Local policies, because no source settles them: items that expire first are spent first; only
free stones are spent; pieces for surplus rarity EXP go straight to the inventory, one for one
(the original gacha text states the conversion for gifts, but no rate); a new idol starts at
activity level 1 with the default outfits of the master, although one capture shows a higher
level and one more outfit.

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

- The iOS app allows 128 modules and 2 MiB per source file; 120 modules are in use. A new module
  must be added to `project_modules` in `ios-unified/runtime_inputs.json` and to
  `STARTUP_FAILURE_FILES` in `ios_host.py` and `ios-unified/probe/smoke_probe.py` (a test compares
  them), must be imported from the server, and must not end in `_qa`, `_capture` or `_build`.
  Android packs every module by itself.
- The account ZIP has schema 3 and accepts schemas 1 and 2. An older app cannot list, export or
  restore accounts in a database that this version has opened, and opens Home only for accounts
  that have not cleared area 1. Say so in the release notes.
- Before `State` changes a database of an older app, it copies it once to
  `account-management/before-schema-3-<name>`. A new account table needs a new schema number, so
  that the next update makes its own copy.
- `State` lists the tables that never leave the device in `_LOCAL_TABLES`. Any other unknown
  table stops account management for the whole server, so a feature must not add one.
- An account ZIP holds at most 64 MiB, 20,000 rows and 64 MiB of unpacked live replies.
