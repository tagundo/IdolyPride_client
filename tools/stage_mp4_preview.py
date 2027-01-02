#!/usr/bin/env python3
"""Verify current-run MP4 candidates and stage a new draft; never publish.

Artifact IDs/digests come only from this workflow's successful producer jobs.
Drafts are found by bounded release enumeration and assets uploaded by checked
release ID, never by a tag lookup or an external upload URL.
"""
from __future__ import annotations
import argparse
from dataclasses import dataclass
import hashlib
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import plistlib
import re
import stat
import subprocess
import sys
import threading
import time
from urllib.parse import quote
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
REPO = "tagundo/IdolyPride_client"
WORKFLOW = ".github/workflows/build-mp4-preview.yml"
CODEC_WORKFLOW = ".github/workflows/verify-mp4-codecs.yml"
BRANCH = "refs/heads/feat/ios-unified-server"
VERSION = "2027.01.02.3"
BUILD = "{}.{}{}.{}".format(*VERSION.split("."))  # Apple names a build by the day: 2026.12.29.1 is 2026.1229.1, as ios-unified/delivery.py writes it.
APK = "IdolyPride-Unified-" + VERSION + "-prototype.apk"
APK_REPORT = APK.removesuffix(".apk") + ".provenance.json"
VERIFICATION = "MP4-PREVIEW-VERIFICATION.json"
ANDROID_VERIFICATION = "ANDROID-MP4-PREVIEW-VERIFICATION.json"
MIB = 1024 * 1024
MAX_FILE = 768 * MIB
CODEC_WAIT = 2400
GUIDE = "docs/restoration-round-3.md"  # The newest guide for owners; it links the older one.
MP4_NATIVE = {"client-presentation/native/" + name for name in (
    "mp4_encoder_api.h", "mp4_android_encoder.hpp", "mp4_game_adapter.hpp", "mp4_game_bindings.hpp", "mp4_runtime.hpp",
    "mp4_session_api.h", "mp4_queue.hpp", "mp4_queue_runtime.hpp", "mp4_queue_cleanup.hpp", "mp4_selection_capture.hpp",
    "mp4_replay.hpp", "mp4_replay_profile.hpp", "mp4_replay_factories.hpp", "mp4_output_policy.hpp",
    "mp4_controller_profile.hpp", "mp4_type_descriptor.hpp",
    "mp4_engine_clock.hpp", "mp4_playback_state.hpp", "mp4_stage_state.hpp",
    "mp4_actor_state.hpp", "mp4_actor_state_profile.hpp",
    "mp4_photography_replay_factory.hpp", "mp4_photography_replay_profile.hpp", "mp4_panorama.hpp",
    "mp4_camera_owner.hpp", "mp4_timeline_camera.hpp", "mp4_timeline_audio.hpp",
    "shared_cache_core.hpp", "shared_cache_hooks.hpp")}
# Android's actual builder hashes JSON generator evidence; Darwin's compiled
# source receipt includes headers only. Keep these profile pins out of MP4_NATIVE.
MP4_ANDROID_PROFILES = {"client-presentation/native/" + name for name in (
    "mp4_photography_replay_android_profile.json", "mp4_photography_replay_ios_profile.json", "mp4_camera_owner_profile.json",
    "mp4_engine_clock_profile.json", "mp4_playback_state_profile.json", "mp4_actor_state_profile.json")}
MP4_IOS_HOST = {
    "IdolyMP4UI.h", "IdolyMP4UI.m", "IdolyMVEncoder.mm", "IdolyEmbeddedServer.m", "IdolySettings.m",
    "MP4LifecyclePolicy.h", "MP4FinalizationPolicy.h", "IdolyMP4Library.m", "IdolyMP4Library.h",
    "IdolyMP4Files.m", "IdolyMP4Files.h",
    "MP4CompletedFilePolicy.h", "../../client-presentation/native/mp4_encoder_api.h"}
MP4_JAVA = {"android-server/app/src/main/java/game/qualiarts/idolypride/localserver/UnifiedMP4Export.java",
            "android-server/app/src/main/java/game/qualiarts/idolypride/localserver/MainActivity.java",
            "android-server/app/src/main/java/game/qualiarts/idolypride/localserver/ServerService.java",
            "android-server/app/src/main/java/game/qualiarts/idolypride/localserver/PreviousProcessExits.java",
            "android-server/app/src/main/java/game/qualiarts/idolypride/localserver/UnifiedMP4Background.java",
            "android-server/app/src/main/java/game/qualiarts/idolypride/localserver/UnifiedMP4Service.java",
            "android-server/app/src/main/java/game/qualiarts/idolypride/localserver/Mp4QueueUiState.java",
            "android-server/app/src/main/java/game/qualiarts/idolypride/localserver/Mp4TitleCatalog.java",
            "android-server/app/src/main/java/game/qualiarts/idolypride/localserver/Mp4OutputNames.java",
            "android-server/app/src/main/java/game/qualiarts/idolypride/localserver/UnifiedMP4Gallery.java",
            "android-server/app/src/main/java/game/qualiarts/idolypride/localserver/Mp4ExportSettings.java",
            "android-server/app/src/main/python/android_server_runtime.py",
            "src/idoly_local/mp4_audio_broker.py", "src/idoly_local/mp4_audio_bundle.py", "src/idoly_local/mp4_export_library.py", "src/idoly_local/mp4_titles.py",
            "tools/refresh_korean_translation_bundle.py", "data/latest-korean-translations-pin.json",
            "tools/korean_server_data_pin.py", "data/korean-master-data-pin.json"}


