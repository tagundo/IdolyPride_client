"""Embedded original tables are exact, versioned and never override a payload."""
import ast
import hashlib
import json
import os
from pathlib import Path

import pytest

from idoly_local import restored_master_data as data, restored_masters
from idoly_local.restored_masters import MasterCatalog, decode_table
from idoly_local.rpc import RpcCode, RpcFailure
from tools import build_restored_masters as tool

ROOT = Path(__file__).resolve().parents[1]


def catalog(tmp_path, version=data.MASTER_VERSION, **tables):
    tmp_path.mkdir(exist_ok=True)
    (tmp_path / "!version.txt").write_text(version)
    for name, raw in tables.items():
        (tmp_path / (name + ".json")).write_text(raw)
    return MasterCatalog(tmp_path)


def test_every_embedded_table_matches_the_committed_provenance():
    provenance = json.loads(tool.PROVENANCE.read_text())
    assert provenance["master_version"] == data.MASTER_VERSION == tool.MASTER_VERSION
    assert set(provenance["tables"]) == set(data.TABLES) == set(tool.TABLES)
    for table, proof in provenance["tables"].items():
        rows = decode_table(table)
        raw = tool.canonical(rows)
        assert (len(rows), len(raw), hashlib.sha256(raw).hexdigest()) == (
            proof["rows"], proof["json_bytes"], proof["json_sha256"])
        assert ("filter" in proof) == (proof["rows"] != proof["source_rows"]) == (table in tool.FILTERS)
    pin = json.loads((ROOT / "data/latest-server-data-pin.json").read_text())["source_blob"]
    assert provenance["source"] == {"bytes": pin["bytes"], "sha256": pin["sha256"]}


def test_the_module_is_plain_data_within_the_mobile_source_limit():
    raw = tool.MODULE.read_bytes()
    assert len(raw) < 2 * 1024**2
    assert all(isinstance(node, ast.Assign) for node in ast.parse(raw).body)


def test_only_the_named_gachas_and_their_buttons_ship_and_none_needs_paid_stones():
    gachas = {row["id"]: row for row in decode_table("Gacha")}
    buttons = {row["id"]: row for row in decode_table("GachaButton")}
    assert set(gachas) == {*tool.TICKET_GACHAS, *tool.STONE_GACHAS, *tool.WORK_GACHAS} and len(gachas) == 18
    assert not [row["id"] for row in buttons.values() if "paid" in row["consumptionId"]]
    assert {button for row in gachas.values() for button in row["buttonIds"]} == set(buttons)
    assert {row["gachaId"] for row in buttons.values()} == set(gachas)


def test_photo_rows_share_equal_parts_and_leave_out_the_sets_of_recipes():
    abilities, sets = decode_table("PhotoAbility"), decode_table("PhotoAbilitySet")
    levels = [entry for row in abilities for entry in row["photoAbilityLevels"]]
    assert len({id(entry) for entry in levels}) == len({(entry["level"], entry["value"]) for entry in levels})
    assert len(levels) > 1.5 * len({id(entry) for entry in levels})
    known = {row["id"] for row in abilities}
    assert len(sets) == 1683 and not [row["id"] for row in sets if "recipe" in row["id"]]
    assert all(identity in known for row in sets for identity in row["photoAbilityIds"])
    assert {row["abilityTargetId"] for row in abilities} - {""} <= {row["id"] for row in decode_table("PhotoAbilityTarget")}


def test_every_photo_recipe_is_put_together_from_its_group(tmp_path):
    groups, sets = decode_table("PhotoRecipe"), {row["id"]: row for row in decode_table("PhotoRecipeAbilitySet")}
    assert len(groups) == 22 and tool.FILTERS["PhotoRecipe"]["grouped"] == restored_masters._RECIPE_COLUMNS
    names, masters = [name for group in groups for name in group["id"]], catalog(tmp_path)
    assert len(names) == len(set(names)) == 10248 and len(sets) == 2131
    first = masters.photo_recipe("photo-recipe-5-rare-3-001")
    assert (first["level"], first["minPhotoLevel"], first["maxPhotoLevel"], first["photoAbilitySetId"], first["order"]) == (
        3, 125, 145, "pab-set-recipe-5-rare-001", 630001)
    assert {masters.photo_recipe(name)["photoAbilitySetId"] for name in names} == set(sets)
    known = {row["id"] for row in decode_table("PhotoAbility")}
    assert all(identity in known for row in sets.values() for identity in row["photoAbilityIds"])
    assert masters.photo_recipe("photo-recipe-none") is None is MasterCatalog(None).photo_recipe(names[0])
    assert catalog(tmp_path / "old", version="0" * 64).photo_recipe(names[0]) is None


