"""The HTTP API.  Run:  uvicorn app.main:create_app --factory"""

from __future__ import annotations

import logging
import shutil
import tempfile
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import List, Optional

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from starlette.exceptions import HTTPException

from . import __version__, audio, batch, report
from .auth import Gate
from .config import Settings
from .errors import ServiceError
from .model import EMBEDDING_DIM, Embedder, cosine

log = logging.getLogger("speaker")

MAX_LABELS_BYTES = 256 * 1024
TMP_PREFIX = "spk-"


def _setup_logging() -> None:
    if not log.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        log.addHandler(handler)
        log.setLevel(logging.INFO)
        log.propagate = False


def create_app(settings: Optional[Settings] = None, embedder: Optional[Embedder] = None, diarizer=None) -> FastAPI:
    _setup_logging()
    settings = settings or Settings.from_env()
    state = {"embedder": embedder, "diarizer": diarizer}

    def get_embedder() -> Embedder:
        if state["embedder"] is None:
            raise ServiceError(503, "model_not_loaded", "the speaker model is not loaded")
        return state["embedder"]

    jobs = batch.Jobs(settings, get_embedder, lambda: state["diarizer"])

    def new_folder() -> Path:
        return Path(tempfile.mkdtemp(prefix=TMP_PREFIX, dir=settings.tmp_dir))

    def save(upload: UploadFile, target: Path) -> Path:
        limit = settings.max_file_mb * 1024 * 1024
        size = 0
        with target.open("wb") as out:
            while chunk := upload.file.read(1024 * 1024):
                size += len(chunk)
                if size > limit:
                    raise ServiceError(413, "too_large", f"a file is larger than {settings.max_file_mb} MB")
                out.write(chunk)
        upload.file.close()  # drops the multipart spool file now
        return target

    def speech(upload: UploadFile, folder: Path, name: str, channel, start, end):
        path = save(upload, folder / name)
        try:
            return audio.load_speech(
                path, channel=channel, start=start, end=end,
                min_speech_seconds=settings.min_speech_seconds, max_seconds=settings.max_audio_seconds,
            )
        finally:
            path.unlink(missing_ok=True)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if not settings.token_sha256:
            log.warning("API_TOKEN_SHA256 is not set (64 hex characters): the /api/v1 routes are off")
        if state["embedder"] is None:
            try:
                from .model import SpeechBrainEmbedder  # noqa: PLC0415

                t = time.monotonic()
                state["embedder"] = SpeechBrainEmbedder(settings.model_dir)
                log.info("model loaded ms=%d", (time.monotonic() - t) * 1000)
            except Exception as e:
                log.error("model failed to load: %s", type(e).__name__)
        if settings.enable_diarization and state["diarizer"] is None:
            from .diarize import PyannoteDiarizer  # noqa: PLC0415

            # Asked for explicitly: starting without it would silently change the scores.
            state["diarizer"] = PyannoteDiarizer(settings.hf_token)
        yield
        jobs.delete_all()

    app = FastAPI(title="Speaker verification", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(Gate, settings=settings)
    app.state.jobs = jobs

    def error(status: int, code: str, detail: str) -> JSONResponse:
        return JSONResponse({"error": code, "detail": detail}, status)

    @app.exception_handler(ServiceError)
    async def on_service_error(_req: Request, e: ServiceError):
        return error(e.status, e.code, e.detail)

    @app.exception_handler(RequestValidationError)
    async def on_bad_request(_req: Request, e: RequestValidationError):
        fields = ", ".join(sorted({str(x["loc"][-1]) for x in e.errors()}))
        return error(400, "bad_request", f"missing or invalid field(s): {fields}")

    @app.exception_handler(HTTPException)
    async def on_http_error(_req: Request, e: HTTPException):
        code = {404: "not_found", 405: "method_not_allowed"}.get(e.status_code, "bad_request")
        return error(e.status_code, code, str(e.detail))

    @app.get("/health")
    def health():
        return {"ok": True, "version": f"speaker-verification/{__version__}", "time": int(time.time()), "model_loaded": state["embedder"] is not None}

    @app.post("/api/v1/embed")
    def embed(
        file: UploadFile = File(...),
        staff_channel: Optional[int] = Form(None),
        staff_start: Optional[float] = Form(None),
        staff_end: Optional[float] = Form(None),
    ):
        model = get_embedder()
        folder = new_folder()
        try:
            wav = speech(file, folder, "a", staff_channel, staff_start, staff_end)
            vector = model.embed(wav)
        finally:
            shutil.rmtree(folder, ignore_errors=True)
        return {"dim": EMBEDDING_DIM, "embedding": [float(x) for x in vector], "speech_seconds": round(len(wav) / audio.SAMPLE_RATE, 2)}

    @app.post("/api/v1/compare")
    def compare(
        file_a: UploadFile = File(...),
        file_b: UploadFile = File(...),
        channel_a: Optional[int] = Form(None),
        channel_b: Optional[int] = Form(None),
        start_a: Optional[float] = Form(None),
        end_a: Optional[float] = Form(None),
        start_b: Optional[float] = Form(None),
        end_b: Optional[float] = Form(None),
    ):
        model = get_embedder()
        folder = new_folder()
        try:
            a = speech(file_a, folder, "a", channel_a, start_a, end_a)
            b = speech(file_b, folder, "b", channel_b, start_b, end_b)
            score = cosine(model.embed(a), model.embed(b))
        finally:
            shutil.rmtree(folder, ignore_errors=True)
        return {
            "score": round(score, 6),
            "same_speaker": score >= settings.threshold,
            "threshold": settings.threshold,
            "speech_seconds": [round(len(x) / audio.SAMPLE_RATE, 2) for x in (a, b)],
        }

    @app.post("/api/v1/batch-report", status_code=202)
    def batch_report(labels: UploadFile = File(...), files: List[UploadFile] = File(...)):
        get_embedder()
        if jobs.busy():
            raise ServiceError(409, "busy", "a batch job is already running")
        if len(files) > settings.max_batch_files:
            raise ServiceError(413, "too_many_files", f"at most {settings.max_batch_files} files")
        raw = labels.file.read(MAX_LABELS_BYTES + 1)
        if len(raw) > MAX_LABELS_BYTES:
            raise ServiceError(413, "too_large", "labels.csv is too large")
        try:
            rows = batch.parse_labels(raw.decode("utf-8-sig"))
        except UnicodeDecodeError:
            raise ServiceError(422, "bad_labels", "labels.csv must be UTF-8") from None
        uploads = {batch.base_name(f.filename or ""): f for f in files}
        if len(uploads) != len(files):
            raise ServiceError(422, "bad_files", "two uploaded files have the same name")
        missing = [x.call_id for x in rows if x.file_name not in uploads]
        if missing:
            raise ServiceError(422, "missing_files", f"no upload for call(s): {', '.join(missing)}")
        folder = new_folder()
        try:
            # Stored under our own names: client file names never become paths.
            stored = {x.file_name: save(uploads[x.file_name], folder / f"{i:04d}") for i, x in enumerate(rows)}
            job = jobs.start(rows, stored, folder)
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        return {"id": job.id, "status": job.status, "calls": job.total}

    @app.get("/api/v1/batch-report/{job_id}")
    def batch_status(job_id: str, format: str = "json"):
        job = jobs.get(job_id)
        if format == "json":
            body = {"id": job.id, "status": job.status, "calls": job.total, "processed": job.processed}
            if job.status == "done":
                body["report"] = job.result
            return body
        if job.status != "done":
            raise ServiceError(409, "not_ready", f"the job is {job.status}")
        if format == "markdown":
            return PlainTextResponse(report.markdown(job.result), media_type="text/markdown; charset=utf-8")
        if format == "histogram" and job.histogram:
            return Response(job.histogram, media_type="image/png")
        raise ServiceError(400, "bad_request", "format must be json, markdown or histogram")

    @app.delete("/api/v1/data")
    def delete_data():
        deleted = jobs.delete_all()
        # Folders left behind by a crash or a killed request.
        leftovers = list(Path(settings.tmp_dir or tempfile.gettempdir()).glob(f"{TMP_PREFIX}*"))
        for folder in leftovers:
            shutil.rmtree(folder, ignore_errors=True)
        log.info("data deleted jobs=%d folders=%d", deleted, len(leftovers))
        return {"ok": True, "jobs_deleted": deleted, "temp_folders_deleted": len(leftovers)}

    return app