def update_notes(source):
    """What an owner must read before installing; the guide has the details."""
    return ("**업데이트 전에 지금 쓰는 앱에서 계정 ZIP을 내보내세요.** 일반 계정과 감상 계정을 각각 저장합니다. "
            "앱을 삭제하지 말고 위에 덮어 설치하세요.\n\n"
            "**새로 생긴 것:**\n\n"
            "- **얼굴 편집** (의상 모드): 얼굴의 색과 그림을 바꾸고 홍조를 넣습니다. 감상 모드에서는 새 얼굴로 추가할 수도 있습니다. 게임에서 얼굴은 머리에 딸려 있어, 그 얼굴을 단 머리가 목록에 하나 더 생깁니다. 3D 보기에서 표정과 시선을 미리 봅니다.\n"
            "- **칠하기, 모양 다듬기, 외곽선 두께** (의상 모드): 모델 위에 바로 칠하고, 옷을 끌거나 부풀리거나 매끈하게 하고, 외곽선을 굵거나 가늘게 합니다. 몸을 키워 파묻힌 리본과 단추는 밖으로 꺼낼 수 있습니다.\n"
            "- **그림 여러 장과 해상도** (의상 모드): 그림을 ZIP 하나로 꺼내고 이름으로 맞춰 넣습니다. 최대 4096까지 올립니다.\n"
            "- **영상 이어 붙이기**: 보관된 MP4를 고른 순서대로 하나로 잇습니다. 다시 인코딩하지 않아 화질이 그대로입니다.\n"
            "- **보이는 범위**: 라이브와 MV에서 무대가 보이는 크기를 30%에서 300%까지 고릅니다. 360° LIVE와 MP4에도 적용됩니다. "
            "가상 기기에서 작은 크기로 만든 시험 영상에는 단색 사각형이 잠깐씩 나오는 장면이 있었고, 넓게 볼 때 더 잦았습니다. 실제 기기에서도 보이면 알려 주세요.\n"
            "- **계정 도우미**: 일반 계정의 선물함으로 다이아, 코인, 아이템을 보내고, 스토리, 메시지, 미션 같은 일부만 처음으로 되돌립니다.\n"
            "- **글자 크기**: 서버 메뉴와 의상 편집기의 글자를 키우거나 줄입니다.\n"
            "- **쓰지 않을 때 서버 자동 종료** (Android): 게임으로 돌아가면 다시 시작합니다. 처음에는 꺼져 있습니다.\n"
            "- **NAS에서 서버 실행**: 도커로 서버를 켜서 컴퓨터의 브라우저로 편집기와 계정을 쓰고, 여러 기기가 같은 계정으로 게임합니다. 쓰는 동안 MP4 내보내기는 할 수 없습니다. "
            "[NAS 안내](https://github.com/" + REPO + "/blob/" + source + "/docs/nas-server.md)\n\n"
            "이전 버전으로 되돌리면 메모가 256KB를 넘는 모드(모양을 많이 다듬은 것)와 새 얼굴을 추가한 모드, 하던 얼굴 편집은 그 앱의 목록에 나오지 않습니다. 지워지지는 않으며 다시 올리면 돌아옵니다. "
            "보이는 범위를 바꿔 두었다면 그 앱은 재생 설정을 기본값으로 씁니다.\n\n"
            "외곽선, 다듬은 옷, 홍조와 해상도를 올린 그림은 가상 Android 기기의 게임에서 나오는 것을 확인했고, 나머지 편집기와 서버 기능은 브라우저와 시험 프로그램으로 확인했습니다. 게임을 NAS에 연결하는 것과 자동 종료, 그리고 실제 휴대폰과 iPhone, iPad, Mac에서는 아직 확인하지 않았습니다.\n\n"
            "**2027.01.02.2부터 있는 것:**\n\n"
            "- **편집 이어하기** (의상 모드): 저장하기 전에 앱이 닫혀도 편집기 첫 화면의 하던 편집에서 이어서 합니다. 넣은 그림과 되돌리기 기록도 돌아옵니다.\n"
            "- **라이브 춤** (의상 모드): 편집기의 3D 보기에서 게임 곡의 춤을 춥니다. 곡과 자리를 고르고 원하는 순간으로 옮길 수 있습니다.\n"
            "- **뚫림 검사** (의상 모드): 춤을 추게 해서 살이나 안쪽 옷이 겉으로 나온 곳을 찾고, 그 자리의 옷을 넓혀 고칩니다. 몸은 바꾸지 않습니다. "
            "편집으로 새로 생긴 곳과 원래 의상에도 있는 곳을 나눠 보여 줍니다. 12mm보다 많이 나온 곳은 고치지 못하고, 얕은 곳도 일부 남을 수 있습니다.\n"
            "- **MP4 저장 폴더 고르기**: 완성된 영상을 원하는 폴더에 자동 저장합니다. iPhone, iPad, Mac에서는 사진 앱에도 저장할 수 있습니다.\n\n"
            "뚫림을 고친 모드를 이전 버전에서 다시 저장하면 넓힌 옷이 원래대로 돌아갑니다. 브라우저와 시험 프로그램으로 확인했고, 실제 휴대폰과 iPhone, iPad, Mac에서는 아직 확인하지 않았습니다.\n\n"
            "**2027.01.02.1에서 고친 것:** 60fps보다 빠르게 볼 때 리본, 치마, 머리카락과 몸의 흔들림이 빨라지던 문제입니다. 120fps에서는 두 배, 90fps에서는 1.5배였습니다.\n\n"
            "- 게임 화면과 120fps로 내보내는 MP4 모두 60fps와 같은 빠르기로 흔들립니다. 60fps 이하는 전과 같습니다.\n"
            "- 이전 버전에서 120fps로 만든 영상은 다시 내보내야 바뀝니다.\n\n"
            "원본 Android의 흔들림 계산을 에뮬레이터에서 60fps와 비교해 확인했고, 실제 기기의 게임 화면에서는 아직 확인하지 않았습니다.\n\n"
            "**2027.01.01.1에서 고친 것 (의상 모드에서 다른 아이돌의 옷 입히기):**\n\n"
            "- 체형 차이가 가장 큰 아이돌 사이에서 가슴 일부가 안으로 꺼지던 문제입니다.\n"
            "- 어떤 의상에서 손가락의 점이 튀어나오던 문제입니다.\n"
            "- 이름은 같아도 아이돌마다 재단이 조금 다른 의상이 접히거나 늘어나던 문제입니다.\n"
            "- 입는 아이돌에게 없는 의상은 소매가 공식 의상처럼 원래 굵기를 지킵니다.\n\n"
            "이미 만든 모드는 편집기에서 열어 다시 저장해야 바뀝니다. 3D 파일을 넣어 만든 모드는 그대로입니다. 공식 의상 파일과 숫자로 비교해 확인했고, 게임 화면에서는 아직 확인하지 않았습니다.\n\n"
            "**2026.12.30.1에서 고친 것:** 다른 아이돌에게 옮긴 옷에서 가슴 주변의 면이 사라지던 문제입니다. 트레이닝 수영복에서 가장 잘 보였습니다.\n\n"
            "**2026.12.29.2에서 고친 것:** Mac에서 의상 편집기와 서버 메뉴를 마우스로 끌면 글자가 선택되고 끌려 나오던 문제입니다.\n\n"
            "**2026.12.29.1부터 있는 것 (의상 모드):** 고친 옷을 원래 옷과 바꾸지 않고 새 의상으로 추가할 수 있습니다(감상 모드). "
            "모드를 다른 아이돌에게 복제하거나, 같은 색을 다른 의상에 넣거나, 여러 개를 골라 켜고 끄고 지우고 ZIP으로 백업할 수 있습니다. "
            "머리, 손, 발 같은 부위의 크기를 바꾸고, 가슴을 좌우 따로 조절하거나 자연스러운 비율로 맞출 수 있습니다.\n\n"
            "**2026.12.28.3에서 고친 것 (iPhone, iPad, Mac):**\n\n"
            "- 의상 모드에서 **3D 파일 넣기**, **PNG 넣기**, **모드 ZIP 가져오기**로 파일을 골라도 아무 일이 없던 문제입니다.\n"
            "- MV 바로 내보내기가 끝난 화면에 **닫기**가 없어서 앱을 끄지 않으면 나갈 수 없었습니다. 이제 저장·공유 옆에 있습니다.\n\n"
            "**2026.12.28.1부터 있는 것:** MV에서 관객의 환호와 박수를 뺄 수 있습니다. 서버 메뉴의 그래픽에 있고, 둘 다 처음에는 꺼져 있습니다. 일반 3D MV와 360° LIVE에서 노래는 그대로 둡니다.\n\n"
            "- **MP4에 관객 소리 넣지 않기** (MV 내보내기): 목록에 추가할 때 고른 값으로 내보냅니다. 이렇게 추가한 작업이 목록에 있으면 이전 버전은 그 목록을 읽지 못하니, 되돌리려면 먼저 그 작업을 지우세요.\n"
            "- **MV를 볼 때 관객 소리 끄기** (MV 재생): 보고 있는 MV에도 바로 적용됩니다.\n\n"
            "Android 서버 메뉴에서는 MV 내보내기가 따로 된 칸으로 나왔습니다.\n\n"
            "**2026.12.28.1에서 고친 것:** 작은 무대용 환호나 박수가 든 3D MV는 MP4로 내보내지 못했습니다. Android 15부터 앱 제목이 화면 맨 위의 시계와 겹치던 문제도 고쳤습니다.\n\n"
            "**2026.12.28.1에서 고친 것 (iPhone, iPad, Mac의 MP4 내보내기):** 모든 3D MV가 `fresh_prewarm_render_timeout`으로 실패하던 문제입니다. 360° LIVE는 내보낼 대상으로 알아보지도 못했습니다. "
            "Mac에서 3600×2160 60fps로 한 곡이 끝까지 만들어지는 것을 확인했습니다. iPhone과 iPad, 그리고 360° LIVE는 아직 확인하지 않았습니다. 실패하면 진단 파일을 보내 주세요.\n\n"
            "**2026.12.27.5에서 고친 것:** 의상 모드의 메시 삭제가 이제 고른 면을 예외 없이 지웁니다. 리본이 지워지지 않거나 옷이 조각나 남던 문제, "
            "다른 의상의 부분을 붙여 의상을 조합할 수 없던 문제가 없어졌습니다. 예전 버전에서 남은 조각도 골라서 지우면 그대로 지워집니다.\n\n"
            "**2026.12.27.5에서 고친 것 (MP4 내보내기):** 3D MV를 내보내면 리본, 치마, 머리카락, 소매, 가슴이 흔들리지 않고 굳어 있던 문제를 고쳤습니다. 의상이나 모드와 관계없이 모든 3D MV에서 그랬습니다. "
            "예전 버전으로 만든 영상은 다시 내보내야 흔들립니다.\n\n"
            "**2026.12.27.5부터 있는 것:** 의상 편집기의 길이·흔들림에 가슴·엉덩이·팔다리 살의 흔들림, 몸의 충돌 공, 치마 가닥 연결, 후리소데 소매가 생겼습니다. "
            "살의 흔들림은 줄이거나 끌 수 있고, 다른 공식 의상의 흔들림을 가져올 수 있습니다.\n\n"
            "**2026.12.27.4부터 있는 것:** 새로워진 MP4 내보내기입니다. 특히 4K처럼 큰 영상을 위해 고쳤습니다.\n\n"
            "- GPU가 그림을 넘기는 동안 게임이 다음 장면을 계산하고, 인코더가 그 그림을 복사 없이 바로 읽습니다. 8K는 예전 방식 그대로입니다.\n"
            "- 내보낼 때마다 처음 여덟 장을 예전 방식과 비교해 모든 픽셀이 같을 때만 새 방식을 씁니다. 기기가 지원하지 않으면 예전 방식으로 내보냅니다.\n"
            "- 120Hz iPhone에서 게임이 60Hz로 묶이던 설정을 풀었습니다. 화면 주사율이 내보내기 속도의 상한이라 60Hz에서는 곡 길이보다 빨리 끝날 수 없습니다.\n"
            "- 진단 파일에 내보내기의 시간이 어디에 쓰였는지 남습니다.\n\n"
            "실제 휴대폰과 iPhone, iPad, Mac에서 얼마나 빨라지는지는 아직 재지 않았습니다. 내보내기가 느리면 한 곡을 내보낸 뒤 진단 파일을 보내 주세요.\n\n"
            "**2026.12.27.3부터 있는 것:** 앱을 켜고 3분이 지난 뒤 게임을 시작해도 MP4 내보내기, 그래픽 설정, 같은 아이돌 여러 번 세우기가 켜집니다. 의상 모드에서는 "
            "앱을 끄지 않고 켜고 끄기, 메시 삭제와 칠해진 그림자 없애기, 다른 의상의 부분 붙이기, 공식 의상에서 잰 치수, 늘어난 길이와 흔들림 항목을 쓸 수 있습니다. "
            "쓰는 방법과 한계는 [의상 모드 안내](https://github.com/" + REPO + "/blob/" + source + "/docs/mods.md)에 있습니다. "
            "**2026.12.27.2 이하로 되돌리려면 먼저 모드를 모두 끄고 게임을 한 번 실행하세요.** 그러지 않으면 고친 의상이 남을 수 있습니다. 2026.12.27.3부터 만든 모드는 그 전 버전에서 고치지 마세요. 붙인 부분이나 그림자 설정이 빠집니다.\n\n"
            "**2026.12.27.2부터 있는 것:** 앱 안의 의상 모드 편집기입니다. 서버 메뉴의 콘텐츠 → 의상 모드에서 열고, 색과 그림을 바꾸고, 다른 아이돌의 옷을 입히고, GLB와 FBX로 꺼내고 넣고, ZIP으로 주고받습니다.\n\n"
            "**2026.12.27.1부터 있는 것:** 360° LIVE를 MP4로 내보냅니다. 보고 있는 카메라(AUTO, 드론 뷰, 스테이지, 전용, 관객)로 곡 전체를 찍은 평면 영상이고, 360도 영상 파일은 아닙니다. "
            "전용 카메라는 맨 처음 0.2초쯤 아이돌에게 따라붙는 모습이 들어갑니다. 가상 Android 기기에서 AUTO와 관객 카메라로 한 곡을 끝까지 만들어 확인했고, 나머지 세 카메라는 앞부분을 확인했습니다. "
            "실제 휴대폰과 iPhone, iPad, Mac에서는 아직 확인하지 않았습니다. "
            "목록에 360° LIVE가 있으면 이전 버전은 그 목록을 읽지 못하니, 되돌리려면 먼저 그 작업을 지우세요.\n\n"
            "**2026.12.26.1에서 고친 것 (MP4 내보내기):** 소리가 화면보다 조금 먼저 끝나는 곡(Fight oh! MIRAI oh!, The Last Chance, Daydream café, 天使と悪魔)은 시작하지 못했습니다.\n\n"
            "**2026.12.25.2에서 고친 것 (iPhone, iPad, Mac의 MP4 내보내기):** 모든 곡이 `fresh_qos_configuration_unavailable`로 실패하던 문제입니다. "
            "애플 기기에서 끝까지 만들어지는 것은 2026.12.28.1부터입니다.\n\n"
            "**2026.12.26.1부터 있는 것 (MP4 내보내기):**\n\n"
            "- 완성된 영상을 자동으로 저장합니다. Android는 갤러리의 Movies/IdolyPride, iPhone과 iPad와 Mac은 파일 앱의 이 앱 폴더 안 MP4입니다. "
            "서버 메뉴의 MP4 설정에서 끌 수 있습니다. 앱 안의 원본은 지울 때까지 남으므로 Android에서는 저장 공간을 두 배로 씁니다.\n"
            "- 파일 이름에 곡 제목이 들어갑니다. 만드는 동안 곡 제목과 남은 시간이 나옵니다.\n"
            "- 작업 목록에 24개까지 담습니다. 이전 버전으로 되돌리려면 먼저 8개 이하로 줄이세요. 그 앱은 더 긴 목록을 읽지 못합니다.\n"
            "- 영상 한 장에 드는 게임 루프를 줄였습니다. 가상 기기에서는 거의 빨라지지 않았고, 실제 기기에서는 재 보지 않았습니다.\n\n"
            "**2026.12.25.2부터 있는 것:** 2026년 12월 24일에 나온 5.5주년 신곡 세 곡입니다. 星降る軌跡(호시미 프로덕션), Let’s shoot for the stars!(달의 템페스트), "
            "出会えた奇跡が(서니 피스). 감상 계정의 라이브 촬영 목록에서 영상 MV로 봅니다. 공식 영상은 그룹 그림 한 장에 노래가 나오는 것입니다. 원본에 3D 라이브가 없는 곡이라 출연자를 고르거나 MP4로 내보낼 수는 없습니다. "
            "星降る軌跡은 \"무대곡에 맞추기\"를 끄고 고르세요. 여러 그룹이 부르는 곡이라 공식 자료에 원래 멤버가 없습니다. 영상은 처음 볼 때 받으며, 제목은 번역이 나올 때까지 일본어입니다. 일반 계정에서는 메인 지역 7을 끝내면 열립니다.\n\n"
            "**2026.12.24.2에서 고친 것:**\n\n"
            "- MP4에 무대 스크린 영상이 가끔 빠지던 문제: 재생기가 첫 장면으로 돌아가지 못하면 스크린을 통째로 뺐습니다. 이제 가까운 장면에서 시작해 이어 갑니다. "
            "이런 곡은 내보내기가 전보다 오래 걸릴 수 있습니다. 재생기가 답하지 않으면 전처럼 스크린만 빼고 계속합니다.\n\n"
            "**2026.12.24.2부터 있는 것:** 360° LIVE에서도 같은 사람을 여러 자리에 세우고 자리마다 다른 옷을 입힐 수 있습니다.\n\n"
            "**2026.12.23.3에서 고친 것 (MP4 내보내기):**\n\n"
            "- iPhone, iPad, Mac의 `fresh_actor_collect_late_route_unrecognized`: IPA에서 캐릭터를 인정하지 않아 모든 곡이 실패하던 문제입니다.\n"
            "- iPhone, iPad, Mac의 보관된 영상 목록이 늘 \"영상 목록을 불러오지 못했습니다\"로 나오던 문제도 고쳤습니다.\n"
            "- `fresh_scene_admission_timeout`: 화면 회전 대기를 켜 두어도(기본값) 내보내기가 시작됩니다.\n"
            "- `fresh_video_nonidentity_timing_unsupported`: 무대 영상이 노래보다 한두 프레임 먼저 끝나는 곡(サヨナラから始まる物語 등)도 내보냅니다.\n"
            "- 내보내는 동안 화면을 가로로 고정합니다. 기기를 돌려도, 게임이 장면을 다시 열어도 돌아가지 않습니다.\n\n"
            "그래도 영상을 기록하는 동안에는 폴더블을 접거나 펴지 말고 화면 분할도 바꾸지 마세요. 화면 크기가 바뀌면 내보내기가 취소됩니다.\n\n"
            "**2026.12.23.3부터 있는 것:** 일반 계정에 VENUS 타워와 배틀, 하이스코어 라이브, 매니저 연수, 이미지 트레이닝, 스케줄, 유니온과 사무소, "
            "외출, 포토 관리, 굿즈 케이스가 생겼습니다. 감상 계정의 3D MV에서는 사토미, 레몬, 라임, 코헤이를 아이돌처럼 고르고, 같은 아이돌을 여러 자리에 세우고 자리마다 다른 옷을 "
            "입힐 수 있습니다. 쓰는 방법은 [게스트 출연 안내](https://github.com/" + REPO + "/blob/" + source
            + "/docs/guest-performers.md)에 있습니다. IPA에서 3D MV를 열어도 MP4 내보내기가 준비되지 않던 문제를 고쳤습니다(기기에서는 아직 확인하지 않았습니다). 2026.12.23.2에서 아이돌에게 입혀 둔 네 사람의 의상과 메인 아이돌의 옷은 사라지므로, "
            "MP4 내보내기 대기열에 그 옷이 든 항목은 업데이트하기 전에 끝내세요.\n\n"
            "- **2026.12.22.2부터 2027.01.02.2까지에서 올리면** 계정이 그대로 이어지고 그 앱으로 되돌릴 수도 있습니다. 자동 사본은 만들지 않습니다. "
            "굿즈 케이스를 저장했거나 직접 찍은 포토를 이미지 트레이닝의 소재로 쓰는 계정의 ZIP은 그 앱에서 가져올 수 없습니다. "
            "포토는 이제 원본처럼 기본 600장까지입니다. 한도에 이르면 촬영과 외출이 열리지 않으므로 팔거나 한도를 늘리세요.\n"
            "- **2026.12.22.1에서 올리면** 위와 같지만, 사진이 든 계정 ZIP은 모두 그 앱에서 가져올 수 없습니다.\n"
            "- **2026.11.23.10 이하에서 올리면** 이 버전이 한 번 연 데이터는 이전 앱에서 계정 목록, 내보내기, 가져오기, 복원을 할 수 없고, "
            "영역 1을 끝낸 계정은 이전 앱의 홈에 들어가지 못합니다. 내보내기에서 오류가 나면 안내의 2번을 따르세요.\n\n"
            "새 기능, 켜는 방법, 로컬 규칙과 기기에서 확인할 것은 [3차 복원 안내](https://github.com/" + REPO
            + "/blob/" + source + "/" + GUIDE + ")에 있습니다. 라이브는 기본으로 꺼져 있습니다. "
            "휴대전화, iPad, PlayCover에서는 아직 확인하지 않았습니다.\n\n")


