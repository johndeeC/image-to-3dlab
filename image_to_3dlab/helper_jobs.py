"""The Mac's book of helper machines: who is paired, and the one job each is doing.

A helper asks "any work?" and is handed a job (docs/helper.md). This module is the Mac's
memory of that: the helpers and their keys (kept in `output/.helpers.json`, owner-only, a
dotfile so the studio never serves it), and each job from offer to result. It opens no socket;
`viewer/helper_api.py` is the door, and calls in here once a request's signature has checked out.

A job goes: offered (nobody has taken it) -> handed (the helper was told) -> running (it
said it started) -> returning (files are coming back) -> done. Or it ends as error,
cancelled or lost. An ended job takes nothing more: a late file for it is refused.

Losing touch is by the clock, and the clock is passed in so the tests need not wait:
`NOT_ANSWERING_SECONDS` of silence shows "stopped answering", `LOST_SECONDS` ends the job as
lost. A lost job is never run again by itself; the studio asks.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from image_to_3dlab import helper_auth, helper_engines

NOT_ANSWERING_SECONDS = 60
LOST_SECONDS = 180
PAIR_SECONDS = 600              # a key nobody typed in within ten minutes stops working
MAX_HELPERS = 8
ACTIVE = ("offered", "handed", "running", "returning")
ERROR_LIMIT = 300
KEPT_JOBS = 20                  # ended jobs remembered, so a late call for one still gets "gone"


class Busy(RuntimeError):
    """The helper already has a job."""


class Gone(RuntimeError):
    """The job is not this helper's to work on any more (cancelled, lost, ended, unknown).
    The helper stops and uploads nothing."""


@dataclass
class Helper:
    id: str
    name: str
    key: str
    added: float
    paired: bool = False
    platform: str = "other"
    system: str = "other"
    engines: tuple[str, ...] = ()
    last_heard: float | None = None       # this run of the studio only; not saved


@dataclass
class HelperJob:
    id: str
    helper: str
    helper_name: str
    engine: str
    options: dict[str, Any]
    inputs: dict[str, bytes]
    created: float
    state: str = "offered"
    step: int = 0
    total: int = 0
    results: dict[str, bytes] = field(default_factory=dict)
    seconds: float | None = None          # how long the helper says the engine took
    error: str = ""
    ended: float | None = None


def plain_error(text: Any) -> str:
    """The helper's own words for what went wrong, made safe to show: one line, short."""
    clean = "".join(c if c.isprintable() else " " for c in str(text or ""))
    return " ".join(clean.split())[:ERROR_LIMIT] or "It did not say why."


