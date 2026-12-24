"""Where a photo is used, and what its abilities are worth."""
import os
from pathlib import Path

import pytest

from feature_kit import USER, Kit, assert_reply_covers_changes, schema
from idoly_local import photo_rules
from idoly_local.restored_masters import MasterCatalog
from idoly_local.rpc import RpcCode, RpcFailure

DELETE = "/api.Photo/Delete"


def test_an_ability_is_worth_its_quality_and_its_grade():
    master = {"photoAbilityLevels": [{"level": 60, "value": "205"}, {"level": 65, "value": "210"}],
              "photoAbilityGrades": [{"grade": 1, "bonusPermil": 1000, "bonusValue": 0}, {"grade": 2, "bonusPermil": 1100, "bonusValue": 3}]}
    assert (photo_rules.ability_value(master, 60, 1), photo_rules.ability_value(master, 60, 2)) == (205, 228)
    for level, grade in ((62, 1), (60, 3)):
        with pytest.raises(RpcFailure) as failure:
            photo_rules.ability_value(master, level, grade)
        assert failure.value.code == RpcCode.FAILED_PRECONDITION


def test_the_captured_photos_have_the_calculated_values():
    masters, captures = os.environ.get("IDOLY_TEST_MASTER_DIR"), os.environ.get("IDOLY_OFFICIAL_USER_GET_DIR")
    if not masters or not captures:
        pytest.skip("Set IDOLY_TEST_MASTER_DIR and IDOLY_OFFICIAL_USER_GET_DIR to check official photos")
    abilities, checked = MasterCatalog(Path(masters)).ids("PhotoAbility", required=True), 0
    for path in Path(captures).glob("*.bin"):
        snapshot = schema().response_type(USER).FromString(path.read_bytes())
        for photo in (*snapshot.photos, *snapshot.photoReport.photos):
            for row in photo.abilities:
                assert photo_rules.ability_value(abilities[row.photoAbilityId], photo.level, row.grade) == row.effectValue
                checked += 1
    assert checked >= 54


def test_a_photo_leaves_every_unit_that_wears_it(tmp_path):
    def edit(snapshot):
        snapshot.deckPositions.add(number=1, position=1, cardId="card-a-3", photoIds=["a", "b", "c"])
        snapshot.deckPositions.add(number=2, position=1, cardId="card-a-3", photoIds=["c"])
        snapshot.leagueDeckPositions.add(position=3, cardId="card-b-3", photoIds=["b"])
        snapshot.photos.add(photoId="a")
        snapshot.photos.add(photoId="d")
        snapshot.profile.favoritePhotoId = "a"
    kit = Kit(tmp_path, edit=edit)
    before = kit.snapshot()
    assert photo_rules.worn(before) == {"a", "b", "c"}
    assert [photo_rules.is_name_card(before, photo) for photo in before.photos] == [True, False]
    reply = kit.mutate(lambda tx: photo_rules.detach(tx, ["b", "a", "z"]), path=DELETE)
    after = kit.snapshot()
    assert [list(row.photoIds) for row in (*after.deckPositions, *after.leagueDeckPositions)] == [["c"], ["c"], []]
    assert len(reply.commonResponse.updatedData.deckPositions) == 1
    assert_reply_covers_changes(before, after, reply)