def need(value, message):
    if not value:
        raise ValueError(message)


def source_sha(source):
    need(type(source) is str and re.fullmatch(r"[0-9a-f]{40}", source), "exact_source_required")
    return source


def tag(source, *, android_only=False, producer_identity=None):
    result = ("android-mp4-preview-" if android_only else "mp4-preview-") + VERSION + "-" + source_sha(source)[:7]
    if android_only:
        android_producer_marker(producer_identity)
        result += "-r" + str(producer_identity[0]) + "-a" + str(producer_identity[1])
    return result


def ipa_name(source):
    return "IdolyPride-Unified-" + VERSION + "-prototype-" + source_sha(source)[:12] + "-iOS.ipa"


def sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def regular(path, maximum=MAX_FILE):
    info = path.lstat()
    need(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= maximum, "regular_file_bound")
    return info


def pairs(items):
    result = {}
    for key, value in items:
        need(key not in result, "duplicate_json_key")
        result[key] = value
    return result


def decode(raw):
    def reject(_):
        raise ValueError("nonfinite_json")
    return json.loads(raw, object_pairs_hook=pairs, parse_constant=reject)


def read(path):
    regular(path, 8 * MIB)
    return decode(path.read_bytes())


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    sys.modules[name] = result
    spec.loader.exec_module(result)
    return result


