#!/usr/bin/env python3
"""Derive the pins of photo saving and of the Korean label fix from the original 6.1.1 clients.

Works like ``audit_phone_subtitles.py`` and shares its options: the default run
compares both checked-in profiles, ``--write`` replaces the rows and regenerates
the native headers and the iOS gateway plan.
"""
from __future__ import annotations

import audit_phone_subtitles as pins

FIREBASE = "Solis.Common.Photo.PhotoImageFirebase"
KIND, TOKEN = "Solis.Common.Utility.SolisFirebaseType", "System.Threading.CancellationToken"
TRANSFORM = "UnityEngine.Transform"
REQUEST = "Octo.Network.BaseDownloadRequest`1"
# New iOS gateways, in the order in which they were appended. Android already
# has the last one among its primary hooks.
HOOKS = ("label_layout", "photo_upload", "photo_download_url", "resource_can_reach")
METHODS = {
    "label_layout": ("Qua.UI.FitToChild", "SetLayout", ("System.Int32",), "void(void*,int32_t,const MethodInfo*)"),
    "label_child_count": (TRANSFORM, "get_childCount", (), "int32_t(void*,const MethodInfo*)"),
    "label_child_at": (TRANSFORM, "GetChild", ("System.Int32",), "void*(void*,int32_t,const MethodInfo*)"),
    "photo_upload": (FIREBASE, "UploadTextureAsync", (KIND, "System.String", "System.Byte[]", TOKEN),
                     "UniTask<bool>(int32_t,void*,void*,void*,const MethodInfo*)"),
    "photo_download_url": (FIREBASE, "GetDownloadUrlAsync", (KIND, "System.String", "System.String"),
                           "UniTask<String>(int32_t,void*,void*,const MethodInfo*)"),
}


def derive(original, platform):
    rows = pins.method_rows(original, platform, METHODS)
    text = original.fields("System.String")
    units = {"string_length_offset": text["_stringLength"]["offset"], "string_utf16_offset": text["_firstChar"]["offset"]}
    child = original.fields("Qua.UI.FitToChild")["_child"]["offset"]
    sections = {
        "korean_labels": {
            "schema": 1, "scope": "Text labels that Qua.UI.FitToChild sizes, only while the Korean fallback font is active",
            "defect": "The original layout moves the first child, which is the hidden TMP mesh of the fallback glyphs",
            "layout_child_offset": child, "hidden_object_flags": 0x34, "hidden_object_name": "TMP UI SubObject [",
            "original_layout_forwarded_once": True, "runtime_verified": False},
        "photo_pictures": {
            "schema": 1, "scope": "Pictures of photos that the player takes, on the local server only",
            "origin": "http://127.0.0.1:8080/client/photo-images/", **units,
            "array_length_offset": 0x18, "array_data_offset": 0x20,
            "finished_bool_task": {"source": 0, "result": 8, "token": 10, "size": 16},
            "finished_string_task": {"source": 0, "result": 8, "token": 16, "size": 24},
            "original_firebase_calls_forwarded": False, "runtime_verified": False}}
    if platform == "ios":
        rows["resource_can_reach"] = pins.shared_method(original, platform, REQUEST, "CanReach",
                                                        "bool(void*,const MethodInfo*)")
        sections["local_resource_reachability"] = {
            "schema": 1, "platform": "iOS", "scope": "Object and picture URLs of the fixed local origin only",
            "origin": "http://127.0.0.1:8080/", "request_url_field": REQUEST + "._url", "request_url_offset": 0x10,
            **units, "maximum_url_units": 199, "original_nonlocal_can_reach_preserved": True,
            "device_offline_play_verified": False}
    return rows, sections


def main(argv=None):
    pins.run(__doc__, derive, argv, hooks=HOOKS, prefixes=("label_", "photo_"))


if __name__ == "__main__":
    main()
