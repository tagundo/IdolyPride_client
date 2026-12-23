#!/usr/bin/env python3
"""Derive the phone call subtitle pins from the original 6.1.1 clients.

Reads original metadata/native bytes only. The default run compares every
``phone_*`` row and field offset with both checked-in profiles; ``--write``
replaces them and regenerates the native headers and the iOS gateway plan.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import struct
from zipfile import ZipFile

import audit_mp4_ios_game as ios_game
from audit_mp4_game import OriginalAndroid
from audit_mp4_scene_aliases import generate_android_header

ROOT = Path(__file__).resolve().parents[1]
SECTION = "phone_subtitles"
PRESENTER = "Solis.Common.TelephonePresenter"
STEP = PRESENTER + "/<StartTalkModeAsync>d__20"
VOICE = PRESENTER + "/<>c__DisplayClass20_0"
VIEW, TEXT = "Solis.Common.TelephoneView", "TMPro.TMP_Text"
SELF = "void(void*,const MethodInfo*)"
HOOKS = ("phone_talk_step", "phone_view_frame", "phone_view_finish")
METHODS = {
    "phone_talk_step": (STEP, "MoveNext", (), SELF),
    "phone_view_frame": (VIEW, "PlayBgLayerAnimation", (), SELF),
    "phone_view_finish": (VIEW, "ShowFinishTalkView", (), SELF),
    "phone_sound_get": ("Qua.Sound.GlobalSoundManager", "GetSound", ("System.UInt32",),
                        "void*(uint32_t,const MethodInfo*)"),
    "phone_audio_time": ("UnityEngine.AudioSource", "get_time", (), "float(void*,const MethodInfo*)"),
    "phone_clone": ("UnityEngine.Object", "Instantiate",
                    ("UnityEngine.Object", "UnityEngine.Transform", "System.Boolean"),
                    "void*(void*,void*,bool,const MethodInfo*)"),
    "phone_game_object": ("UnityEngine.Component", "get_gameObject", (), "void*(void*,const MethodInfo*)"),
    "phone_text_set": (TEXT, "set_text", ("System.String",), "void(void*,void*,const MethodInfo*)"),
    "phone_text_alpha": (TEXT, "set_alpha", ("System.Single",), "void(void*,float,const MethodInfo*)"),
    "phone_text_wrap": (TEXT, "set_enableWordWrapping", ("System.Boolean",), "void(void*,bool,const MethodInfo*)"),
    "phone_text_auto_size": (TEXT, "set_enableAutoSizing", ("System.Boolean",),
                             "void(void*,bool,const MethodInfo*)"),
    "phone_text_size_min": (TEXT, "set_fontSizeMin", ("System.Single",), "void(void*,float,const MethodInfo*)"),
    "phone_text_size_max": (TEXT, "set_fontSizeMax", ("System.Single",), "void(void*,float,const MethodInfo*)"),
    "phone_string_replace": ("System.String", "Replace", ("System.String", "System.String"),
                             "void*(void*,void*,void*,const MethodInfo*)"),
}
EXPORTS = {"phone_class_image": ("il2cpp_class_get_image", "const void*(void*)"),
           "phone_class_named": ("il2cpp_class_from_name", "void*(const void*,const char*,const char*)")}
# Offsets inside the objects; the async step is an unboxed value type.
FIELDS = {"step_state": (STEP, "<>1__state", 16), "step_closure": (STEP, "<>8__1", 16),
          "closure_presenter": (VOICE, "<>4__this", 0), "closure_sound": (VOICE, "id", 0),
          "presenter_view": (PRESENTER, "_view", 0), "presenter_clip": (PRESENTER, "_clip", 0),
          "presenter_talking": (PRESENTER, "_isTalking", 0),
          "view_talking_time": (VIEW, "_talkingTime", 0),
          "sound_clip": ("Qua.Sound.Sound", "_clip", 0), "sound_source": ("Qua.Sound.Sound", "_source", 0),
          "user_name": ("Solis.Common.Proto.Transaction.User", "name_", 0)}
# Metadata registration, generic pointer count and generic pointer table.
GENERIC = {"android": (0x96DD758, 251131, 0x94F2F80), "ios": (0x9C1DEB8, 251314, 0x9A33128)}


def need(value, code):
    if not value:
        raise ValueError(code)


def _row(original, method, abi, platform, slot=None, source=None):
    number = (lambda text: text) if platform == "android" else (lambda text: int(text, 16))
    kind = ("typeindex", "type") if platform == "android" else ("metadata_type_index", "type_name")
    raw = struct.unpack_from("<7I4H", original.m, original.h[12] + method["metadata_method_index"] * 36)
    row = {"name": method["type"] + "." + method["name"], "module": method["module"],
           "type_definition_index": original.type_id(method["type"]),
           "metadata_method_index": method["metadata_method_index"], "token_row": method["token_row"],
           "rva": number(method["rva"]), "return_type_index": raw[2],
           "parameters": [{"name": value["name"], kind[0]: value["metadata_type_index"], kind[1]: value["type"]}
                          for value in method["parameters"]],
           "parameter_count": len(method["parameters"]), "method_flags": raw[7], "return_type": method["return"],
           "registration_pointer_slot_rva": number(slot or method["registration_pointer_slot"]),
           "prefix16": method["prefix"], "native_abi": abi}
    if source:
        row["generic_source"] = source
    return row


def shared_method(original, platform, owner, name, abi, signature=(), arity=1):
    """The one shared body of a method of a generic class."""
    tid = original.type_id(owner)
    definition = original.types[tid][1]
    rows = {index: struct.unpack_from("<7I4H", original.m, original.h[12] + index * 36)
            for index in range(definition[9], definition[9] + definition[16])}
    found = [index for index, row in rows.items() if original.string(row[0]) == name and row[10] == len(signature)]
    need(len(found) == 1, "generic_method_ambiguous")
    index, method = found[0], rows[found[0]]
    params = []
    for pi in range(method[4], method[4] + len(signature)):
        key, _, kind = struct.unpack_from("<3I", original.m, original.h[22] + pi * 12)
        params.append({"name": original.string(key), "type": original.type_name(kind), "metadata_type_index": kind})
    need(tuple(p["type"] for p in params) == signature, "generic_signature_differs")
    metadata, count, table = GENERIC[platform]
    registration = [original.qword(metadata + i * 8) for i in range(16)]
    entries = []
    for at in range(registration[4]):
        spec, pointer = struct.unpack_from("<2i", original.b, original.offset(registration[5]) + at * 16)
        declared, context, _ = struct.unpack_from("<3i", original.b, original.offset(registration[9]) + spec * 12)
        if declared != index:
            continue
        need(0 <= pointer < count and 0 <= context < registration[2], "generic_method_index_invalid")
        inst = original.qword(registration[3] + context * 8)
        need(struct.unpack_from("<I", original.b, original.offset(inst))[0] == arity, "generic_arity_differs")
        arguments = original.qword(inst + 8)
        entries.append((spec, pointer, [original.decode(original.qword(arguments + j * 8)) for j in range(arity)]))
    need(len(entries) == 1 and entries[0][2] == ["System.Object"] * arity, "generic_method_body_ambiguous")
    spec, pointer, argument = entries[0]
    slot = table + pointer * 8
    address = original.qword(slot)
    offset = original.offset(address)
    module = next(name for name, first, last in original.images if first <= tid < last)
    return _row(original, {"type": owner, "name": name, "module": module, "metadata_method_index": index,
        "token_row": method[6] & 0xFFFFFF, "rva": hex(address), "parameters": params,
        "return": original.type_name(method[2]), "prefix": original.b[offset:offset + 16].hex()},
        abi, platform, slot=hex(slot), source={
            "metadata_registration": hex(metadata), "method_spec_index": spec, "generic_arguments": argument,
            "method_pointer_index": pointer, "pointer_table": hex(table), "pointer_slot": hex(slot)})


def _android_exports(original):
    native = original.b
    start = struct.unpack_from("<Q", native, 40)[0]
    size, count = struct.unpack_from("<HH", native, 58)
    sections = [struct.unpack_from("<II4QII2Q", native, start + i * size) for i in range(count)]
    found = {}
    for section in sections:
        if section[1] != 11:
            continue
        strings = sections[section[6]][4]
        for at in range(section[4], section[4] + section[5], section[9]):
            name, _, _, _, address, length = struct.unpack_from("<IBBHQQ", native, at)
            text = native[strings + name:native.index(0, strings + name)].decode()
            if text in {value[0] for value in EXPORTS.values()}:
                need(text not in found, "native_export_ambiguous")
                found[text] = address, length
    rows = {}
    for alias, (name, abi) in EXPORTS.items():
        address, length = found[name]
        offset = original.offset(address)
        rows[alias] = {"name": name, "rva": hex(address), "prefix16": native[offset:offset + 16].hex(),
                       "elf_symbol_size": length, "source": "ELF dynamic symbol", "native_abi": abi}
    return rows


def _ios_exports(original):
    previous = ios_game.EXPORT_ABI
    ios_game.EXPORT_ABI = dict(EXPORTS.values())
    try:
        found = original.export_bindings()
    finally:
        ios_game.EXPORT_ABI = previous
    return {alias: {"name": name, "rva": int(found[name]["rva"], 16), "is_export": True,
                    "export_trie_and_symtab_agree": True, "native_ABI": abi,
                    "prefix16": found[name]["prefix"], "mode": "CALL"}
            for alias, (name, abi) in EXPORTS.items()}


def method_rows(original, platform, methods):
    return {alias: _row(original, original.method(owner, name, len(types), types), abi, platform)
            for alias, (owner, name, types, abi) in methods.items()}


def derive(original, platform):
    rows = method_rows(original, platform, METHODS)
    # Behind UserDataManagerBase<UserDataManager>.User. The bridge asks the runtime for the closed
    # MethodInfo and requires that it points to exactly this body before it calls it.
    rows["phone_user_get"] = shared_method(original, platform, "Solis.Common.User.UserDataManagerBase`1", "get_User",
                                           "void*(const MethodInfo*)")
    rows.update(_android_exports(original) if platform == "android" else _ios_exports(original))
    offsets = {name: original.fields(owner)[field]["offset"] - boxed
               for name, (owner, field, boxed) in FIELDS.items()}
    return rows, {SECTION: {
        "schema": 1, "scope": "Original phone call screen only; incoming calls and history replay share it",
        "position": "AudioSource.time of the voice that the call screen started",
        "label": "Copy of the original call timer under the same parent; hidden outside a call",
        "original_calls_forwarded_once": True, "field_offsets": offsets, "runtime_verified": False}}


def _write(platform, rows, sections, hooks):
    path = ROOT / "client-presentation" / ("native" if platform == "android" else "ios") / "profile.json"
    profile = json.loads(path.read_text())
    profile["aliases"] |= rows
    profile |= sections
    if platform == "ios":  # A gateway keeps its address for ever, so new ones only follow.
        names = profile["hook_names"]
        names += [name for name in hooks if name not in names]
        profile["gateway_region"]["bytes"], profile["slot_region"]["bytes"] = 32 * len(names), 8 * len(names)
    path.write_text(json.dumps(profile, indent=2) + "\n")
    return profile


def write(derived, hooks=HOOKS):
    folder = ROOT / "client-presentation/native"
    present = json.loads((folder / "profile.json").read_text())["aliases"]
    header = folder / "profile.hpp"
    text = header.read_text()
    for alias, row in derived["android"][0].items():
        if present.get(alias) != row:
            text = generate_android_header(text, row, alias)
    header.write_text(text)
    _write("android", *derived["android"], hooks)
    profile = _write("ios", *derived["ios"], hooks)
    folder = ROOT / "client-presentation/ios"
    module_path = ROOT / "src/idoly_local/ios_presentation.py"
    source = module_path.read_text()
    digest = hashlib.sha256((folder / "profile.json").read_bytes()).hexdigest()
    for name, value in (("PROFILE_SHA256", f'"{digest}"'), ("PROFILE_ENTRY_COUNT", len(profile["aliases"])),
                        ("PROFILE_HOOK_COUNT", len(profile["hook_names"]))):
        source = re.sub(rf"(?m)^{name} = .*$", f"{name} = {value}", source)
    module_path.write_text(source)
    spec = importlib.util.spec_from_file_location("rewritten_ios_presentation", module_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    plan = module.make_plan()
    (folder / "hook-plan.json").write_text(json.dumps(plan, indent=2) + "\n")
    (folder / "ios_profile.hpp").write_bytes(module.render_header(plan))


def check(derived, prefixes=("phone_",)):
    for platform, (rows, sections) in derived.items():
        path = ROOT / "client-presentation" / ("native" if platform == "android" else "ios") / "profile.json"
        profile = json.loads(path.read_text())
        actual = {name: row for name, row in profile["aliases"].items() if name.startswith(prefixes) or name in rows}
        need(actual == rows and all(profile.get(name) == value for name, value in sections.items()),
             platform + "_profile_differs")


def run(description, derive, argv=None, *, hooks=HOOKS, prefixes=("phone_",)):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--android-metadata", type=Path, required=True)
    parser.add_argument("--android-native", type=Path, required=True)
    parser.add_argument("--ipa", type=Path, required=True)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args(argv)
    with ZipFile(args.ipa) as archive:
        app = "Payload/IDOLY PRIDE.app/"
        ios = ios_game.Original(archive.read(app + "Data/Managed/Metadata/global-metadata.dat"),
                                archive.read(app + "Frameworks/UnityFramework.framework/UnityFramework"))
    android = OriginalAndroid(args.android_metadata.read_bytes(), args.android_native.read_bytes())
    derived = {"android": derive(android, "android"), "ios": derive(ios, "ios")}
    if args.write:
        write(derived, hooks)
    check(derived, prefixes)
    print("Pins:", len(derived["android"][0]), "Android and", len(derived["ios"][0]), "iOS rows")


def main(argv=None):
    run(__doc__, derive, argv)


if __name__ == "__main__":
    main()
