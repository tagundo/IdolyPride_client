#!/usr/bin/env python3
"""Derive the iOS pins for picking one idol several times from the original 6.1.1 clients.

Works like ``audit_phone_subtitles.py`` and shares its options. Android keeps its
pins in ``same_idol_pick.hpp`` and gets no profile row; the run compares them
and proves every object offset of that header in the code of both clients.
"""
from __future__ import annotations

import re
import struct

import audit_phone_subtitles as pins

need = pins.need
HEADER = pins.ROOT / "client-presentation/native/same_idol_pick.hpp"
LIST = "Solis.OutGame.PhotographyCharacterSelectListPresenter"
TILE = "Solis.OutGame.PhotographyCharacterSelectListCellPresenter"
MODEL = "Solis.OutGame.PhotographyCharacterSelectListCellModel"
TOP = "Solis.OutGame.PhotographyTopScreenPresenter"  # The tabs and their tiles.
SCREEN = "Solis.OutGame.LivePhotographyScreenPresenter"  # The later screen: song, stage and positions.
PARAM, TOKEN = "Solis.OutGame.PhotographyTopTransitionParam", "System.Threading.CancellationToken"
SHEET = (SCREEN, "OpenCharacterPositionSheetAsync", (TOKEN,))
SHEET_STEP = (SCREEN + "/<OpenCharacterPositionSheetAsync>d__23", "MoveNext", ())
HOOKS = ("same_idol_live_initialize", "same_idol_tile_click", "same_idol_place_reset", "same_idol_sheet_button",
         "same_idol_all_reset")
OUTFIT_HOOKS = ("same_idol_song", "same_idol_row", "same_idol_replace", "same_idol_change", "same_idol_actor")
BASE = SCREEN + "Base`3"
ACTOR = "Solis.Common.Data.ActorCostume"
USER = "Solis.Common.Proto.Transaction.UserCharacter"
CHARACTER = "Solis.Common.Proto.Master.Character"


def outfit_rows(original, platform):
    rows = pins.method_rows(original, platform, {
        "same_idol_song": (SCREEN, "InitializeAsync", ("Solis.OutGame.LivePhotographyScreenTransitionParam", TOKEN),
                           "UniTask(void*,void*,void*,const MethodInfo*)"),
        "same_idol_replace": ("Solis.OutGame.CostumeSheetPresenter", "<Bind>b__5_0",
                              ("UniRx.CollectionReplaceEvent`1<" + ACTOR + ">",), "void(void*,void*,const MethodInfo*)"),
        "same_idol_actor": (SCREEN + "/<>c__DisplayClass18_0", "<OnExecuteConfirmSheetAsync>b__0",
                            (USER,), "void*(void*,void*,const MethodInfo*)"),
    })
    rows["same_idol_row"] = pins.shared_method(original, platform, BASE + "/<>c__DisplayClass32_0",
        "<SetupCostumeSheet>b__2", "ActorPair(void*,void*,const MethodInfo*)",
        (".<>f__AnonymousType1`2<" + USER + ",System.Int32>",), 3)
    rows["same_idol_change"] = pins.shared_method(original, platform, BASE, "<OnCostumeChange>b__31_1",
        "void(void*,void*,void*,const MethodInfo*)", (CHARACTER, ACTOR), 3)
    need(rows["same_idol_row"]["return_type"] == f"System.ValueTuple`2<{CHARACTER},{ACTOR}>", "pair_type_differs")
    return {key: rows[key] for key in OUTFIT_HOOKS}


