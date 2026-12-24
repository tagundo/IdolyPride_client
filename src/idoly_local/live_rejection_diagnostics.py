"""Allowlisted, read-only diagnostics for a live that this server cannot calculate.

Never format exception text or identifiers supplied by a client or native engine.
Request observations contain only finite categories and booleans, and are not
retained after the transport finishes that request.
"""
from __future__ import annotations

from dataclasses import dataclass
import re

from . import codec
from .rpc import RpcCode


_PATH = "/api.Quest/Start"
# The other lives use the same preparation and the same engine, so they fail for the same reasons.
_STARTS = frozenset((_PATH, "/api.Quest/StartBulkDaily", "/api.Exercise/Start", "/api.Pvp/Start", "/api.Dream/StartQuest"))
_NO_HANDLER = "No local handler or response fixture for "
_MAIN_QUEST = re.compile(r"qt-main-1-[0-9]{3}-[0-9]{2}")
_MAX_REQUEST = 16 * 1024 * 1024
_REQUEST_MODE = "request_mode_unsupported"
_REASONS = {
    "Experimental main live: only one ordinary play with a saved deck is supported": _REQUEST_MODE,
    "Experimental main live: borrowed deck names are not supported": "deck_name_unsupported",
    "Experimental main live: this kind of quest is not supported": "quest_unsupported",
    "Experimental main live: this quest uses a rule that is not restored": "quest_rule_unsupported",
    "Local live input: a photo ability in the unit is not supported": "photo_unsupported",
    "Local live input: the live bonus of this quest is not supported": "quest_rule_unsupported",
    "Local live input: an owned live ability is not supported": "live_ability_unsupported",
    "Borrowed live decks are not available locally": "buddy_unsupported",
    "Local image training: idols of other managers cannot be borrowed": "buddy_unsupported",
}
# A host that defers loading reports these for its first live, not at startup.
_ENGINE_REASONS = {
    "Native live engine library is unavailable": "engine_missing",
    "Native live engine cannot load C ABI version 1": "engine_load_failed",
}
_LABELS = {
    "engine_missing": "라이브 계산 엔진이 앱에 포함되지 않음",
    "engine_load_failed": "라이브 계산 엔진을 불러오지 못함",
    "no_handler_or_disabled": "실험 라이브 처리기 없음 또는 꺼짐",
    _REQUEST_MODE: "이 퀘스트가 지원하지 않는 플레이 방식(자동, 여러 번, 패스 또는 대여 버디)",
    "deck_name_unsupported": "저장 덱 이름과 요청 이름 불일치",
    "quest_unsupported": "지원하지 않는 종류의 퀘스트",
    "quest_rule_unsupported": "복구하지 않은 퀘스트 규칙",
    "photo_unsupported": "유닛 포토의 어빌리티 종류 미지원",
    "live_ability_unsupported": "보유 카드의 라이브 어빌리티 종류 미지원",
    "buddy_unsupported": "대여 버디 미지원",
    "native_unsupported": "네이티브 계산기가 미지원 입력을 거절함",
    "native_input_rejected": "계산 엔진이 라이브 입력을 읽지 못함. 앱에 든 엔진이 서버보다 오래되었을 수 있음",
    "unclassified": "알려진 거절 사유에 해당하지 않음",
}


@dataclass(frozen=True)
class QuestStartFacts:
    main_quest: bool
    play_once: bool
    is_auto: bool
    is_skip: bool
    daily_ticket: bool
    buddy_positions: bool


def _reason(code, details):
    if code != RpcCode.UNIMPLEMENTED or type(details) is not str:
        return "unclassified"
    if details.startswith("Native live engine: "):
        return "native_unsupported"
    if details in {_NO_HANDLER + path for path in _STARTS}:
        return "no_handler_or_disabled"
    # Exact fixed strings only; future or reflected details are never copied.
    return _REASONS.get(details, "unclassified")


def quest_start_facts(path, code, details, schema, raw):
    """Observe only a combined request-mode rejection, without reading state."""
    try:
        if path != _PATH or code != RpcCode.UNIMPLEMENTED or _reason(code, details) != _REQUEST_MODE:
            return None
        if type(raw) is not bytes or len(raw) > _MAX_REQUEST:
            return None
        request = schema.request_type(_PATH).FromString(codec.decode(raw))
        return QuestStartFacts(_MAIN_QUEST.fullmatch(request.questId) is not None, request.playCount == 1,
            bool(request.isAuto), bool(request.isSkip), bool(request.useDailyTicket),
            bool(request.userBuddyDeckPositions))
    except Exception:
        # Diagnostics must not replace the original RPC failure.
        return None


def format_live_rejection(path, code, details, facts=None):
    """Return a fixed safe log suffix, or None for any request that does not start a live."""
    try:
        if path in _STARTS and code == RpcCode.FAILED_PRECONDITION and type(details) is str and details in _ENGINE_REASONS:
            reason = _ENGINE_REASONS[details]
            return "live_rejection=" + reason + " · " + _LABELS[reason]
        if (path in _STARTS and code == RpcCode.INVALID_ARGUMENT and type(details) is str
                and details.startswith("Native live engine: ")):
            # An engine built for an older server refuses the input fields it does not know.
            return "live_rejection=native_input_rejected · " + _LABELS["native_input_rejected"]
        if path not in _STARTS or code != RpcCode.UNIMPLEMENTED:
            return None
        reason = _reason(code, details)
        result = "live_rejection=" + reason + " · " + _LABELS[reason]
        if reason != _REQUEST_MODE:
            return result
        if type(facts) is not QuestStartFacts:
            return result + " facts=unavailable"
        values = (facts.main_quest, facts.play_once, facts.is_auto, facts.is_skip,
                  facts.daily_ticket, facts.buddy_positions)
        if any(type(value) is not bool for value in values):
            return result + " facts=unavailable"
        return (result + " quest=" + ("main" if facts.main_quest else "other")
            + " play=" + ("one" if facts.play_once else "other")
            + " auto=" + str(int(facts.is_auto)) + " skip=" + str(int(facts.is_skip))
            + " daily_ticket=" + str(int(facts.daily_ticket))
            + " buddy_positions=" + str(int(facts.buddy_positions)))
    except Exception:
        return ("live_rejection=unclassified · " + _LABELS["unclassified"]
                if path in _STARTS and code == RpcCode.UNIMPLEMENTED else None)