def source_pins(values, base, required):
    need(type(values) is dict and required <= values.keys() and len(values) <= 1024, "source_closure_missing")
    for name, digest in values.items():
        need(type(name) is str and "\\" not in name and "\0" not in name
             and not name.startswith("/") and type(digest) is str and re.fullmatch(r"[0-9a-f]{64}", digest), "source_pin_invalid")
        path = base / name
        need(path.resolve().is_relative_to(ROOT.resolve()), "source_pin_escapes_checkout")
        # Match the package validator's one generated translation-unit bound;
        # no other source or source namespace receives the exception.
        maximum = (8 * MIB if base.resolve() == ROOT.resolve()
                   and name == "client-presentation/native/bridge.cpp" else 2 * MIB)
        regular(path, maximum)
        need(sha(path) == digest, "source_bytes_changed")


def mp4_native_sources(values, *, android=False):
    required = MP4_NATIVE
    if android:
        required = required | MP4_ANDROID_PROFILES | {"client-presentation/native/mp4_android_session.hpp"}
    source_pins(values, ROOT, required)


def mp4_session_jni_exports(exports, java_source):
    """Bind the complete trusted session class ABI, including newer methods."""
    prefix = "Java_game_qualiarts_idolypride_localserver_UnifiedMP4Export_"
    methods = re.findall(r"\bstatic\s+native\s+[\w<>\[\]]+\s+(\w+)\s*\(", java_source)
    need(methods and len(methods) == len(set(methods)), "mp4_java_native_contract_invalid")
    need(type(exports) is list and all(type(name) is str for name in exports), "mp4_native_exports_missing")
    need({name for name in exports if name.startswith(prefix)} == {prefix + name for name in methods},
         "mp4_native_exports_differ")


def korean_translation_proof(report, platform):
    guard = module("mp4_preview_translation_guard", ROOT / "tools/refresh_korean_translation_bundle.py")
    pin = guard.pins()
    expected = pin["platforms"][platform]
    need(type(report) is dict and type(report.get("schema")) is int and report["schema"] == 1 and report.get("platform") == platform
         and report.get("source") == pin["source"]
         and report.get("source_archive") == {key: pin["archive"][key] for key in ("bytes", "sha256")}
         and {key: report.get(key) for key in ("bytes", "sha256", "manifest_sha256")} == expected["output"]
         and type(report.get("coverage")) is dict and report["coverage"].get("translated") == pin["adv_count"]
         and report.get("image_count") == expected["image_count"]
         and report.get("preserved_image_bytes_verified") is True and report.get("new_images_generated") is False,
         "korean_translation_refresh_differs")
    return {key: expected["output"][key] for key in ("bytes", "sha256")}


def android_files(folder, source):
    guard = module("mp4_preview_android_guard", ROOT / "tools/stage_android_windowing_preview.py")
    guard.APK, guard.REPORT = APK, APK_REPORT
    paths = guard.apk_files(folder, source)
    proof = read(paths[1])
    native = proof["native_addon_build"]
    mp4_native_sources(native.get("source_sha256"), android=True)
    exports = native.get("jni_exports", [])
    need(type(exports) is list and {"Java_game_qualiarts_idolypride_localserver_UnifiedMP4Export_native" + method
        for method in ("Configure", "Start", "Status", "Cancel", "Ready", "Suspend", "Resume",
                       "QueueConfigure", "QueueEnqueue", "QueueRun", "QueuePause", "QueueResume", "QueueCommand", "QueueStatus")} <= set(exports), "mp4_native_exports_missing")
    rows = {row["path"]: row["sha256"] for row in proof["source_files"]}
    need(MP4_JAVA <= rows.keys(), "mp4_app_sources_missing")
    source_pins({name: rows[name] for name in MP4_JAVA}, ROOT, MP4_JAVA)
    mp4_session_jni_exports(exports, (ROOT / "android-server/app/src/main/java/game/qualiarts/idolypride/localserver/UnifiedMP4Export.java").read_text())
    korean = module("mp4_preview_android_korean_guard", ROOT / "tools/korean_server_data_pin.py")
    korean.verify_refresh_proof(proof.get("korean_master_refresh"))
    translation = korean_translation_proof(proof.get("korean_translation_refresh"), "android")
    with ZipFile(paths[0]) as archive:
        raw = archive.read("lib/arm64-v8a/libidoly_presentation.so")
        need(hashlib.sha256(raw).hexdigest() == native["sha256"], "apk_native_bytes_differ")
        for name, expected in (("assets/ServerData.zip", korean.output_pin()),
                               ("assets/bundledTranslations.zip", translation)):
            need(proof.get("runtime_assets", {}).get(name) == expected
                 and archive.getinfo(name).file_size == expected["bytes"], "apk_korean_asset_pin_differs")
            with archive.open(name) as incoming:
                need(hashlib.file_digest(incoming, "sha256").hexdigest() == expected["sha256"],
                     "apk_korean_asset_bytes_differ")
    return paths, {"windowing": proof["windowing"], "languages": proof["marker"]["languages"],
        "same_process": True, "shared_cache_hooks": native["shared_cache_hooks"], "mp4_source_bound": True,
        "korean_translation_revision": korean.REVISION, "server_data_sha256": korean.output_pin()["sha256"],
        "translation_sha256": translation["sha256"]}