def test_a_payload_that_ships_the_recipes_has_ordinary_rows(tmp_path):
    rows = [{"id": f"photo-recipe-{number}", "photoAbilitySetId": f"set-{number}", "order": number} for number in (1, 2)]
    masters = catalog(tmp_path, PhotoRecipe=json.dumps(rows))
    assert [masters.photo_recipe(row["id"]) for row in rows] == rows
    assert masters.photo_recipe("p") is None is masters.photo_recipe("photo-recipe-5-rare-3-001")


def test_the_tables_of_the_third_round_refer_to_each_other():
    decks, users = ({row["id"] for row in decode_table(name)} for name in ("ExerciseDeck", "ExerciseUser"))
    groups = {name: {row["groupId"] for row in decode_table("Exercise" + name + "Group")} for name in ("Card", "Photo", "Accessory")}
    photos = {row["id"] for row in decode_table("PhotoAllInOne")}
    for row in decode_table("Exercise"):
        assert row["exerciseUserId"] in users and row["exerciseDeckId"] in decks | {""}
        assert all(row[f"exercise{name}GroupId"] in found | {""} for name, found in groups.items())
    assert {entry["photoAllInOneId"] for row in decode_table("ExercisePhotoGroup") for entry in row["photos"]} <= photos
    levels = {(row["parameterType"], row["level"]) for row in decode_table("StaffLevel")}
    assert {(row["parameterType"], row["levelLimit"]) for row in decode_table("StaffLevelLimitBreakRank")} <= levels
    assert len(decode_table("CompanyEnjoyObtainPointItemSetting")) == 20 * 30 and len(decode_table("Guild")) == 8
    tags = {row["id"] for row in decode_table("ShowcaseHashtag")}
    assert {tag for row in decode_table("ShowcaseToy") for tag in row["hashTagIds"]} <= tags


def test_a_catalog_fills_absent_tables_only_for_the_same_master_version(tmp_path):
    current = catalog(tmp_path / "current")
    assert current.available("LoginBonus", "CardRank") and not current.available("Quest")
    assert len(current.ids("LoginBonus", required=True)) == 161
    assert current.ids("LoginBonus") is current.ids("LoginBonus")
    assert current.rows("NoSuchTable") == []
    old = catalog(tmp_path / "old", version="961e456499039e31248a818a911c8d95f92461f86aff4674ba07e29c32afcf60",
                  CardRank="[]")
    assert not old.available("LoginBonus") and old.available("CardRank")
    with pytest.raises(RpcFailure) as failure:
        old.rows("LoginBonus")
    assert failure.value.code == RpcCode.FAILED_PRECONDITION
    assert MasterCatalog(None).rows("LoginBonus") == [] and not MasterCatalog(None).available("LoginBonus")


def test_a_shipped_table_always_wins_even_when_it_is_broken(tmp_path):
    shipped = catalog(tmp_path, LoginBonus='[{"id":"shipped"}]', CardRank="broken", LiveAbility="[]")
    assert list(shipped.ids("LoginBonus")) == ["shipped"]
    assert shipped.rows("LiveAbility") == []
    for table in ("CardRank", "LiveAbility"):
        with pytest.raises(RpcFailure):
            shipped.rows(table, required=True)


@pytest.mark.parametrize("entry", [
    lambda count, size, digest, text: (count + 1, size, digest, text),
    lambda count, size, digest, text: (count, size - 1, digest, text),
    lambda count, size, digest, text: (count, size, "0" * 64, text),
    lambda count, size, digest, text: (count, size, digest, text[:-5]),
    lambda count, size, digest, text: (count, size, digest, "not base85 \n"),
])
def test_a_damaged_embedded_table_fails_closed(monkeypatch, entry):
    monkeypatch.setitem(data.TABLES, "CardRank", entry(*data.TABLES["CardRank"]))
    with pytest.raises(RpcFailure, match="Damaged embedded master table"):
        decode_table("CardRank")


