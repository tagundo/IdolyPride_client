"""Refresh: one to three idols rest for coins and come back with more stamina than their maximum.

A public capture shows a start, a running rest and a finished one, down to the
stamina: 4 + 1000 + 319 for the time after the end. The hourglass was never
captured; how the screen reads its reply is in the client. See docs/jobs.md.
"""
from __future__ import annotations

from . import activity_tables as tables
from .activity_common import CLOCK_TOLERANCE_MS, REFRESH, JobFeature, fail
from .grants import GOLD, Resource
from .rpc import RpcCode

# ---- Local rule: no source has it. It is also in docs/jobs.md. ----
# One, two or three idols cost the same: the request has one price and the captured one was paid for three.
# The hourglass ends a rest now, never earlier, so that it brings no time in which stamina comes back by itself.
# -------------------------------------------------------------------

_START, _LOAD, _USE, _FINISH = ("/api.Activity/" + name for name in (
    "StartRefresh", "LoadRefresh", "UseRefreshItem", "FinishRefresh"))
_HOURGLASS = 1001  # ItemType_ActivityRefreshShorten.
_STAMINA_UP = 3001  # ActivityAbilityType_RefreshStaminaUp.
_MINUTE_MS = 60_000


class Refreshes(JobFeature):
    """For /api.Activity/StartRefresh, LoadRefresh, UseRefreshItem and FinishRefresh. Names tutorial 5."""

    run, tutorial = REFRESH, 5
    sends = frozenset(("refresh_start", "job_finish"))

    def changes(self):
        return {_START: self._start, _USE: self._shorten, _FINISH: self._finish}

    def answers_only(self):
        return {_LOAD: self._load}

    def show(self, home, snapshot, document, now):
        shared, info = self.shared, home.refreshInfo
        run = document["runs"].get(REFRESH)
        if run is not None:
            # As captured, the list is not sent while somebody rests.
            job = shared.jobs[REFRESH][run["id"]]
            info.activeRefresh.characterIds.extend(row[0] for row in run["idols"])
            info.activeRefresh.name = shared.text(job.name)
            info.activeRefresh.subName = shared.text(job.levels[run["level"] - 1].name)
            info.activeRefresh.finishTime = run["finish"]
            return
        for job in shared.jobs[REFRESH].values():
            level, exp = document["levels"].get(job.id, (1, 0))
            row = info.refreshes.add(
                id=job.id, name=shared.text(job.name), requiredMinutes=tables.REFRESH[job.id, 1].minutes,
                unlockConditionId=job.unlock, isUnlocked=shared.satisfied(job.unlock, snapshot, now),
                level=level, exp=exp, nextLevelRequiredExp=job.next_exp(level))
            for entry in job.levels:
                if shared.satisfied(entry.view, snapshot, now):
                    facts = tables.REFRESH[job.id, entry.number]
                    row.levels.add(
                        level=entry.number, name=shared.text(entry.name), requiredGold=facts.coins,
                        unlockConditionId=entry.unlock, viewConditionId=entry.view,
                        isUnlocked=row.isUnlocked and shared.satisfied(entry.unlock, snapshot, now),
                        activityPerformanceId=entry.stage, recoveryAmount=facts.stamina, subGenre=tables.genre(entry.stage))

    def _start(self, tx):
        shared, request = self.shared, tx.request
        document = shared.open(tx)
        job = shared.job(tx, REFRESH, request.activityRefreshId)
        if not 1 <= request.activityRefreshLevel <= len(job.levels):
            fail("unknown refresh level", RpcCode.INVALID_ARGUMENT)
        level = job.levels[request.activityRefreshLevel - 1]
        if REFRESH in document["runs"]:
            fail("somebody is resting already")
        if (level.number > document["levels"][job.id][0] or not shared.satisfied(level.view, tx.snapshot, tx.now_ms)
                or not shared.satisfied(level.unlock, tx.snapshot, tx.now_ms)):
            fail("this refresh level is not open yet")
        idols = shared.choose(tx, request, level, (1, 2, 3), 0)
        for row in idols:
            stamina = shared.stamina(row, tx.now_ms)
            if stamina.points >= stamina.most:
                fail("this idol is not tired")
        facts = tables.REFRESH[job.id, level.number]
        self.context.grants.consume(tx, [Resource(GOLD, "", facts.coins)])
        run = {"id": job.id, "level": level.number, "start": tx.now_ms, "seen": tx.now_ms,
               "finish": tx.now_ms + facts.minutes * _MINUTE_MS,
               "idols": [list(row) for row in zip(request.characterIds, request.costumeIds, request.hairIds)],
               "recovery": facts.stamina + facts.stamina * shared.yell(tx.snapshot, _STAMINA_UP) // 1000}
        shared.begin(tx, document, REFRESH, run)
        tx.emit("refresh_start", character_ids=tuple(request.characterIds))
        self._progress(tx.response.progress, run)

    def _load(self, request, response):
        self._progress(response.progress, self.shared.running(self.shared.read(self.context.read()), REFRESH))

    def _progress(self, progress, run):
        shared = self.shared
        job = shared.jobs[REFRESH][run["id"]]
        level = job.levels[run["level"] - 1]
        progress.activityRefreshId, progress.activityRefreshLevel = job.id, level.number
        progress.activityRefreshName, progress.activityRefreshSubName = shared.text(job.name), shared.text(level.name)
        progress.startTime, progress.finishTime = run["start"], run["finish"]
        progress.requiredMinutes = tables.REFRESH[job.id, level.number].minutes
        progress.recoveryAmount = run["recovery"]  # With the yells: the screen shows its share of this number.
        progress.activityPerformanceId, progress.subGenre = level.stage, tables.genre(level.stage)
        shared.write_idols(progress.characters, run)

    def _shorten(self, tx):
        self._progress(tx.response.progress, self.shared.shorten(tx, REFRESH, (_HOURGLASS,))[1])

    def _finish(self, tx):
        shared = self.shared
        document = shared.open(tx)
        run = shared.running(document, REFRESH)
        if tx.now_ms + CLOCK_TOLERANCE_MS < run["finish"]:
            fail("a refresh cannot end early")
        job = shared.jobs[REFRESH][run["id"]]
        limit = int(self.context.catalog.setting()["activityRefreshOverflowLimitCoefficientPermil"])
        for row in shared.workers(tx, run):
            most = shared.stamina(row, tx.now_ms).most
            rested = min(row.activityStamina + run["recovery"], most * limit // 1000)
            row.activityStamina = max(row.activityStamina, rested)
            # From the end of the rest on, stamina comes back by itself, as captured.
            row.staminaUpdatedTime, row.inActivity = min(run["finish"], tx.now_ms), False
            stamina = shared.stamina(row, tx.now_ms)
            row.activityStamina, row.staminaUpdatedTime = stamina.points, stamina.updated
            if stamina.points >= stamina.most:
                row.staminaUpdatedTime = tx.now_ms
            tx.touch(row)
        del document["runs"][REFRESH]
        shared.gain(tx, document, job, tables.REFRESH_EXP, tx.response.activityLevelProgress)
        shared.store(tx, document)
        shared.write_idols(tx.response.characters, run)
        tx.snapshot.totalCount.activityRefreshCount += 1
        tx.touch(tx.snapshot.totalCount)
        tx.emit("job_finish", job_id=job.id, level=run["level"], character_ids=tuple(row[0] for row in run["idols"]))
