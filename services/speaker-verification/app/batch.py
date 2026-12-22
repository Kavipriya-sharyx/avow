"""labels.csv parsing and the background batch job.

One job runs at a time. The uploaded audio is held in memory only and dropped call by call as it
is processed; embeddings are local variables of the job; only the report (scores) is kept, in
memory. Nothing is written to disk.
"""

from __future__ import annotations

import csv
import io
import logging
import re
import secrets
import threading
import time
from dataclasses import dataclass, field
from pathlib import PurePosixPath, PureWindowsPath
from typing import Callable, Dict, List, Optional

from . import audio, report, scoring
from .config import Settings
from .errors import ServiceError

log = logging.getLogger("speaker")

REQUIRED = ("call_id", "file_path", "staff_id")
CALL_ID = re.compile(r"[A-Za-z0-9_.-]{1,64}")
STAFF_ID = re.compile(r"[A-Za-z0-9_-]{1,32}")


@dataclass(frozen=True)
class Label:
    call_id: str
    file_name: str
    staff_id: str
    channel: Optional[int] = None
    start: Optional[float] = None
    end: Optional[float] = None


def base_name(path: str) -> str:
    """The file name of a Windows or Unix path."""
    return PurePosixPath(PureWindowsPath(path).as_posix()).name


def parse_labels(text: str) -> List[Label]:
    def bad(detail: str) -> ServiceError:
        return ServiceError(422, "bad_labels", detail)

    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    missing = [c for c in REQUIRED if c not in (reader.fieldnames or [])]
    if missing:
        raise bad(f"labels.csv is missing the column(s): {', '.join(missing)}")
    labels: List[Label] = []
    for line, row in enumerate(reader, start=2):
        value = {k: (v or "").strip() for k, v in row.items() if k}
        if not any(value.values()):
            continue
        if not CALL_ID.fullmatch(value.get("call_id", "")):
            raise bad(f"line {line}: call_id must be 1-64 letters, digits, '.', '_' or '-'")
        if not STAFF_ID.fullmatch(value.get("staff_id", "")):
            raise bad(f"line {line}: staff_id must be a pseudonym such as staff_01")
        if not value.get("file_path"):
            raise bad(f"line {line}: file_path is empty")
        try:
            channel = int(value["staff_channel"]) if value.get("staff_channel") else None
            start = float(value["staff_start"]) if value.get("staff_start") else None
            end = float(value["staff_end"]) if value.get("staff_end") else None
        except ValueError:
            raise bad(f"line {line}: staff_channel must be a whole number, staff_start and staff_end seconds") from None
        if any(x is not None and not 0 <= x < 1e7 for x in (start, end)) or (start is not None and end is not None and end <= start):
            raise bad(f"line {line}: staff_start / staff_end are not a valid time range")
        labels.append(Label(value["call_id"], base_name(value["file_path"]), value["staff_id"], channel, start, end))
    if not labels:
        raise bad("labels.csv has no rows")
    if len({x.call_id for x in labels}) != len(labels):
        raise bad("call_id values must be unique")
    if len({x.file_name for x in labels}) != len(labels):
        raise bad("every row needs its own file (file names must be unique)")
    return labels


def speech_for_call(data: bytes, label: Label, settings: Settings, diarizer) -> tuple:
    """(speech, note). A mono call without a time window may hold both speakers, so it is skipped."""
    samples, rate = audio.read_audio(data, settings.max_audio_seconds)
    mono = samples.shape[1] == 1
    wav = audio.resample(audio.select_channel(samples, label.channel), rate)
    note = ""
    if mono and label.start is None and label.end is None:
        if not settings.allow_mono_whole_file:
            raise ServiceError(422, "mono_without_segment", "mono call: give staff_start / staff_end in labels.csv")
        note = "mono, whole file used: may contain other speakers"
    elif mono and diarizer is not None:
        from .diarize import staff_only  # noqa: PLC0415

        wav = staff_only(wav, diarizer.turns(wav), label.start, label.end)
        note = "diarized"
    else:
        wav = audio.cut_segment(wav, label.start, label.end)
    return audio.require_speech(audio.trim_silence(wav), settings.min_speech_seconds), note