def reward(identity, *amounts):
    return {"id": identity, "resources": [{"resourceType": 1, "resourceId": "item", "amount": row} for row in amounts]}


def test_rewards_are_condensed_and_the_parsed_rows_are_not_kept(tmp_path):
    rows = catalog(tmp_path, Reward=json.dumps([reward("a", 1, 2), reward("b", 2), reward("empty")]))
    assert rows.rewards() == {"a": ((1, "item", 1), (1, "item", 2)), "b": ((1, "item", 2),), "empty": ()}
    assert rows.rewards() is rows.rewards() and "Reward" not in rows.loaded
    assert catalog(tmp_path / "older").rewards() == MasterCatalog(None).rewards() == {}


@pytest.mark.parametrize("raw", ("{", "[1]", "{}", '["ab"]', '[{"id": "a"}]', '[{"id": "", "resources": []}]',
                                 '[{"id": "a", "resources": [{"amount": 1, "resources": []}]}]',
                                 '[{"resourceType": 1}]', json.dumps([reward("a", 1), reward("a", 2)])))
def test_a_damaged_reward_table_fails_closed(tmp_path, raw):
    rows = catalog(tmp_path, Reward=raw)
    for _try in range(2):
        with pytest.raises(RpcFailure) as failure:
            rows.rewards()
        assert failure.value.code == RpcCode.FAILED_PRECONDITION


def test_the_generator_is_deterministic_and_records_its_filter():
    tables = {table: [{"id": table, "text": "원본"}] for table in tool.TABLES}
    tables["Gacha"] = [{"id": key} for key in (*tool.GACHAS, "gacha-other")]
    tables["GachaButton"] = [{"id": "button", "gachaId": key} for key in (*tool.GACHAS, "gacha-other")]
    tables["PhotoAbilitySet"] = tables["PhotoRecipeAbilitySet"] = [{"id": "pab-set-1-0001"}, {"id": "pab-set-recipe-3-0001"}]
    tables["PhotoRecipe"] = [{"id": number, "photoAbilitySetId": "set", "order": 1, "level": number // 2} for number in range(3)]
    packs = {table: {"file_name": "pack", "bytes": 1, "sha256": "0" * 64} for table in tool.TABLES}
    first, second = (tool.build(tables, packs, {"bytes": 1, "sha256": "0" * 64}) for _ in range(2))
    assert first == second
    proof = json.loads(first[1])["tables"]
    assert (proof["Gacha"]["source_rows"], proof["Gacha"]["rows"]) == (19, 18)
    assert (proof["PhotoAbilitySet"]["source_rows"], proof["PhotoAbilitySet"]["rows"]) == (2, 1)
    assert proof["PhotoRecipeAbilitySet"]["filter"]["source"] == "PhotoAbilitySet" == tool.pack_name("PhotoRecipeAbilitySet")
    assert tool.select("PhotoRecipeAbilitySet", tables["PhotoAbilitySet"]) == [{"id": "pab-set-recipe-3-0001"}]
    assert tool.select("PhotoRecipe", tables["PhotoRecipe"]) == [
        {"level": 0, "id": [0, 1], "photoAbilitySetId": ["set", "set"], "order": [1, 1]},
        {"level": 1, "id": [2], "photoAbilitySetId": ["set"], "order": [1]}]
    tables["Gacha"] = tables["Gacha"][1:]
    with pytest.raises(ValueError, match="restored_filter_rows_missing"):
        tool.build(tables, packs, {})


def test_embedded_rows_equal_freshly_decoded_original_packs():
    path = os.environ.get("IDOLY_LATEST_SERVER_DATA")
    if not path:
        pytest.skip("Set IDOLY_LATEST_SERVER_DATA to the pinned latest ServerData.zip")
    pytest.importorskip("sqlcipher3")
    tables, packs, source = tool.decode(Path(path))
    for table in tool.TABLES:
        assert decode_table(table) == tool.select(table, tables[table])
    assert tool.build(tables, packs, source)[1] == tool.PROVENANCE.read_bytes()
