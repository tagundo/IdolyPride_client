"""Part and card stories pay 30 free stones once, beside the listed public stories."""
import os

import pytest

from feature_kit import UNKNOWN, Kit, assert_reply_covers_changes, masters
from idoly_local import story_read_rules as rules
from idoly_local import story_reads
from idoly_local.grants import CARD, Resource
from idoly_local.restored_master_data import MASTER_VERSION
from idoly_local.restored_masters import MasterCatalog
from idoly_local.rpc import RpcCode

READ, RELEASE = "/api.Story/Read", "/api.Story/ReleaseEpisode"
STONES = "rd_auto;stone;;30"
CARD_ID = "card-a-5"


def episode(number, **values):
    return {"episode": number, "storyId": f"st-main-{number}", "isReleased": True, "viewConditionId": "",
            "unlockConditionId": "", **values}


@pytest.fixture
def kit(tmp_path, monkeypatch):
    rows = masters()
    # The approved public payload has its own test; here the small master stands in for it.
    monkeypatch.setattr(rules, "MASTER_VERSION", MASTER_VERSION)
    monkeypatch.setattr(rules, "LATEST_MASTER_VERSION", "not-this-master")
    monkeypatch.setattr(story_reads, "PART_STORY_COUNT", 4)
    monkeypatch.setattr(story_reads, "CARD_STORY_COUNT", 6)

    def edit(snapshot):
        snapshot.balance.freeBalance, snapshot.balance.paidBalance = 100, 7
    result = Kit(tmp_path, edit=edit, tables={
        "Story": rows["Story"] + [{"id": f"st-main-{number}", "rewardId": STONES} for number in (2, 3)]
        + [{"id": "st-main-4", "rewardId": "rd_auto;gold;;30"}, {"id": "st-shelf-1", "rewardId": STONES}],
        "StoryPart": [
            {"id": "part-1", "viewConditionId": "", "unlockConditionId": "", "chapters": [
                {"chapter": 1, "route": 1, "episodes": [episode(1), episode(2, isReleased=False)]},
                {"chapter": 1, "route": 2, "episodes": [{**episode(3), "episode": 1}, episode(4)]}]}]})
    result.app = result.application()
    return result


def call(kit, path, **fields):
    raw = kit.app.story_reads.handle(path, kit.schema.request_type(path)(**fields).SerializeToString())
    return kit.schema.response_type(path).FromString(raw)


def read(kit, identity, **fields):
    return call(kit, READ, storyId=identity, isLast=True, **fields)


def own(kit, level=1):
    def change(tx):
        tx.context.grants.grant(tx, [Resource(CARD, CARD_ID, 1)])
        card = next(row for row in tx.snapshot.cards if row.cardId == CARD_ID)
        card.totalExp = (level - 1) * 100
        tx.context.cards.apply(card, 0)
        tx.snapshot.cards[0].MergeFromString(UNKNOWN)
    kit.mutate(change)


def test_a_part_episode_pays_once_and_a_skip_counts_too(kit):
    before, other = kit.snapshot(), kit.state.snapshot("other")
    reply = call(kit, READ, storyId="st-main-1", isLast=False)
    after = kit.snapshot()
    reward, = reply.rewards
    assert (reward.resourceType, reward.beforeAmount, reward.afterAmount, reward.amountI64) == (15, 100, 130, 30)
    assert (after.balance.freeBalance, after.balance.paidBalance) == (130, 7)
    assert [(row.storyId, row.statusType) for row in after.stories] == [("st-main-1", 2)]
    assert_reply_covers_changes(before, after, reply)
    stored = kit.dump()
    again = read(kit, "st-main-1")
    assert not again.rewards and again.commonResponse == reply.commonResponse and kit.dump() == stored
    kit.mutate(lambda tx: setattr(tx.snapshot.balance, "freeBalance", 100_000))
    assert not read(kit, "st-main-1").rewards  # Nothing is earned, so a full wallet is no obstacle.
    assert kit.state.snapshot("other") == other and UNKNOWN in kit.state.snapshot("player")[0]


