#!/usr/bin/env python3
"""Derive the iOS pins for picking one idol several times in 360 LIVE from the original 6.1.1 clients.

Works like ``audit_same_idol_pick.py``: Android keeps its pins in ``panorama_pick.hpp``, and the
run proves the entries and every object offset of that header in both clients.
"""
from __future__ import annotations

import struct

import audit_phone_subtitles as pins
from audit_same_idol_pick import displacement, header_offsets, header_pins

need = pins.need
HEADER = pins.ROOT / "client-presentation/native/panorama_pick.hpp"
LIST = "Solis.OutGame.PanoramaCharacterSelectListPresenter"
ITEM = "Solis.OutGame.PanoramaCharacterSelectListItemModel"
TILE = ITEM + "/PanoramaCharacter"
SHEET = "Solis.OutGame.PanoramaCharacterSelectSheetPresenter"
FIGURES = "Solis.OutGame.PhotographySelectedCharacterListPresenter"
CONFIRM = "Solis.OutGame.PanoramaMusicSelectScreenPresenter/<>c__DisplayClass17_0"
ACTOR = "Solis.Common.Data.ActorCostume"
USER = "Solis.Common.Proto.Transaction.UserCharacter"
CHARACTER = "Solis.Common.Proto.Master.Character"
METHODS = {
    # The iOS compiler merged InitializeWithDataAsync and the sheet's own SetSDCharacterAsync into
    # their callers, so the sheet is met where it receives its lists, which both clients call.
    "panorama_open": (SHEET, "InitializeCharacterList", ("Solis.OutGame.PhotographySelectDataPresenter",),
                      "void(void*,void*,const MethodInfo*)"),
    "panorama_click": (LIST, "OnClickCell", (".PanoramaCharacter",), "void(void*,void*,const MethodInfo*)"),
    "panorama_reset": (LIST, "ResetCell", ("System.Int32",), "void(void*,int32_t,const MethodInfo*)"),
    "panorama_reset_all": (LIST, "ResetCells", (), pins.SELF),
    "panorama_figure": (FIGURES, "SetSDCharacterAsync",
                        ("System.Int32", USER, ACTOR, "System.Threading.CancellationToken", "System.Boolean"),
                        "UniTask(void*,int32_t,void*,void*,void*,bool,const MethodInfo*)"),
    "panorama_row": (SHEET, "<SetupCostumeSheet>b__32_2", (".<>f__AnonymousType1`2<" + USER + ",System.Int32>",),
                     "ActorPair(void*,void*,const MethodInfo*)"),
    "panorama_change": (SHEET, "<OnOpenCostumeChangeSheet>b__31_2", (CHARACTER, ACTOR),
                        "void(void*,void*,void*,const MethodInfo*)"),
    "panorama_actor": (CONFIRM, "<OnExecuteConfirmSheetAsync>b__0", (USER,), "void*(void*,void*,const MethodInfo*)"),
}
HOOKS = tuple(METHODS)
ANDROID = {"sheet_open": "panorama_open", "tile_click": "panorama_click", "place_reset": "panorama_reset",
           "all_reset": "panorama_reset_all", "figure": "panorama_figure", "row": "panorama_row",
           "change": "panorama_change", "actor": "panorama_actor"}
FIELDS = {
    "sheet_figures": (SHEET, "_selectedListPresenter"), "sheet_list": (SHEET, "_characterListPresenter"),
    "list_cast": (LIST, "_selectedCharacters"), "list_places": (LIST, "_requiredSelectedCharacterCount"),
    "tile_index": (TILE, "<SelectedIndex>k__BackingField"), "tile_character": (TILE, "<Character>k__BackingField"),
}
# The instruction of ResetCell or OnClickCell that uses each remaining offset, in both clients.
CODE = {
    "list_pages": (0x591A714, 0x33082A4), "page_model": (0x591A774, 0x330830C), "model_item": (0x591A77C, 0x3308314),
    "item_tiles": (0x591A784, 0x330831C), "list_draw": (0x591A800, 0x3308384), "list_draw_method": (0x591A804, 0x3308388),
}


def derive(original, platform):
    text = HEADER.read_text()
    offsets = header_offsets(text)
    need(set(offsets) == set(FIELDS) | set(CODE), "header_offset_unproven")
    for name, (owner, field) in FIELDS.items():
        need(original.fields(owner)[field]["offset"] == offsets[name], platform + "_field_offset_differs:" + name)
    for name, places in CODE.items():
        word = struct.unpack_from("<I", original.b, original.offset(places[platform == "ios"]))[0]
        need(displacement(word) == offsets[name], platform + "_code_offset_differs:" + name)
    if platform == "android":
        found = {name: original.method(*METHODS[alias][:2], len(METHODS[alias][2]), METHODS[alias][2])
                 for name, alias in ANDROID.items()}
        need({name: (int(row["rva"], 16), row["prefix"]) for name, row in found.items()} == header_pins(text),
             "android_pins_differ")
        return {}, {}
    return pins.method_rows(original, platform, METHODS), {"panorama_pick": {
        "schema": 1, "scope": "Sheet that picks the performers and outfits of a 360 LIVE, only while the server allows it",
        "field_offsets": offsets, "original_calls_forwarded_at_most_once": True, "runtime_verified": False}}


def main(argv=None):
    pins.run(__doc__, derive, argv, hooks=HOOKS, prefixes=("panorama_",))


if __name__ == "__main__":
    main()