def android_checksums(folder, source):
    paths, _ = android_files(folder, source)
    raw = "".join(f"{sha(path)}  {path.name}\n" for path in sorted(paths))
    target = folder / "SHA256SUMS"
    if target.exists() or target.is_symlink():
        regular(target, 4096)
        need(target.read_text() == raw, "existing_android_checksums_differ")
    else:
        with target.open("x") as stream:
            stream.write(raw)


def ios_files(folder, source):
    ipa = folder / ipa_name(source)
    proof_path = ipa.with_suffix(".report.json")
    proof = read(proof_path)
    need(proof.get("source_commit") == source and proof.get("runtime_target") == "device"
         and proof.get("original_SDK_members_unchanged") is True
         and proof.get("Unity_patch", {}).get("all_other_Unity_bytes_equal") is True
         and proof.get("fresh_presentation_source_build", {}).get("fresh_source_build") is True,
         "ipa_source_or_preservation_differs")
    regular(ipa)
    need(proof.get("output_bytes") == ipa.stat().st_size and proof.get("output_sha256") == sha(ipa), "ipa_bytes_differ")
    regular(folder / "SHA256SUMS", 4096)
    need((folder / "SHA256SUMS").read_text() == sha(ipa) + "  " + ipa.name + "\n", "ipa_checksums_differ")
    environment = read(folder / "build-environment.json")
    need(environment.get("source_commit") == source and environment.get("server_runs_in_process") is True,
         "ipa_same_process_build_proof_differs")
    language_build = read(folder / "client-languages-build.json")
    language_runtime = read(folder / "client-language-runtime-check.json")
    need(language_build.get("source_commit") == source
         and set(proof.get("client_languages", {}).get("manifest", {}).get("languages", {})) == {"ko", "ja", "en"}
         and language_runtime.get("status") == "PASS"
         and language_runtime.get("all_source_and_output_hashes_verified_by_runtime") is True
         and {row.get("language") for row in language_runtime.get("languages", [])} == {"ko", "ja", "en"}
         and all(row.get("resource_only_bundle") is True for row in language_runtime["languages"]),
         "ipa_three_language_data_proof_differs")
    data_pin = module("mp4_preview_payload_guard", ROOT / "tools/latest_server_data_pin.py")
    korean = module("mp4_preview_ios_korean_guard", ROOT / "tools/korean_server_data_pin.py")
    provenance = proof.get("server_data_provenance")
    need(type(provenance) is dict and set(provenance) == {
        "schema", "policy", "original_cohort", "korean_master_refresh"}
        and type(provenance.get("schema")) is int and provenance["schema"] == 1 and provenance.get("policy") == korean.POLICY,
        "ipa_korean_provenance_differs")
    data_pin.verify_upgrade_proof(provenance["original_cohort"])
    korean.verify_refresh_proof(provenance["korean_master_refresh"])
    translation = korean_translation_proof(read(folder / "korean-translation-refresh.json"), "ios")
    native = read(folder / "device-native-build.json")
    need(native.get("codesign_strict_verified") is True and native.get("smoke_probe_only") is False
         and native.get("MachO", {}).get("platform") == 2, "ios_native_target_differs")
    source_pins(native.get("source_sha256"), ROOT / "ios-unified/native", MP4_IOS_HOST)
    presentation = read(folder / "presentation-native-build.json")
    mp4_native_sources(presentation.get("source_sha256"))
    runtime = read(folder / "device-runtime-report.json")
    need(runtime.get("target") == "device" and runtime.get("frameworks_codesign_verify_passed") is True,
         "ios_runtime_target_differs")
    for name in ("idoly_local.mp4_audio_bundle", "idoly_local.mp4_audio_broker", "idoly_local.mp4_export_library", "idoly_local.mp4_titles",
                 "idoly_local.ios_host", "idoly_local.resource_translation_runtime"):
        need(runtime.get("source_sha256", {}).get(name) == sha(ROOT / "src" / (name.replace(".", "/") + ".py")), "mp4_python_source_differs")
    ui, codec = read(folder / "mp4-ui-compile.json"), read(folder / "mp4-codec-report.json")
    need(ui.get("status") == "PASS_APPLE_UIKIT_COMPILE_ONLY" and codec.get("status") == "PASS_SYNTHETIC_CODEC_ONLY"
         and codec.get("exit_code") == 0 and codec.get("codecs_required") == ["h264", "hevc"], "mp4_apple_preflight_failed")
    source_pins(ui.get("source_sha256"), ROOT / "ios-unified/native", {
        "IdolyMP4UI.h", "IdolyMP4UI.m", "IdolyMP4Library.h", "IdolyMP4Library.m", "MP4CompletedFilePolicy.h",
        "IdolyMP4Files.h", "IdolyMP4Files.m"})
    source_pins(codec.get("source_sha256"), ROOT, {"ios-unified/native/IdolyMVEncoder.mm", "client-presentation/native/mp4_encoder_api.h"})
    smoke = read(folder / "simulator-smoke.json")
    need(smoke.get("status") == "PASS" and smoke.get("fresh_local_state_before_launch") is True
         and smoke.get("cleanup", {}).get("shutdown") is True and smoke.get("cleanup", {}).get("delete") is True,
         "simulator_probe_not_complete")
    probe = module("mp4_preview_simulator_guard", ROOT / "ios-unified/probe/smoke_probe.py")
    matrix = probe.validate_language_matrix_report(smoke.get("language_matrix"))
    probe.validate_report(smoke["native_probe"])
    need([row.get("path") for row in smoke.get("rpcs", [])] == ["/api.System/Check", "/api.Auth/Login", "/api.Home/Enter"]
         and all(row.get("grpc_status") == 0 and row.get("request_encrypted") is True and row.get("response_encrypted") is True
                 for row in smoke["rpcs"]), "simulator_rpc_proof_differs")
    members = proof.get("member_sha256")
    need(type(members) is dict and 1 <= len(members) <= 12000, "ipa_member_proof_missing")
    with ZipFile(ipa) as archive:
        infos = archive.infolist()
        need(len(infos) == len(members) and len({row.filename for row in infos}) == len(infos)
             and {row.filename for row in infos} == set(members) and sum(row.file_size for row in infos) <= 1536 * MIB,
             "ipa_member_inventory_differs")
        for row in infos:
            path = PurePosixPath(row.filename)
            need(not path.is_absolute() and ".." not in path.parts and "\\" not in row.filename
                 and not row.flag_bits & 1 and not stat.S_ISLNK(row.external_attr >> 16), "ipa_member_invalid")
            with archive.open(row) as incoming:
                need(hashlib.file_digest(incoming, "sha256").hexdigest() == members[row.filename], "ipa_member_bytes_differ")
        app = "Payload/IDOLY PRIDE.app/"
        info = plistlib.loads(archive.read(app + "Info.plist"))
        need(info.get("CFBundleVersion") == BUILD, "ipa_preview_version_differs")
        need(members[app + "Frameworks/IdolyEmbeddedServer.framework/IdolyEmbeddedServer"] == native["post_sign_binary_sha256"]
             and members[app + "Frameworks/IdolyPresentation.dylib"] == presentation["sha256"], "ipa_native_source_binding_differs")
        need(members[app + "LocalServer/ServerData.zip"] == korean.output_pin()["sha256"], "ipa_server_data_pin_differs")
        need(members[app + "LocalServer/bundledTranslations.zip"] == translation["sha256"], "ipa_translation_pin_differs")
        # The binary may ship only with its AGPL notices and from this source.
        module("mp4_preview_ios_delivery", ROOT / "ios-unified/delivery.py").verify_live_engine(archive, app, proof, folder)
    return [ipa, proof_path], {"same_process": True, "language_order": matrix["order"],
        "five_cold_processes_verified": True, "mp4_source_bound": True, "actual_game_mv_verified": False,
        "live_engine_and_notices_source_bound": True, "live_engine_device_execution_verified": False,
        "korean_translation_revision": korean.REVISION, "server_data_sha256": korean.output_pin()["sha256"],
        "translation_sha256": translation["sha256"]}