def test_stories_outside_the_audited_scopes_are_refused(kit, monkeypatch):
    kit.refused(RpcCode.PERMISSION_DENIED, read, kit, "st-main-2")
    kit.refused(RpcCode.UNIMPLEMENTED, read, kit, "st-main-4")
    kit.refused(RpcCode.UNIMPLEMENTED, read, kit, "st-shelf-1")
    kit.refused(RpcCode.INVALID_ARGUMENT, read, kit, "missing")
    kit.refused(RpcCode.INVALID_ARGUMENT, read, kit, "")
    kit.mutate(lambda tx: setattr(tx.snapshot.balance, "freeBalance", 99_971))
    kit.refused(RpcCode.FAILED_PRECONDITION, read, kit, "st-main-1")
    kit.mutate(lambda tx: setattr(tx.snapshot.balance, "freeBalance", 0))
    for name, identity in (("PART_STORY_COUNT", "st-main-1"), ("CARD_STORY_COUNT", "st-card-a-1")):
        with monkeypatch.context() as patch:
            patch.setattr(story_reads, name, 99)
            kit.refused(RpcCode.FAILED_PRECONDITION, read, kit, identity)
    monkeypatch.setattr(rules, "MASTER_VERSION", "another-master")
    kit.refused(RpcCode.FAILED_PRECONDITION, read, kit, "st-main-1")


def test_a_card_story_needs_its_card_and_the_level_that_opens_it(kit):
    kit.refused(RpcCode.PERMISSION_DENIED, read, kit, "st-card-a-1")
    own(kit)
    assert len(read(kit, "st-card-a-1").rewards) == 1 and not read(kit, "st-card-a-1").rewards
    kit.refused(RpcCode.PERMISSION_DENIED, read, kit, "st-card-a-2")
    # An imported account may hold an opened row that the level alone does not explain.
    kit.mutate(lambda tx: tx.snapshot.stories.add(storyId="st-card-a-2", statusType=1))
    assert len(read(kit, "st-card-a-2").rewards) == 1
    kit.mutate(lambda tx: tx.snapshot.stories.add(storyId="st-card-a-3", statusType=1, isInvalid=True))
    kit.refused(RpcCode.PERMISSION_DENIED, read, kit, "st-card-a-3")


@pytest.mark.parametrize("level,opened", [(34, 1), (35, 2), (44, 2), (45, 3)])
def test_the_base_level_alone_opens_a_card_story(kit, level, opened):
    own(kit, level)
    kit.mutate(lambda tx: tx.snapshot.ClearField("stories"))
    for number in (1, 2, 3):
        identity = f"st-card-a-{number}"
        if number <= opened:
            assert read(kit, identity).rewards[0].amountI64 == 30
        else:
            kit.refused(RpcCode.PERMISSION_DENIED, read, kit, identity)


def test_releasing_an_open_episode_changes_nothing(kit):
    stored = kit.dump()
    place = dict(storyPartId="part-1", chapter=1, route=1, episode=1)
    assert not call(kit, RELEASE, **place).commonResponse.updatedData.stories and kit.dump() == stored
    read(kit, "st-main-1")
    assert call(kit, RELEASE, **place).commonResponse.updatedData.stories[0].statusType == 2
    assert call(kit, RELEASE, **place | {"route": 2}).HasField("commonResponse")
    kit.refused(RpcCode.UNIMPLEMENTED, call, kit, RELEASE, **place | {"episode": 2})
    for wrong in ({"storyPartId": "x"}, {"chapter": 2}, {"route": 3}, {"episode": 9}, {"episode": 0}):
        kit.refused(RpcCode.INVALID_ARGUMENT, call, kit, RELEASE, **place | wrong)


def test_the_whole_application_reads_a_story(kit):
    assert kit.send(kit.app, READ, storyId="st-main-1").rewards[0].afterAmount == 130


def test_the_original_master_holds_exactly_the_audited_scopes(tmp_path):
    directory = os.environ.get("IDOLY_TEST_MASTER_DIR")
    if not directory:
        pytest.skip("Set IDOLY_TEST_MASTER_DIR to check the original stories")
    reader = Kit(tmp_path).application().story_reads
    reader.catalog = MasterCatalog(directory)
    parts, cards = reader._part_episodes(), reader._card_stories()
    listed = rules.NO_REWARD_STORIES | rules.FREE_STONE_STORIES
    assert (len(parts), len(cards)) == (481, 1155) and not (parts.keys() | cards.keys()) & listed
    assert not parts.keys() & cards.keys() and all(episode["isReleased"] is True for _part, episode in parts.values())
    assert {reader._reward(identity) for identity in (*parts, *cards)} == {30}