@dataclass
class Job:
    id: str
    customer_id: str
    total: int
    files: Dict[str, bytes]
    status: str = "running"  # running | done | failed
    processed: int = 0
    result: Optional[dict] = None
    histogram: Optional[bytes] = None
    cancel: threading.Event = field(default_factory=threading.Event)
    thread: Optional[threading.Thread] = None


class Jobs:
    def __init__(self, settings: Settings, get_embedder: Callable, get_diarizer: Callable):
        self.settings = settings
        self.get_embedder = get_embedder
        self.get_diarizer = get_diarizer
        self.jobs: Dict[str, Job] = {}
        self.lock = threading.Lock()

    def busy(self) -> bool:
        return any(j.status == "running" for j in self.jobs.values())

    def start(self, customer_id: str, labels: List[Label], files: Dict[str, bytes]) -> Job:
        """files maps a label's file name to the uploaded bytes. The job owns (and drops) them."""
        with self.lock:
            if self.busy():
                raise ServiceError(409, "busy", "a batch job is already running")
            job = Job(secrets.token_urlsafe(12), customer_id, len(labels), files)
            self.jobs[job.id] = job
        job.thread = threading.Thread(target=self._run, args=(job, labels), daemon=True)
        job.thread.start()
        return job

    def get(self, job_id: str, customer_id: str) -> Job:
        job = self.jobs.get(job_id)
        if not job or job.customer_id != customer_id:
            raise ServiceError(404, "not_found", "no such job (it may have been deleted or the service restarted)")
        return job

    def _run(self, job: Job, labels: List[Label]) -> None:
        began = time.monotonic()
        embeddings: Dict = {}
        calls, skipped = [], []
        try:
            embedder, diarizer = self.get_embedder(), self.get_diarizer()
            for label in labels:
                if job.cancel.is_set():
                    return
                t = time.monotonic()
                data = job.files.pop(label.file_name)
                try:
                    wav, note = speech_for_call(data, label, self.settings, diarizer)
                    embeddings[label.call_id] = embedder.embed(wav)
                    calls.append({"call_id": label.call_id, "staff_id": label.staff_id, "speech_seconds": round(len(wav) / audio.SAMPLE_RATE, 2), "note": note})
                    outcome = "ok"
                except ServiceError as e:
                    skipped.append({"call_id": label.call_id, "reason": e.code, "detail": e.detail})
                    outcome = e.code
                except Exception as e:  # one broken call must not lose the others
                    skipped.append({"call_id": label.call_id, "reason": "processing_error", "detail": type(e).__name__})
                    outcome = f"processing_error {type(e).__name__}"
                finally:
                    del data
                job.processed += 1
                log.info("job=%s call=%s result=%s ms=%d", job.id, label.call_id, outcome, (time.monotonic() - t) * 1000)
            staff = {x.call_id: x.staff_id for x in labels}
            result = report.build(scoring.all_pairs(staff, embeddings), calls, skipped, self.settings.threshold)
            job.histogram = report.histogram_png(result)
            job.result = result
            job.status = "done"
        except Exception as e:
            job.status = "failed"
            log.error("job=%s failed %s", job.id, type(e).__name__)
        finally:
            embeddings.clear()
            job.files.clear()
            log.info("job=%s status=%s ms=%d", job.id, "cancelled" if job.cancel.is_set() else job.status, (time.monotonic() - began) * 1000)

    def delete_all(self, customer_id: Optional[str] = None, timeout: float = 60.0) -> int:
        """Stops jobs (one customer's, or all of them for None), waits for them, forgets their reports."""
        with self.lock:
            picked = [j for j in self.jobs.values() if customer_id is None or j.customer_id == customer_id]
            for j in picked:
                del self.jobs[j.id]
        for job in picked:
            job.cancel.set()
        for job in picked:
            if job.thread:
                job.thread.join(timeout)
                if job.thread.is_alive():
                    with self.lock:
                        self.jobs[job.id] = job  # still holds audio: keep it visible
                    raise ServiceError(503, "still_running", "a job did not stop in time, try again")
            job.result = job.histogram = None
            job.files.clear()
        return len(picked)