METHODS = {
    "same_idol_live_initialize": (TOP, "InitializeAsync", (PARAM, TOKEN),
                                  "UniTask(void*,void*,void*,const MethodInfo*)"),
    "same_idol_tile_click": (LIST, "OnClickCell", (TILE,), "void(void*,void*,const MethodInfo*)"),
    "same_idol_place_reset": (LIST, "ResetCell", ("System.Int32",), "void(void*,int32_t,const MethodInfo*)"),
    # The iOS compiler merged the method that opens the position sheet into the handler of
    # its button. The method itself has no caller there, so the handler is hooked instead.
    "same_idol_sheet_button": (SCREEN, "<SetEvent>b__13_0", (), pins.SELF),
    "same_idol_all_reset": (LIST, "ResetCells", (), pins.SELF),
    "same_idol_set_index": (MODEL, "set_SelectedIndex", ("System.Int32",), "void(void*,int32_t,const MethodInfo*)"),
}
ANDROID = {"live_initialize": METHODS["same_idol_live_initialize"][:3], "tile_click": METHODS["same_idol_tile_click"][:3],
           "place_reset": METHODS["same_idol_place_reset"][:3], "all_reset": METHODS["same_idol_all_reset"][:3],
           "position_sheet": SHEET,
           "set_selected_index": METHODS["same_idol_set_index"][:3]}
# The call of the sheet's first step in that handler.
SHEET_CALL = 0x33B0F40
# Every offset of the header: the instruction that uses it in each client, and what
# that instruction adds to the offset. Entries of the dictionary start behind the array
# header, which the Android code keeps in the displacement.
CODE = {
    "song_cast": ((0x59B8390, 0), (0x33B32E4, 0)),
    "row_owner": ((0x7E227D8, 0), (0x60877BC, 0)),
    "row_user": ((0x7E227C8, 0), (0x60877A8, 0)),
    "row_place": ((0x7E22760, 0), (0x6087734, 0)),
    "event_new_actor": ((0x51E9510, 0), (0x2B41AC8, 0)),
    "confirm_owner": ((0x59B65C8, 0), (0x33B13C0, 0)),
    # The step of the sheet goes from the screen with the tabs over its live page to the list.
    "screen_live_page": ((0x59B9A44, 0), (0x33B4AC8, 0)),
    "presenter_list": ((0x65355DC, 0), (0x41B9B8C, 0)), "list_tiles": ((0x59A3228, 0), (0x339BEE0, 0)),
    "list_cast": ((0x59A329C, 0), (0x339BF88, 0)), "list_places": ((0x59A29D0, 0), (0x339B4E4, 0)),
    "tile_model": ((0x59A3288, 0), (0x339BF58, 0)), "model_character": ((0x59A2808, 0), (0x339B27C, 0)),
    "model_index": ((0x59A0A7C, 0), (0x339BF74, 0)), "property_value": ((0x59A0A84, 0), (0x339BF7C, 0)),
    "character_id": ((0x59A292C, 0), (0x339B488, 0)), "collection_items": ((0x81E46E4, 0), (0x650DF50, 0)),
    "list_items": ((0x59A2834, 0), (0x339B2F8, 0)), "list_size": ((0x59A2848, 0), (0x339B300, 0)),
    "array_length": ((0x59A284C, 0), (0x339B304, 0)), "array_first": ((0x59A2A1C, 0), (0x339B51C, 0)),
    "dictionary_entries": ((0x651CB60, 0), (0x41A4BD8, 0)), "dictionary_count": ((0x651CB50, 0), (0x41A4BC0, 0)),
    "entry_size": ((0x651CB84, 0), (0x41A4C08, 0)), "entry_tile": ((0x651CB94, 0x20), (0x41A4C0C, 0)),
}
# The same offsets as the metadata names them, where the class is not generic.
FIELDS = {
    "confirm_owner": (SCREEN + "/<>c__DisplayClass18_0", "<>4__this"),
    "list_tiles": (LIST, "_cells"), "list_cast": (LIST, "_selectedCharacters"),
    "list_places": (LIST, "_requiredSelectedCharacterCount"), "tile_model": (TILE, "<Model>k__BackingField"),
    "model_character": (MODEL, "<Character>k__BackingField"), "model_index": (MODEL, "_selectedIndexProperty"),
    "character_id": ("Solis.Common.Proto.Master.Character", "id_"),
    "text_length": ("System.String", "_stringLength"), "text_first": ("System.String", "_firstChar"),
}