def api(path, *, body=None, method=None, absent=False):
    args = ["gh", "api", "repos/" + REPO + "/" + path]
    data = None
    if body is not None:
        args += ["--method", method or "POST", "--input", "-"]
        data = json.dumps(body).encode()
    result = subprocess.run(args, input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
    need(len(result.stdout) <= 8 * MIB, "github_metadata_bound")
    if result.returncode:
        if absent and b"(HTTP 404)" in result.stderr:
            return None
        raise ValueError("github_metadata_request_failed")
    return decode(result.stdout)


def context(source, *, android_only=False):
    source_sha(source)
    need(os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("GITHUB_REPOSITORY") == REPO
         and os.environ.get("GITHUB_SHA") == source and os.environ.get("GITHUB_REF") == BRANCH
         and os.environ.get("GITHUB_WORKFLOW_REF") == REPO + "/" + WORKFLOW + "@" + BRANCH
         and os.environ.get("GITHUB_EVENT_NAME") in ("push", "workflow_dispatch"), "exact_actions_context_required")
    need(os.environ.get("GITHUB_JOB") == ("android-draft-stage" if android_only else "draft-stage"),
         "staging_job_not_allowed")
    identifiers = ("GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT", "ANDROID_ARTIFACT_ID")
    for key in identifiers + (() if android_only else ("IOS_ARTIFACT_ID",)):
        need(re.fullmatch(r"[1-9][0-9]*", os.environ.get(key, "")), "current_run_identifier_required")
    return int(os.environ["GITHUB_RUN_ID"]), int(os.environ["GITHUB_RUN_ATTEMPT"])


def canonical_sha(value):
    need(type(value) is str, "artifact_digest_required")
    value = value.removeprefix("sha256:")
    need(re.fullmatch(r"[0-9a-f]{64}", value), "artifact_digest_required")
    return value


def producer_gate(run, jobs, artifact, *, kind, source, run_id, attempt, artifact_id, digest):
    need(type(run.get("id")) is int and run.get("id") == run_id and run.get("head_sha") == source and run.get("path") == WORKFLOW
         and run.get("head_branch") == BRANCH.removeprefix("refs/heads/")
         and run.get("event") in ("push", "workflow_dispatch")
         and run.get("head_repository", {}).get("full_name") == REPO, "producer_run_source_differs")
    selected = [job for job in jobs if job.get("name") == kind + "-build"]
    need(len(selected) == 1 and selected[0].get("status") == "completed" and selected[0].get("conclusion") == "success"
         and selected[0].get("run_attempt") == attempt, "producer_job_not_successful_current_attempt")
    need(type(artifact.get("id")) is int and artifact.get("id") == artifact_id and artifact.get("name") == f"mp4-{kind}-preview-{source}-{attempt}"
         and artifact.get("expired") is False and type(artifact.get("size_in_bytes")) is int
         and 0 < artifact["size_in_bytes"] <= 1024 * MIB
         and canonical_sha(artifact.get("digest")) == canonical_sha(digest)
         and artifact.get("workflow_run", {}).get("id") == run_id
         and artifact.get("workflow_run", {}).get("head_sha") == source, "artifact_source_or_identity_differs")
    return artifact


def wait_codecs(source):
    deadline = time.monotonic() + CODEC_WAIT
    while True:
        runs = api("actions/runs?head_sha=" + source + "&per_page=100").get("workflow_runs", [])
        need(type(runs) is list and len(runs) <= 100, "codec_run_catalog_bound")
        runs = [row for row in runs if row.get("head_sha") == source and row.get("path") == CODEC_WORKFLOW
                and row.get("head_repository", {}).get("full_name") == REPO]
        passed = [row for row in runs if row.get("status") == "completed" and row.get("conclusion") == "success"]
        if passed:
            selected = max(passed, key=lambda row: row["id"])
            jobs = api("actions/runs/" + str(selected["id"]) + "/jobs?per_page=100").get("jobs", [])
            need(type(jobs) is list and len(jobs) <= 100, "codec_job_catalog_bound")
            for name in ("apple-codecs", "android-codecs"):
                matches = [job for job in jobs if job.get("name") == name]
                need(len(matches) == 1 and matches[0].get("status") == "completed"
                     and matches[0].get("conclusion") == "success", "codec_platform_not_successful")
            return {"run_id": selected["id"], "source_commit": source,
                    "url": "https://github.com/" + REPO + "/actions/runs/" + str(selected["id"])}
        pending = any(row.get("status") != "completed" for row in runs)
        need(not runs or pending, "current_source_codec_workflow_failed")
        need(time.monotonic() < deadline, "current_source_codec_workflow_timeout")
        print("Waiting for both actual codec jobs at exact source " + source, flush=True)
        time.sleep(30)


def download(path, destination, *, size, digest):
    need(not destination.exists() and not destination.is_symlink(), "fresh_download_path_required")
    # Actions archive downloads negotiate a JSON API redirect. The octet-stream
    # media type is supported by release assets, but returns HTTP 415 here.
    if re.fullmatch(r"actions/artifacts/[1-9][0-9]*/zip", path):
        accept = "application/vnd.github+json"
    else:
        need(re.fullmatch(r"releases/assets/[1-9][0-9]*", path), "download_endpoint_not_allowed")
        accept = "application/octet-stream"
    process = subprocess.Popen(["gh", "api", "repos/" + REPO + "/" + path,
        "--header", "Accept: " + accept], stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    timer = threading.Timer(600, process.kill)
    timer.start()
    used = 0; actual = hashlib.sha256()
    try:
        with destination.open("xb") as output:
            while block := process.stdout.read(128 * 1024):
                used += len(block)
                need(used <= size, "remote_bytes_exceed_expected_size")
                actual.update(block); output.write(block)
        status = process.wait(timeout=30)
        need(status == 0 and used == size and actual.hexdigest() == digest,
             f"remote_complete_readback_differs: exit={status}, bytes={used}/{size}, sha256={actual.hexdigest()}/{digest}")
    finally:
        timer.cancel()
        if process.poll() is None:
            process.kill(); process.wait(timeout=30)
        process.stdout.close()


def extract_artifact(archive, destination):
    need(not destination.exists(), "fresh_artifact_directory_required")
    with ZipFile(archive) as source:
        rows = source.infolist()
        need(1 <= len(rows) <= 128 and len({row.filename for row in rows}) == len(rows)
             and sum(row.file_size for row in rows) <= 1024 * MIB, "artifact_inventory_bound")
        for row in rows:
            name = PurePosixPath(row.filename)
            need(len(name.parts) == 1 and not name.is_absolute() and ".." not in name.parts
                 and "\\" not in row.filename and not row.flag_bits & 1
                 and not stat.S_ISLNK(row.external_attr >> 16) and not row.is_dir()
                 and 0 < row.file_size <= MAX_FILE, "artifact_member_invalid")
        destination.mkdir()
        for row in rows:
            with source.open(row) as incoming, (destination / row.filename).open("xb") as output:
                while block := incoming.read(128 * 1024):
                    output.write(block)


def android_producer_marker(identity):
    need(type(identity) is tuple and len(identity) == 2
         and all(type(value) is int and value > 0 for value in identity), "android_producer_identity_required")
    return "<!-- android-mp4-producer:" + str(identity[0]) + "/" + str(identity[1]) + " -->"


def release_gate(value, source, names, release_id=None, *, android_only=False, producer_identity=None):
    need(type(value) is dict and type(value.get("id")) is int and value["id"] > 0
         and (release_id is None or value["id"] == release_id)
         and value.get("tag_name") == tag(source, android_only=android_only, producer_identity=producer_identity)
         and value.get("target_commitish") == source and value.get("draft") is True
         and value.get("prerelease") is True and value.get("published_at") is None, "exact_unpublished_draft_required")
    if android_only:
        marker = android_producer_marker(producer_identity)
        need(type(value.get("body")) is str and value["body"].count(marker) == 1
             and re.findall(r"<!-- android-mp4-producer:[1-9][0-9]*/[1-9][0-9]* -->", value["body"]) == [marker],
             "android_draft_producer_attempt_differs")
    expected_upload = "https://uploads.github.com/repos/" + REPO + "/releases/" + str(value["id"]) + "/assets{?name,label}"
    need(value.get("upload_url") == expected_upload, "draft_upload_identity_differs")
    assets = value.get("assets")
    need(type(assets) is list and all(type(row) is dict and type(row.get("id")) is int and row["id"] > 0
         and type(row.get("name")) is str for row in assets), "draft_asset_metadata_invalid")
    need(len({row["name"] for row in assets}) == len(assets) and len({row["id"] for row in assets}) == len(assets)
         and {row["name"] for row in assets} <= set(names), "draft_unknown_or_duplicate_assets")
    return value


def final_page_url(value, source, *, android_only=False, producer_identity=None):
    prefix = "https://github.com/" + REPO + "/releases/tag/"
    need(type(value) is str and re.fullmatch(re.escape(prefix) + "(?:" + re.escape(tag(source, android_only=android_only, producer_identity=producer_identity))
         + r"|untagged-[A-Za-z0-9-]+)", value), "final_draft_url_invalid")
    return value


def final_asset_url(value, source, name, *, android_only=False, producer_identity=None):
    prefix = "https://github.com/" + REPO + "/releases/download/"
    need(type(value) is str and re.fullmatch(re.escape(prefix) + "(?:" + re.escape(tag(source, android_only=android_only, producer_identity=producer_identity))
         + r"|untagged-[A-Za-z0-9-]+)/" + re.escape(quote(name, safe="")), value), "final_asset_url_invalid")
    return value


def find_draft(source, names, *, android_only=False, producer_identity=None):
    expected_tag = tag(source, android_only=android_only, producer_identity=producer_identity)
    matches = []
    for page in range(1, 11):
        rows = api(f"releases?per_page=100&page={page}")
        need(type(rows) is list and len(rows) <= 100, "release_catalog_bound")
        matches.extend(row for row in rows if row.get("tag_name") == expected_tag)
        if len(rows) < 100:
            break
    else:
        raise ValueError("release_catalog_pagination_bound")
    need(len(matches) <= 1, "duplicate_preview_drafts_rejected")
    if not matches:
        return None
    return release_gate(api("releases/" + str(matches[0]["id"])), source, names, matches[0]["id"],
                        android_only=android_only, producer_identity=producer_identity)


def tag_source_gate(source, *, android_only=False, producer_identity=None):
    value = api("git/ref/tags/" + tag(source, android_only=android_only, producer_identity=producer_identity), absent=True)
    if value is None:
        return
    obj = value.get("object", {})
    for _ in range(3):
        if obj.get("type") == "commit":
            break
        need(obj.get("type") == "tag" and re.fullmatch(r"[0-9a-f]{40}", obj.get("sha", "")), "preview_git_tag_invalid")
        obj = api("git/tags/" + obj["sha"]).get("object", {})
    need(obj.get("type") == "commit" and obj.get("sha") == source, "preview_git_tag_source_differs")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def upload(release, path):
    regular(path)
    token = os.environ.get("GH_TOKEN", "")
    need(token and os.environ.get("GITHUB_ACTIONS") == "true", "actions_upload_token_required")
    url = "https://uploads.github.com/repos/" + REPO + "/releases/" + str(release["id"]) + "/assets?name=" + quote(path.name, safe="")
    with path.open("rb") as incoming:
        request = Request(url, data=incoming, method="POST", headers={"Authorization": "Bearer " + token,
            "Content-Type": "application/octet-stream", "Content-Length": str(path.stat().st_size),
            "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"})
        try:
            with build_opener(NoRedirect()).open(request, timeout=600) as response:
                need(response.status == 201, "asset_upload_status_differs")
                body = response.read(2 * MIB + 1)
        except Exception as error:
            raise ValueError("asset_upload_failed_" + type(error).__name__) from None
    need(len(body) <= 2 * MIB, "asset_upload_metadata_bound")
    value = decode(body)
    need(value.get("name") == path.name and value.get("size") == path.stat().st_size, "uploaded_asset_identity_differs")
    return value


def verify_asset(asset, path, work):
    digest = sha(path)
    need(type(asset.get("id")) is int and asset["id"] > 0 and asset.get("state") == "uploaded"
         and type(asset.get("size")) is int and asset["size"] == path.stat().st_size
         and asset.get("digest") in (None, "sha256:" + digest), "asset_metadata_differs")
    target = work / ("readback-" + str(asset["id"]))
    download("releases/assets/" + str(asset["id"]), target, size=path.stat().st_size, digest=digest)
    target.unlink()  # Only this helper's newly verified private download.
    return {"name": path.name, "asset_id": asset["id"], "bytes": path.stat().st_size,
            "sha256": digest, "complete_download_verified": True}


@dataclass(frozen=True)
class ProducerContext:
    """Explicit producer identity; recovery callers must validate their own workflow."""
    run_id: int
    attempt: int
    artifacts: tuple[tuple[str, int, str], ...]
    codec_run_id: int | None = None
    delivery_source_commit: str | None = None
    delivery_run_id: int | None = None
    delivery_workflow: str | None = None


def producer_context_gate(value, *, android_only=False):
    need(type(value) is ProducerContext and type(value.run_id) is int and value.run_id > 0
         and type(value.attempt) is int and value.attempt > 0, "explicit_producer_context_required")
    kinds = {"android"} if android_only else {"android", "ios"}
    need(type(value.artifacts) is tuple and len(value.artifacts) == len(kinds)
         and {row[0] for row in value.artifacts} == kinds, "explicit_artifact_context_required")
    for kind, identifier, digest in value.artifacts:
        need(type(identifier) is int and identifier > 0 and canonical_sha(digest) == digest,
             "explicit_artifact_context_required")
    need(value.codec_run_id is None or type(value.codec_run_id) is int and value.codec_run_id > 0,
         "explicit_codec_context_invalid")
    delivery = (value.delivery_source_commit, value.delivery_run_id, value.delivery_workflow)
    need(all(item is None for item in delivery) or all(item is not None for item in delivery),
         "delivery_context_incomplete")
    if value.delivery_source_commit is not None:
        source_sha(value.delivery_source_commit)
        need(type(value.delivery_run_id) is int and value.delivery_run_id > 0
             and type(value.delivery_workflow) is str
             and re.fullmatch(r"\.github/workflows/[a-z0-9-]+\.yml", value.delivery_workflow), "delivery_context_invalid")
    return value


def pinned_codec_proof(source, run_id):
    run = api("actions/runs/" + str(run_id))
    need(run.get("id") == run_id and run.get("head_sha") == source and run.get("path") == CODEC_WORKFLOW
         and run.get("head_repository", {}).get("full_name") == REPO
         and run.get("head_branch") == BRANCH.removeprefix("refs/heads/")
         and run.get("status") == "completed" and run.get("conclusion") == "success", "pinned_codec_run_differs")
    jobs = api("actions/runs/" + str(run_id) + "/jobs?per_page=100").get("jobs", [])
    need(type(jobs) is list and len(jobs) <= 100, "codec_job_catalog_bound")
    for name in ("apple-codecs", "android-codecs"):
        selected = [job for job in jobs if job.get("name") == name]
        need(len(selected) == 1 and selected[0].get("status") == "completed"
             and selected[0].get("conclusion") == "success"
             and selected[0].get("run_attempt") == run.get("run_attempt"), "pinned_codec_platform_differs")
    return {"run_id": run_id, "source_commit": source,
            "url": "https://github.com/" + REPO + "/actions/runs/" + str(run_id)}


def stage(source, work):
    run_id, attempt = context(source)
    producer = ProducerContext(run_id, attempt, tuple((kind,
        int(os.environ[kind.upper() + "_ARTIFACT_ID"]), canonical_sha(os.environ[kind.upper() + "_ARTIFACT_SHA"]))
        for kind in ("android", "ios")))
    return stage_from_producer(source, work, producer=producer)


def stage_android(source, work):
    """Stage only the current Android producer from its dedicated Actions job."""
    run_id, attempt = context(source, android_only=True)
    producer = ProducerContext(run_id, attempt, (("android", int(os.environ["ANDROID_ARTIFACT_ID"]),
        canonical_sha(os.environ["ANDROID_ARTIFACT_SHA"])),))
    return stage_from_producer(source, work, producer=producer, android_only=True)


def stage_from_producer(source, work, *, producer, android_only=False):
    """Reuse every package/release gate with an explicitly validated producer.

    The ordinary CLI always obtains this identity from context(). The one-time
    recovery entry point separately validates its workflow and immutable pins;
    it never changes GITHUB_* variables to impersonate the producer workflow.
    """
    source_sha(source)
    producer_context_gate(producer, android_only=android_only)
    need(not android_only or producer.delivery_source_commit is None, "android_delivery_context_not_allowed")
    run_id, attempt = producer.run_id, producer.attempt
    producer_identity = (run_id, attempt) if android_only else None
    inputs = {kind: (identifier, digest) for kind, identifier, digest in producer.artifacts}
    need(not work.exists() and not work.is_symlink(), "fresh_staging_directory_required")
    work.mkdir(mode=0o700, parents=True)
    receipt = work / ("android-draft-staging-proof.json" if android_only else "draft-staging-proof.json")
    scope = {"scope": "android-only", "ios_package_verified": False,
             "core_runtime_execution_verified": False, "device_execution_verified": False} if android_only else {}
    proof = {"schema": 1, "source_commit": source,
             "tag": tag(source, android_only=android_only, producer_identity=producer_identity), "draft": True, **scope,
             "published": False, "stage": "preflight", "verified_assets": []}
    if android_only:
        proof.update(producer_run_id=run_id, producer_run_attempt=attempt)
    delivery = {} if producer.delivery_source_commit is None else {
        "delivery_source_commit": producer.delivery_source_commit,
        "delivery_run_id": producer.delivery_run_id, "delivery_workflow": producer.delivery_workflow}
    proof.update(delivery)
    def save():
        receipt.write_text(json.dumps(proof, indent=2) + "\n")
    save()
    try:
        codec = wait_codecs(source) if producer.codec_run_id is None else pinned_codec_proof(source, producer.codec_run_id)
        run = api("actions/runs/" + str(run_id))
        jobs = api("actions/runs/" + str(run_id) + "/jobs?per_page=100").get("jobs", [])
        need(type(jobs) is list and len(jobs) <= 100, "producer_job_catalog_bound")
        built = {}; paths = []; details = {}
        for kind in (("android",) if android_only else ("android", "ios")):
            artifact_id, digest = inputs[kind]
            artifact = producer_gate(run, jobs, api("actions/artifacts/" + str(artifact_id)), kind=kind,
                source=source, run_id=run_id, attempt=attempt, artifact_id=artifact_id, digest=digest)
            archive = work / (kind + ".zip")
            download("actions/artifacts/" + str(artifact_id) + "/zip", archive, size=artifact["size_in_bytes"], digest=digest)
            folder = work / kind
            extract_artifact(archive, folder)
            files, summary = android_files(folder, source) if kind == "android" else ios_files(folder, source)
            paths.extend(files); details[kind] = summary
            built[kind] = {"artifact_id": artifact_id, "artifact_sha256": digest,
                "url": f"https://github.com/{REPO}/actions/runs/{run_id}/artifacts/{artifact_id}"}
        manifest = work / (ANDROID_VERIFICATION if android_only else VERIFICATION)
        manifest.write_text(json.dumps({"schema": 1, "source_commit": source, "version": VERSION, **delivery, **scope,
            "producer_run_id": run_id, "producer_run_attempt": attempt, "artifacts": built,
            "codec_workflow": codec, "checks": details, "actual_game_mv_verified": False,
            "queue": {"persistent": True, "actual_game_sequential_mv_verified": False},
            "background": ({"android": "experimental_opt_in", "android_device_verified": False} if android_only else
                           {"android": "experimental_opt_in", "android_device_verified": False,
                            "ios": "pause_and_resume", "ios_background_rendering": False}),
            "files": [{"name": path.name, "bytes": path.stat().st_size, "sha256": sha(path)} for path in paths]}, indent=2) + "\n")
        paths.append(manifest)
        sums = work / "SHA256SUMS"
        sums.write_text("".join(f"{sha(path)}  {path.name}\n" for path in sorted(paths)))
        paths.append(sums)
        names = {path.name for path in paths}
        need(len(names) == (4 if android_only else 6), "preview_asset_set_differs")
        tag_source_gate(source, android_only=android_only, producer_identity=producer_identity)
        release = find_draft(source, names, android_only=android_only, producer_identity=producer_identity)
        if release is None:
            release = api("releases", body={"tag_name": tag(source, android_only=android_only, producer_identity=producer_identity), "target_commitish": source,
                "name": ("Android MP4 preview " if android_only else "Unified APK and IPA preview ") + VERSION + " (" + source[:7] + ")",
                "body": ((android_producer_marker(producer_identity) + "\nAndroid-only prototype. ") if android_only else "APK and IPA prototype. ") + "Source " + source + ". Actual game MV export/device validation remains pending.",
                "draft": True, "prerelease": True, "make_latest": "false"})
        release = release_gate(release, source, names, android_only=android_only, producer_identity=producer_identity)
        release_id = release["id"]
        proof.update(stage="upload_and_readback", release_id=release_id, artifacts=built, codec_workflow=codec)
        save()
        local = {path.name: path for path in paths}
        for asset in release["assets"]:
            verify_asset(asset, local[asset["name"]], work)
        for path in paths:
            release = release_gate(api("releases/" + str(release_id)), source, names, release_id,
                                   android_only=android_only, producer_identity=producer_identity)
            matches = [asset for asset in release["assets"] if asset["name"] == path.name]
            if not matches:
                upload(release, path)
                release = release_gate(api("releases/" + str(release_id)), source, names, release_id,
                                       android_only=android_only, producer_identity=producer_identity)
                matches = [asset for asset in release["assets"] if asset["name"] == path.name]
            need(len(matches) == 1, "uploaded_asset_missing_or_duplicate")
            proof["verified_assets"].append(verify_asset(matches[0], path, work)); save()
        korean = module("mp4_preview_notes_korean_pin", ROOT / "tools/korean_server_data_pin.py").REVISION[:7]
        body = (update_notes(source) + "Offline MP4 APK and IPA preview built from `" + source + "`.\n\n"
                "Persistent MV export queue with reordering, retry and per-job saving. Android background rendering is experimental and off by default; iOS pauses and resumes when returning.\n\n"
                "Export frame rate, codec, bitrate mode and output size are saved automatically. Bitrate supports a numeric recommendation and custom Mbps; width and height can be entered separately. Existing queue jobs keep the options captured when registered.\n\n"
                "MV target discovery includes explicit-size and already-created targets; odd source sizes are normalized for the encoder. Paused Android MVs are revalidated after returning to the game. Korean ADV, display text and master translations retain the pinned " + korean + " source; untranslated event banners retain their originals.\n\n"
                "Both current-source codec jobs passed. The IPA also passed its five-process language/core Simulator checks.\n"
                "Actual game MV rendering, device export fidelity and PlayCover execution remain unverified.\n\n"
                "Every asset was downloaded in full and SHA-256 verified. See MP4-PREVIEW-VERIFICATION.json and SHA256SUMS.\n")
        if android_only:
            body = (android_producer_marker(producer_identity) + "\n\n" + update_notes(source) + "Android-only MP4 preview built from `" + source + "`.\n\n"
                    "APK signatures, current-source preservation/provenance and pinned Korean data were verified. "
                    "Both current-source synthetic codec jobs passed. The IPA is not part of this draft.\n\n"
                    "Core runtime/device execution and actual game MV export have not been verified by this staging job.\n\n"
                    "Every asset was downloaded in full and SHA-256 verified. "
                    "See ANDROID-MP4-PREVIEW-VERIFICATION.json and SHA256SUMS.\n")
        # Keep identity explicit during this final notes update. GitHub may
        # assign an untagged draft URL even when tag_name is correct. Capture
        # the last API URL; do not attempt further edits to repair its spelling.
        final = api("releases/" + str(release_id), method="PATCH",
            body={"tag_name": tag(source, android_only=android_only, producer_identity=producer_identity),
            "target_commitish": source, "draft": True, "prerelease": True,
            "make_latest": "false", "body": body})
        release_gate(final, source, names, release_id, android_only=android_only, producer_identity=producer_identity)
        final = release_gate(api("releases/" + str(release_id)), source, names, release_id,
                             android_only=android_only, producer_identity=producer_identity)
        url = final_page_url(final.get("html_url"), source, android_only=android_only, producer_identity=producer_identity)
        need({row["name"] for row in final["assets"]} == names, "final_draft_assets_differ")
        final_assets = {row["name"]: row for row in final["assets"]}
        for verified in proof["verified_assets"]:
            row = final_assets[verified["name"]]
            need(row["id"] == verified["asset_id"] and row.get("size") == verified["bytes"]
                 and row.get("digest") in (None, "sha256:" + verified["sha256"]), "final_asset_identity_changed")
            verified["browser_download_url"] = final_asset_url(row.get("browser_download_url"), source, row["name"],
                android_only=android_only, producer_identity=producer_identity)
        proof.update(stage="verified_exact_draft", release_url=url); save()
        print(json.dumps(proof, indent=2))
        return proof
    except Exception as error:
        proof.update(stage="stopped", error_type=type(error).__name__); save()
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("check-android", "stage", "stage-android"))
    parser.add_argument("--source", required=True)
    parser.add_argument("--directory", type=Path)
    parser.add_argument("--work", type=Path)
    args = parser.parse_args()
    if args.action == "check-android":
        need(args.directory is not None, "android_directory_required")
        android_checksums(args.directory, args.source)
    else:
        need(args.work is not None, "staging_work_directory_required")
        (stage_android if args.action == "stage-android" else stage)(args.source, args.work)


if __name__ == "__main__":
    main()