class Board:
    def __init__(self, path: Path | None = None, now: Callable[[], float] = time.time):
        self.path = path
        self.now = now
        self.cond = threading.Condition()
        self.helpers: dict[str, Helper] = {}
        self.jobs: dict[str, HelperJob] = {}
        self.listen = False
        self._woken = 0
        self._load()

    # ------------------------------------------------------------------ kept on disk
    def _load(self) -> None:
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8")) if self.path else {}
        except (OSError, ValueError):
            saved = {}
        if not isinstance(saved, dict):
            return
        self.listen = saved.get("listen") is True
        for row in saved.get("helpers") or []:
            try:
                key = helper_auth.clean_key(row["key"])
                helper = Helper(id=helper_auth.helper_id(key), name=helper_engines.plain_name(row.get("name")),
                                key=key, added=float(row.get("added") or 0), paired=row.get("paired") is True,
                                platform=helper_engines.one_of(row.get("platform"), helper_engines.PLATFORMS),
                                system=helper_engines.one_of(row.get("system"), helper_engines.SYSTEMS),
                                engines=tuple(e for e in row.get("engines") or [] if e in helper_engines.ENGINES))
            except (KeyError, TypeError, ValueError):
                continue                    # a damaged row is a helper to pair again, not a crash
            self.helpers[helper.id] = helper

    def _save(self) -> None:
        if self.path is None:
            return
        rows = [{"name": h.name, "key": h.key, "added": h.added, "paired": h.paired, "platform": h.platform,
                 "system": h.system, "engines": list(h.engines)} for h in self.helpers.values()]
        text = json.dumps({"listen": self.listen, "helpers": rows}, indent=2)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(f"{self.path.name}.{uuid.uuid4().hex}.tmp")
        try:
            # owner-only from the first byte: the keys are in here
            fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(text)
            os.replace(temporary, self.path)
        finally:
            temporary.unlink(missing_ok=True)

    def _prune(self) -> None:
        late = [h.id for h in self.helpers.values() if not h.paired and self.now() - h.added > PAIR_SECONDS]
        for helper_id in late:
            del self.helpers[helper_id]
        if late:
            self._save()

    # ------------------------------------------------------------------ helpers
    def set_listen(self, on: bool) -> None:
        with self.cond:
            self.listen = bool(on)
            self._save()

    def add(self, name: str = "") -> tuple[dict[str, Any], str]:
        """A new helper waiting to be paired. The key comes back this once and is never given again."""
        with self.cond:
            self._prune()
            if len(self.helpers) >= MAX_HELPERS:
                raise ValueError(f"There are {MAX_HELPERS} helpers already. Forget one first.")
            key = helper_auth.new_key()
            helper = Helper(helper_auth.helper_id(key), helper_engines.plain_name(name, "New helper"), key, self.now())
            self.helpers[helper.id] = helper
            self._save()
            return self._public(helper), key

    def forget(self, helper_id: str) -> bool:
        """Its key stops working at once, and a job it had ends."""
        with self.cond:
            helper = self.helpers.pop(helper_id, None)
            if helper is None:
                return False
            for job in self.jobs.values():
                if job.helper == helper_id and job.state in ACTIVE:
                    self._end(job, "error", f"{helper.name} was forgotten. Nothing was saved.")
            self._save()
            self.cond.notify_all()
            return True

    def key_for(self, helper_id: str) -> str | None:
        with self.cond:
            self._prune()
            helper = self.helpers.get(helper_id)
            return helper.key if helper else None

    def pair(self, helper_id: str, *, pair: bool, name: Any, platform: Any, system: Any, engines: Any) -> dict[str, Any]:
        """The helper's hello. `pair` is its first one, made by `lab helper pair`: a key pairs
        once, so a second computer that got hold of it cannot take the first one's place."""
        with self.cond:
            helper = self.helpers[helper_id]
            if pair and helper.paired:
                raise ValueError("already paired")
            if not pair and not helper.paired:
                raise ValueError("not paired")
            if pair:
                helper.paired = True
                helper.name = helper_engines.plain_name(name, helper.name)
            helper.platform = helper_engines.one_of(platform, helper_engines.PLATFORMS)
            helper.system = helper_engines.one_of(system, helper_engines.SYSTEMS)
            self._heard(helper, engines)
            self._save()
            self.cond.notify_all()
            return self._public(helper)

    def heard(self, helper_id: str, engines: Any = None) -> None:
        with self.cond:
            helper = self.helpers.get(helper_id)
            if helper is not None:
                self._heard(helper, engines)

    def _heard(self, helper: Helper, engines: Any = None) -> None:
        helper.last_heard = self.now()
        if isinstance(engines, list):
            # what it says it has installed; an id this Mac does not know is dropped
            helper.engines = tuple(e for e in helper_engines.ENGINES if e in engines)

    def connected(self, helper: Helper) -> bool:
        return (helper.paired and helper.last_heard is not None
                and self.now() - helper.last_heard < NOT_ANSWERING_SECONDS)

    def _job_of(self, helper_id: str) -> HelperJob | None:
        return next((j for j in self.jobs.values() if j.helper == helper_id and j.state in ACTIVE), None)

    def _public(self, helper: Helper) -> dict[str, Any]:
        job = self._job_of(helper.id)
        state = "waiting" if not helper.paired else "connected" if self.connected(helper) else "away"
        return {"id": helper.id, "name": helper.name, "paired": helper.paired, "state": state,
                "platform": helper.platform, "system": helper.system, "engines": list(helper.engines),
                "busy": job is not None}

    def listing(self) -> list[dict[str, Any]]:
        """Every helper, without its key."""
        with self.cond:
            self._prune()
            return [self._public(h) for h in self.helpers.values()]

    # ------------------------------------------------------------------ a job, from the studio's side
    def offer(self, helper_id: str, engine_id: str, options: dict[str, Any],
              inputs: dict[str, bytes] | None = None) -> HelperJob:
        """Put one job up for `helper_id`. Checked here with the rules the helper will check it
        with again. ValueError says, in words for the person, why it cannot go there."""
        inputs = dict(inputs or {})
        with self.cond:
            helper = self.helpers.get(helper_id)
            if helper is None or not helper.paired:
                raise ValueError("That helper is not paired with this Mac.")
            engine = helper_engines.engine_named(engine_id)
            if not self.connected(helper):
                raise ValueError(f"{helper.name} is not connected. On that computer, run: lab helper")
            if engine.id not in helper.engines:
                raise ValueError(f"{helper.name} does not have {engine.label} installed. "
                                 "Install it there, on that computer's own Setup page.")
            if self._job_of(helper_id) is not None:
                raise Busy(f"{helper.name} is busy with another job.")
            job = HelperJob(uuid.uuid4().hex, helper_id, helper.name, engine.id, {}, inputs, self.now())
            checked = helper_engines.check_job(self._wire(job, options))
            job.options = checked["options"]
            ended = [j.id for j in self.jobs.values() if j.state not in ACTIVE]
            for old in ended[:-KEPT_JOBS]:
                del self.jobs[old]
            self.jobs[job.id] = job
            self.cond.notify_all()
            return job

    @staticmethod
    def _wire(job: HelperJob, options: dict[str, Any] | None = None) -> dict[str, Any]:
        return {"id": job.id, "engine": job.engine, "options": job.options if options is None else options,
                "inputs": {name: {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
                           for name, data in job.inputs.items()}}

    def cancel(self, job_id: str) -> bool:
        """Final at once on this side. The helper learns of it in the answer to its next call."""
        with self.cond:
            job = self.jobs.get(job_id)
            if job is None or job.state not in ACTIVE:
                return False
            self._end(job, "cancelled")
            self.cond.notify_all()
            return True

    def collect(self, job: HelperJob) -> dict[str, bytes]:
        """A finished job's result files, handed over once: the book does not keep a second
        copy of a picture in memory for as long as the studio runs."""
        with self.cond:
            results, job.results = job.results, {}
            return results

    def _end(self, job: HelperJob, state: str, error: str = "") -> None:
        job.state, job.error, job.ended = state, error, self.now()
        job.inputs = {}                     # nothing reads them again
        if state != "done":
            job.results = {}

    def quiet(self, job: HelperJob) -> float:
        """Seconds since the helper was last heard (or since the job was offered, if later)."""
        helper = self.helpers.get(job.helper)
        heard = helper.last_heard if helper and helper.last_heard is not None else 0.0
        return self.now() - max(heard, job.created)

    def tick(self) -> None:
        """Mark as lost every job whose helper has been silent too long."""
        with self.cond:
            changed = False
            for job in self.jobs.values():
                if job.state in ACTIVE and self.quiet(job) >= LOST_SECONDS:
                    self._end(job, "lost", f"Lost touch with {job.helper_name}. Nothing was saved.")
                    changed = True
            if changed:
                self.cond.notify_all()

    def words(self, job: HelperJob) -> str:
        """The one line the studio shows for this job."""
        name = job.helper_name
        with self.cond:
            if job.state == "lost":
                return f"Lost touch with {name}. Nothing was saved."
            if job.state in ("error", "cancelled"):
                return job.error or "Cancelled."
            if job.state == "done":
                return "Done"
            if self.quiet(job) >= NOT_ANSWERING_SECONDS:
                return f"{name} stopped answering"
            if job.state in ("offered", "handed"):
                return f"Waiting for {name}"
            if job.state == "returning":
                return "Bringing the files back"
            # before its first step the engine is loading its model: "step 0 of 8" says less than "starting"
            return f"On {name}: step {job.step} of {job.total}" if job.total and job.step else f"On {name}: starting"

    def wait(self, timeout: float) -> None:
        """Until something changes or `timeout` real seconds pass, whichever is first."""
        with self.cond:
            self.cond.wait(timeout)

    def wake(self) -> None:
        """Send every held "any work?" call home empty (the listener is closing)."""
        with self.cond:
            self._woken += 1
            self.cond.notify_all()

    # ------------------------------------------------------------------ a job, from the helper's side
    def claim(self, helper_id: str, wait_seconds: float = 0.0) -> dict[str, Any] | None:
        """The helper's "any work?". Held up to `wait_seconds` (real time), then None.

        A helper only asks when it has nothing to do. So if the book says it has a job:
        one it was handed but never started is handed again (the answer was lost on the way),
        and one it had started is lost. It is not run again by itself."""
        deadline = time.monotonic() + max(0.0, wait_seconds)
        with self.cond:
            woken = self._woken
            while True:
                job = self._job_of(helper_id)
                if job is not None and job.state in ("running", "returning"):
                    self._end(job, "lost", f"Lost touch with {job.helper_name}. Nothing was saved.")
                    self.cond.notify_all()
                    job = None
                if job is not None:
                    job.state = "handed"
                    self.cond.notify_all()
                    return self._wire(job)
                remaining = deadline - time.monotonic()
                if remaining <= 0 or woken != self._woken or helper_id not in self.helpers:
                    return None
                self.cond.wait(remaining)

    def _mine(self, helper_id: str, job_id: str) -> HelperJob:
        job = self.jobs.get(job_id)
        if job is None or job.helper != helper_id:
            raise Gone("unknown")
        if job.state not in ACTIVE:
            raise Gone(job.state)
        return job

    def progress(self, helper_id: str, job_id: str, step: Any, total: Any) -> None:
        with self.cond:
            job = self._mine(helper_id, job_id)
            if job.state in ("offered", "handed"):
                job.state = "running"
            if all(isinstance(v, int) and not isinstance(v, bool) for v in (step, total)) and 0 <= step <= total <= 10_000:
                job.step, job.total = step, total
            self.cond.notify_all()

    def input(self, helper_id: str, job_id: str, slot: str) -> bytes:
        with self.cond:
            job = self._mine(helper_id, job_id)
            helper_engines.ENGINES[job.engine].slot(slot, result=False)
            return job.inputs[slot]

    def result_limit(self, helper_id: str, job_id: str, slot: str) -> int:
        """The most bytes `slot` may hold, said before a byte of it is read."""
        with self.cond:
            job = self._mine(helper_id, job_id)
            return helper_engines.ENGINES[job.engine].slot(slot, result=True).max_bytes

    def result(self, helper_id: str, job_id: str, slot: str, data: bytes) -> None:
        """One result file. The slot is one of the engine's own; the content must be what
        the slot says (a PNG that opens, a record that reads)."""
        with self.cond:
            job = self._mine(helper_id, job_id)
            kind = helper_engines.ENGINES[job.engine].slot(slot, result=True)
        helper_engines.check_content(kind, data)        # decoding a picture: not under the lock
        with self.cond:
            job = self._mine(helper_id, job_id)         # it may have been cancelled meanwhile
            job.results[slot] = data
            job.state = "returning"
            self.cond.notify_all()

    def finish(self, helper_id: str, job_id: str, report: Any) -> None:
        """The helper's last word on a job: every result named with its size and SHA-256, or why
        it failed. The sizes and hashes are checked against what actually arrived."""
        with self.cond:
            job = self._mine(helper_id, job_id)
            name = job.helper_name
            if not isinstance(report, dict) or report.get("ok") is not True:
                why = plain_error(report.get("error") if isinstance(report, dict) else "")
                self._end(job, "error", f"{name} could not do it: {why}")
            else:
                engine = helper_engines.ENGINES[job.engine]
                named = report.get("results")
                whole = isinstance(named, dict) and set(named) == set(job.results) == {s.name for s in engine.results}
                for slot, data in job.results.items() if whole else ():
                    claim = named[slot] if isinstance(named[slot], dict) else {}
                    sha = hashlib.sha256(data).hexdigest()
                    if claim.get("size") != len(data) or not helper_auth.same(str(claim.get("sha256") or ""), sha):
                        whole = False
                if whole:
                    seconds = report.get("seconds")
                    if isinstance(seconds, (int, float)) and not isinstance(seconds, bool) and 0 <= seconds < 86_400:
                        job.seconds = float(seconds)
                    self._end(job, "done")
                else:
                    self._end(job, "error", f"The files from {name} did not arrive whole. Nothing was saved.")
            self.cond.notify_all()
