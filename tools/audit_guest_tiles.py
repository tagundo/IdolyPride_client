#!/usr/bin/env python3
"""Derive the iOS pins for the guest tiles from the original 6.1.1 clients.

Works like ``audit_same_idol_pick.py``: Android keeps its pins in ``guest_tiles.hpp``,
and the run proves the entries, the slots of the virtual table and every object offset
of that header in both clients.
"""
from __future__ import annotations

import struct

import audit_phone_subtitles as pins
from audit_same_idol_pick import displacement, header_offsets, header_pins

need = pins.need
HEADER = pins.ROOT / "client-presentation/native/guest_tiles.hpp"
COLLECTION = "Solis.Common.User.UserCharacterCollection"
BASE = "Qua.UserDataManagement.UserDataCollectionBase`2"
TILE = "Solis.OutGame.PhotographyCharacterSelectListCellPresenter"
VOICE = "Solis.OutGame.LivePhotographyScreenPresenter/<>c__DisplayClass18_0"
CHARACTER = "Solis.Common.Proto.Master.Character"
PANORAMA_LIST = "Solis.OutGame.PanoramaCharacterSelectListPresenter"
PANORAMA_TILE = "Solis.OutGame.PanoramaCharacterThumbnailView"
PANORAMA_VOICE = "Solis.OutGame.PanoramaMusicSelectScreenPresenter/<>c__DisplayClass17_0"
HOOKS = ("guest_collection_new", "guest_tile_new", "guest_voice_wait", "guest_panorama_list", "guest_panorama_tile",
         "guest_panorama_voice")
METHODS = {
    "guest_collection_new": (COLLECTION, ".ctor", (), pins.SELF),
    "guest_tile_new": (TILE, "Initialize", (CHARACTER, "System.Boolean", "System.Nullable`1<System.Boolean>"),
                       "void(void*,void*,bool,uint32_t,const MethodInfo*)"),
    "guest_voice_wait": (VOICE, "<OnExecuteConfirmSheetAsync>b__4", (), "bool(void*,const MethodInfo*)"),
    "guest_panorama_list": (PANORAMA_LIST, "ToItemModels", ("System.Collections.Generic.IEnumerable`1<" + CHARACTER + ">",),
                            "void*(void*,void*,const MethodInfo*)"),
    "guest_panorama_tile": (PANORAMA_TILE, "SetData", (CHARACTER, "System.Int32", "System.Boolean"),
                            "void(void*,void*,int32_t,bool,const MethodInfo*)"),
    "guest_panorama_voice": (PANORAMA_VOICE, "<OnExecuteConfirmSheetAsync>b__4", (), "bool(void*,const MethodInfo*)"),
    "guest_user_character": ("Solis.Common.Proto.Transaction.UserCharacter", "get_Character", (),
                             "void*(void*,const MethodInfo*)"),  # Called, not hooked.
}
SLOTS = {"slot_remove": ("Remove", 1), "slot_find": ("FindById", 1), "slot_try_get": ("TryGetValue", 2),
         "slot_exists": ("Exists", 1), "slot_after_update": ("OnAfterUpdate", 0), "slot_after_clear": ("OnAfterClear", 0)}
FIELDS = {"tile_view": (TILE, "_view"), "view_text": ("Solis.OutGame.PhotographyCharacterSelectListCellView", "_disabledText"),
          "character_id": (CHARACTER, "id_"), "character_short_name": (CHARACTER, "firstName_"),
          "closure_voice": (VOICE, "source"),
          "text_length": ("System.String", "_stringLength"), "text_first": ("System.String", "_firstChar"),
          "panorama_text": (PANORAMA_TILE, "_number")}
# OnClickCell finds the owned character through the virtual table: the loads of the code and of its MethodInfo.
FIND = {"android": (0x59A2930, 0x59A2934), "ios": (0x339B490, 0x339B494)}


def slots(original):
    """Number and name of every virtual method that the collection declares."""
    row, found = original.types[original.type_id(BASE)][1], {}
    for index in range(row[9], row[9] + row[16]):
        method = struct.unpack_from("<7I4H", original.m, original.h[12] + index * 36)
        if method[9] != 0xFFFF:
            found.setdefault((original.string(method[0]), method[10]), []).append(method[9])
    return found


def derive(original, platform):
    text = HEADER.read_text()
    offsets = header_offsets(text)
    need(set(offsets) == set(FIELDS) | set(SLOTS) | {"vtable", "vtable_entry", "after_update_size", "array_length", "array_first"}, "header_offset_unproven")
    for name, (owner, field) in FIELDS.items():
        need(original.fields(owner)[field]["offset"] == offsets[name], platform + "_field_offset_differs:" + name)
    need(original.fields(PANORAMA_VOICE)["source"]["offset"] == offsets["closure_voice"], platform + "_voice_differs")
    declared = slots(original)
    same_idol = header_offsets((pins.ROOT / "client-presentation/native/same_idol_pick.hpp").read_text())
    need(all(offsets[name] == same_idol[name] for name in ("array_length", "array_first")), "array_layout_differs")
    for name, key in SLOTS.items():
        need(offsets[name] in declared[key], platform + "_slot_differs:" + name)
    place = offsets["vtable"] + offsets["slot_find"] * offsets["vtable_entry"]
    words = [struct.unpack_from("<I", original.b, original.offset(at))[0] for at in FIND[platform]]
    need([displacement(word) for word in words] == [place, place + 8], platform + "_virtual_table_differs")
    starts = [int(original.method(COLLECTION, name, 0, ())["rva"], 16) for name in ("OnAfterUpdate", ".ctor")]
    need(starts[1] - starts[0] == offsets["after_update_size"], platform + "_update_method_differs")
    if platform == "android":
        found = {name.removeprefix("guest_"): original.method(owner, method, len(types), types)
                 for name, (owner, method, types, _abi) in METHODS.items()}
        need({name: (int(row["rva"], 16), row["prefix"]) for name, row in found.items()} == header_pins(text),
             "android_pins_differ")
        return {}, {}
    return pins.method_rows(original, platform, METHODS), {"guest_tiles": {
        "schema": 1, "scope": "Four guests of the viewing account on the idol tiles of the photography screen",
        "collection": "Methods replaced in the virtual table of UserCharacterCollection only",
        "field_offsets": offsets, "original_calls_forwarded_at_most_once": True, "runtime_verified": False}}


def main(argv=None):
    pins.run(__doc__, derive, argv, hooks=HOOKS, prefixes=("guest_",))


if __name__ == "__main__":
    main()