def header_offsets(text):
    """The offsets of the header; its limits are signed numbers and not among them."""
    found = {}
    for line in re.findall(r"inline constexpr size_t ([^;]+);", text):
        for name, value in re.findall(r"(\w+) = (0x[0-9a-f]+|\d+)", line):
            need(name not in found, "header_offset_repeated")
            found[name] = int(value, 0)
    return found


def header_pins(text):
    return {name: (int(rva, 16), bytes(int(value, 16) for value in listed.split(",")).hex())
            for name, rva, listed in re.findall(r'constexpr Pin (\w+)\{"[^"]+", (0x[0-9a-f]+)u,\s*\{([^}]+)\}\};', text)}


def displacement(word):
    """What an unsigned-offset load or store adds, or the bytes of a scaled index."""
    if word & 0x3B000000 == 0x39000000:
        scale = 4 if word & 0x04800000 == 0x04800000 else word >> 30
        return (word >> 10 & 0xFFF) << scale
    need(word & 0xFFE00000 == 0x8B000000, "offset_instruction_differs")  # add x, x, x, lsl #n
    return 1 << (word >> 10 & 63)


def branch_target(original, address):
    word = struct.unpack_from("<I", original.b, original.offset(address))[0]
    need(word >> 26 == 0x25, "direct_call_differs")
    distance = word & 0x3FFFFFF
    return address + 4 * (distance - (1 << 26) if distance & 1 << 25 else distance)


def derive(original, platform):
    text = HEADER.read_text()
    offsets = header_offsets(text)
    need(set(offsets) == set(CODE) | {"text_length", "text_first"}, "header_offset_unproven")
    for name, places in CODE.items():
        address, base = places[platform == "ios"]
        word = struct.unpack_from("<I", original.b, original.offset(address))[0]
        need(displacement(word) - base == offsets[name], platform + "_code_offset_differs:" + name)
    for name, (owner, field) in FIELDS.items():
        need(original.fields(owner)[field]["offset"] == offsets[name], platform + "_field_offset_differs:" + name)
    need(original.fields("Solis.Common.Proto.Transaction.UserCharacter")["characterId_"]["offset"]
         == offsets["character_id"], platform + "_user_character_differs")
    outfits = outfit_rows(original, platform)
    if platform == "android":
        found = {name: original.method(owner, method, len(types), types) for name, (owner, method, types) in ANDROID.items()}
        expected = {name: (int(row["rva"], 16), row["prefix"]) for name, row in found.items()}
        expected.update({name.removeprefix("same_idol_"): (int(row["rva"], 16), row["prefix16"])
                         for name, row in outfits.items()})
        need(expected == header_pins(text),
             "android_pins_differ")
        return {}, {}
    rows = pins.method_rows(original, platform, METHODS) | outfits
    step = original.method(SHEET_STEP[0], SHEET_STEP[1], 0, ())
    need(rows["same_idol_sheet_button"]["rva"] < SHEET_CALL < rows["same_idol_sheet_button"]["rva"] + 0xAC
         and branch_target(original, SHEET_CALL) == int(step["rva"], 16), "ios_sheet_button_differs")
    return rows, {"same_idol_pick": {
        "schema": 1, "scope": "Idol list of the photography live tab only, and only while the server allows it",
        "position_sheet": "Hooked at the handler of its button, into which the iOS compiler merged the method",
        "field_offsets": offsets, "original_calls_forwarded_at_most_once": True, "runtime_verified": False}}


def main(argv=None):
    pins.run(__doc__, derive, argv, hooks=HOOKS + OUTFIT_HOOKS, prefixes=("same_idol_",))


if __name__ == "__main__":
    main()
