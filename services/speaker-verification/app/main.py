"""The HTTP API.  Run:  uvicorn app.main:create_app --factory

Audio is only ever held in memory. Voiceprints are stored encrypted, per customer, and only after
a valid consent receipt has been checked.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import tempfile
import time
import uuid
from contextlib import asynccontextmanager
from typing import List, Optional

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from starlette.exceptions import HTTPException

from . import __version__, antispoof, audio, batch, challenge, consent as consent_mod, crypto, ramguard, report, store as store_mod, vault
from .antispoof import AasistDetector, Detector
from .asr import Transcriber, WhisperTranscriber
from .auth import Gate, Principal
from .config import Settings
from .customers import CUSTOMER_ID, Customer, Customers
from .errors import ServiceError
from .identify import RESERVED, RETRY, RETRY_AUDIO, average, decide
from .model import Embedder, cosine
from .store import ChallengeRecord, Store, VerificationRecord, VoiceprintRecord
from .vault import Transit, key_name

log = logging.getLogger("speaker")

MAX_LABELS_BYTES = 256 * 1024
MAX_CONSENTS_BYTES = 256 * 1024
MAX_ENROLL_FILES = 20
MAX_CANDIDATES = 10
SPEAKER_REF = re.compile(r"[A-Za-z0-9_-]{1,32}")


def _setup_logging() -> None:
    if not log.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        log.addHandler(handler)
        log.setLevel(logging.INFO)
        log.propagate = False


def create_app(
    settings: Optional[Settings] = None,
    embedder: Optional[Embedder] = None,
    diarizer=None,
    *,
    customers: Optional[Customers] = None,
    transit: Optional[Transit] = None,
    store: Optional[Store] = None,
    shredder: Optional[Transit] = None,
    transcriber: Optional[Transcriber] = None,
    detector: Optional[Detector] = None,
) -> FastAPI:
    _setup_logging()
    settings = settings or Settings.from_env()
    if customers is None:
        customers = Customers.from_file(settings.customers_file) if settings.customers_file else Customers({})
    state = {"embedder": embedder, "diarizer": diarizer, "transit": transit, "store": store, "shredder": shredder, "asr": transcriber, "spoof": detector}

    def get_embedder() -> Embedder:
        if state["embedder"] is None:
            raise ServiceError(503, "model_not_loaded", "the speaker model is not loaded")
        return state["embedder"]

    def get_transcriber() -> Transcriber:
        if state["asr"] is None:
            raise ServiceError(503, "asr_unavailable", "the speech recognition model is not loaded")
        return state["asr"]

    def get_detector() -> Detector:
        if state["spoof"] is None:
            raise ServiceError(503, "antispoof_unavailable", "the spoof detection model is not loaded")
        return state["spoof"]

    def get_transit() -> Transit:
        if state["transit"] is None:
            raise ServiceError(503, "vault_unavailable", "no key service is configured")
        return state["transit"]

    def get_shredder() -> Transit:
        if state["shredder"] is None:
            raise ServiceError(503, "shred_not_configured", "deleting customer keys needs its own Vault credential (VAULT_SHRED_TOKEN)")
        return state["shredder"]

    def get_store() -> Store:
        if state["store"] is None:
            raise ServiceError(503, "store_unavailable", "no voiceprint database is configured")
        return state["store"]

    jobs = batch.Jobs(settings, get_embedder, lambda: state["diarizer"])

    def principal_of(request: Request) -> Principal:
        return request.scope["principal"]

    def customer_of(request: Request) -> Customer:
        p = principal_of(request)
        customer = customers.get(p.customer_id) if p.kind == "customer" else None
        if not customer:
            raise ServiceError(403, "forbidden", "this route needs a customer token")
        return customer

    def speaker_ref(value: str) -> str:
        if not SPEAKER_REF.fullmatch(value or ""):
            raise ServiceError(422, "bad_speaker", "speaker ids are pseudonyms of 1-32 letters, digits, '_' or '-'")
        return value

    def read_upload(upload: UploadFile) -> bytes:
        """The whole upload as bytes, in memory. The framework's spool file is closed straight away."""
        limit = settings.max_file_mb * 1024 * 1024
        data = upload.file.read(limit + 1)
        upload.file.close()
        if len(data) > limit:
            raise ServiceError(413, "too_large", f"a file is larger than {settings.max_file_mb} MB")
        return data

    def check_consent(customer: Customer, jws: Optional[str], speaker: str):
        return consent_mod.check(jws, customer, speaker, max_days=settings.max_consent_days)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if settings.require_ram_temp:
            ramguard.assert_ram_only(tempfile.gettempdir())  # refuses to start: uploads could reach a disk
        if not len(customers) and not settings.admin_token_sha256:
            log.warning("no customers and no admin token configured: the /api/v1 routes are off")
        if state["embedder"] is None:
            try:
                from .model import SpeechBrainEmbedder  # noqa: PLC0415

                t = time.monotonic()
                state["embedder"] = SpeechBrainEmbedder(settings.model_dir)
                log.info("model loaded ms=%d", (time.monotonic() - t) * 1000)
            except Exception as e:
                log.error("model failed to load: %s", type(e).__name__)
        if state["asr"] is None:
            try:
                state["asr"] = WhisperTranscriber(settings.asr_model_dir)
            except Exception as e:
                log.error("speech recognition failed to load: %s", type(e).__name__)
        if state["spoof"] is None:
            try:
                state["spoof"] = AasistDetector(settings.antispoof_model_dir)
            except Exception as e:
                log.error("spoof detection failed to load: %s", type(e).__name__)
        if state["transit"] is None:
            state["transit"] = vault.from_settings(settings)
        if state["shredder"] is None:
            state["shredder"] = vault.shredder_from_settings(settings)
        if state["store"] is None and settings.database_url:
            db = store_mod.PostgresStore(settings.database_url)
            try:
                db.init()
            except ServiceError:
                log.error("the voiceprint database is not reachable at startup")
            state["store"] = db
        if settings.enable_diarization and state["diarizer"] is None:
            from .diarize import PyannoteDiarizer  # noqa: PLC0415

            # Asked for explicitly: starting without it would silently change the scores.
            state["diarizer"] = PyannoteDiarizer(settings.hf_token)
        yield
        jobs.delete_all()

    app = FastAPI(title="Speaker verification", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(Gate, settings=settings, customers=customers)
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

    # ---- Voiceprints: enrol and verify -------------------------------------------------------------------------------
    @app.post("/api/v1/enroll", status_code=201)
    def enroll(
        request: Request,
        file: List[UploadFile] = File(...),  # one or several clips of the same person
        speaker_id: str = Form(...),
        consent: str = Form(""),
        staff_channel: Optional[int] = Form(None),
        staff_start: Optional[float] = Form(None),
        staff_end: Optional[float] = Form(None),
    ):
        customer = customer_of(request)
        speaker = speaker_ref(speaker_id)
        receipt = check_consent(customer, consent, speaker)      # 1. consent, before the audio is looked at
        model, transit, db = get_embedder(), get_transit(), get_store()
        transit.check(key_name(customer.id))                      # 2. fail early if Vault or the key is missing
        if len(file) > MAX_ENROLL_FILES:
            raise ServiceError(413, "too_many_files", f"at most {MAX_ENROLL_FILES} files")
        clips = [audio.prepare(
            read_upload(f), channel=staff_channel, start=staff_start, end=staff_end,
            min_speech_seconds=settings.min_speech_seconds, max_seconds=settings.max_audio_seconds,
        ) for f in file]
        prepared = clips[0]
        vector = model.embed(prepared.speech) if len(clips) == 1 else average([model.embed(c.speech) for c in clips])
        audio_sha256 = prepared.sha256 if len(clips) == 1 else "sha256:" + hashlib.sha256("".join(c.sha256 for c in clips).encode()).hexdigest()
        duration, speech_seconds = sum(c.duration for c in clips), sum(c.speech_seconds for c in clips)
        record_id = uuid.uuid4().hex
        context = crypto.aad(customer.id, record_id, receipt.jti, settings.model_revision)
        sealed = crypto.seal(transit, customer.id, context, vector)   # 3. encrypt; the plaintext key is wiped
        del vector
        db.put(VoiceprintRecord(                                  # 4. store: only ciphertext and non-sensitive facts
            id=record_id, customer_id=customer.id, speaker_ref=speaker, model_revision=settings.model_revision,
            ciphertext=sealed.ciphertext, nonce=sealed.nonce, wrapped_key=sealed.wrapped_key, vault_key=key_name(customer.id),
            audio_sha256=audio_sha256, audio_seconds=round(duration, 2), speech_seconds=round(speech_seconds, 2),
            sample_rate=prepared.sample_rate, consent_jti=receipt.jti, consent_sha256=receipt.sha256, consent_jws=receipt.jws,
            created_at=store_mod.now(),
        ))
        return {"voiceprint_id": record_id, "speaker_id": speaker, "speech_seconds": round(speech_seconds, 2), "consent_id": receipt.jti, "model_revision": settings.model_revision}

    def enrolled(db: Store, customer: Customer, speaker: str) -> VoiceprintRecord:
        record = db.get(customer.id, speaker)
        if record is None:
            raise ServiceError(404, "not_enrolled", "this speaker has no stored voiceprint")
        if record.model_revision != settings.model_revision:
            raise ServiceError(409, "model_changed", "the voiceprint was made with another model version: enrol the speaker again")
        return record

    @app.post("/api/v1/challenge", status_code=201)
    def new_challenge(request: Request, speaker_id: str = Form(...), consent: str = Form("")):
        customer = customer_of(request)
        speaker = speaker_ref(speaker_id)
        check_consent(customer, consent, speaker)
        db = get_store()
        enrolled(db, customer, speaker)
        at = time.time()
        record = ChallengeRecord(uuid.uuid4().hex, customer.id, speaker, challenge.new_digits(), at, at + settings.challenge_ttl_seconds)
        db.add_challenge(record, settings.challenge_limit, settings.challenge_window_seconds)
        return {"challenge_id": record.id, "digits": record.digits, "expires_at": int(record.expires_at), "expires_in": settings.challenge_ttl_seconds}

    @app.post("/api/v1/verify")
    def verify_speaker(
        request: Request,
        file: UploadFile = File(...),
        speaker_id: str = Form(...),
        consent: str = Form(""),
        challenge_id: str = Form(""),
        staff_channel: Optional[int] = Form(None),
        staff_start: Optional[float] = Form(None),
        staff_end: Optional[float] = Form(None),
    ):
        customer = customer_of(request)
        speaker = speaker_ref(speaker_id)
        receipt = check_consent(customer, consent, speaker)
        model, asr, transit, db = get_embedder(), get_transcriber(), get_transit(), get_store()
        detector = get_detector()
        record = enrolled(db, customer, speaker)
        if not challenge_id:
            raise ServiceError(422, "challenge_required", "get a challenge from POST /api/v1/challenge and send its challenge_id")
        # Used up here, before the audio is looked at: one challenge, one attempt, whatever happens next.
        expected = db.use_challenge(challenge_id, customer.id, speaker, time.time())
        transit.check(key_name(customer.id))
        prepared = audio.prepare(
            read_upload(file), channel=staff_channel, start=staff_start, end=staff_end,
            min_speech_seconds=settings.min_speech_seconds, max_seconds=settings.max_audio_seconds,
        )
        if len(prepared.window) > settings.challenge_max_audio_seconds * audio.SAMPLE_RATE:
            raise ServiceError(413, "audio_too_long", f"a challenge recording is at most {settings.challenge_max_audio_seconds:g} seconds")
        try:
            heard = asr.transcribe(prepared.window)
        except Exception as e:  # only the type: the message could quote the speech
            log.error("speech recognition failed: %s", type(e).__name__)
            raise ServiceError(503, "asr_unavailable", "speech recognition failed: ask for a new challenge and try again") from None
        said_it = challenge.matches(heard, expected)
        del heard, expected
        if not said_it:
            return {"passed": False, "reason": "challenge_mismatch", "speaker_id": speaker, "advisory": True}
        try:
            spoofed = antispoof.is_spoof(detector.score(prepared.window), settings.antispoof_threshold)
        except Exception as e:
            log.error("spoof detection failed: %s", type(e).__name__)
            raise ServiceError(503, "antispoof_unavailable", "spoof detection failed: ask for a new challenge and try again") from None
        if spoofed:  # no speaker score, and the stored voiceprint is not even decrypted
            return {"passed": False, "reason": "spoof_detected", "speaker_id": speaker, "advisory": True}
        try:
            fresh = model.embed(prepared.speech)
        except Exception as e:
            log.error("speaker model failed: %s", type(e).__name__)
            raise ServiceError(503, "speaker_model_failed", "speaker matching failed: ask for a new challenge and try again") from None
        context = crypto.aad(customer.id, record.id, record.consent_jti, record.model_revision)
        stored = crypto.open_or_503(transit, customer.id, context, crypto.Sealed(record.ciphertext, record.nonce, record.wrapped_key))
        score = cosine(stored, fresh)                              # the stored voiceprint exists in memory only here
        del stored, fresh
        if not math.isfinite(score):
            raise ServiceError(503, "speaker_model_failed", "speaker matching failed: ask for a new challenge and try again")
        same = score >= settings.threshold
        db.add_verification(VerificationRecord(
            customer_id=customer.id, voiceprint_id=record.id, speaker_ref=speaker, score=round(score, 6), threshold=settings.threshold,
            same_speaker=same, audio_sha256=prepared.sha256, speech_seconds=round(prepared.speech_seconds, 2), consent_jti=receipt.jti,
            model_revision=record.model_revision, created_at=store_mod.now(),
        ))
        # Advisory only: a voice match never approves money or any other sensitive action on its own.
        return {"passed": same, "reason": None if same else "speaker_mismatch",
                "score": round(score, 6), "same_speaker": same, "threshold": settings.threshold, "speaker_id": speaker,
                "speech_seconds": round(prepared.speech_seconds, 2), "advisory": True}

    @app.post("/api/v1/identify")
    def identify_speaker(
        request: Request,
        file: UploadFile = File(...),
        consents: str = Form(...),
        staff_channel: Optional[int] = Form(None),
        staff_start: Optional[float] = Form(None),
        staff_end: Optional[float] = Form(None),
    ):
        """One result for one recording. `consents` names the candidates: {speaker_id: consent receipt}."""
        customer = customer_of(request)
        try:
            receipts = json.loads(consents) if len(consents) <= MAX_CONSENTS_BYTES else None
        except ValueError:
            receipts = None
        if not isinstance(receipts, dict) or not 1 <= len(receipts) <= MAX_CANDIDATES:
            raise ServiceError(422, "bad_consents", "consents must be a JSON object of 1 to 10 speakers: { \"speaker_id\": \"<consent receipt>\" }")
        names = [speaker_ref(s) for s in receipts]
        if len({s.upper() for s in names}) != len(names) or any(s.upper() in RESERVED for s in names):
            raise ServiceError(422, "bad_speaker", "speaker ids must differ without regard to case and must not be a result word")
        for speaker in names:  # every candidate needs consent, before the audio is looked at
            receipt = receipts[speaker]
            check_consent(customer, receipt if isinstance(receipt, str) else "", speaker)
        transit, db = get_transit(), get_store()
        records = {s: enrolled(db, customer, s) for s in names}
        transit.check(key_name(customer.id))

        def result(value: str):
            return {"result": value, "advisory": True}  # never enough on its own to approve anything

        try:
            prepared = audio.prepare(
                read_upload(file), channel=staff_channel, start=staff_start, end=staff_end,
                min_speech_seconds=settings.min_speech_seconds, max_seconds=settings.max_audio_seconds,
            )
        except ServiceError as e:
            if e.code in RETRY_AUDIO:
                return result(RETRY)
            raise
        if len(prepared.window) > settings.challenge_max_audio_seconds * audio.SAMPLE_RATE:
            raise ServiceError(413, "audio_too_long", f"at most {settings.challenge_max_audio_seconds:g} seconds")
        if state["spoof"] is None or state["embedder"] is None:
            return result(RETRY)

        def voiceprints():
            out = {}
            for speaker, record in records.items():
                context = crypto.aad(customer.id, record.id, record.consent_jti, record.model_revision)
                out[speaker] = crypto.open_or_503(transit, customer.id, context, crypto.Sealed(record.ciphertext, record.nonce, record.wrapped_key))
            return out

        return result(decide(prepared, detector=state["spoof"], embedder=state["embedder"], voiceprints=voiceprints,
                             spoof_threshold=settings.antispoof_threshold, speaker_threshold=settings.threshold))

    @app.delete("/api/v1/speakers/{speaker_id}")
    def delete_speaker(request: Request, speaker_id: str):
        customer = customer_of(request)
        return {"ok": True, "records_deleted": get_store().delete_speaker(customer.id, speaker_ref(speaker_id))}

    @app.delete("/api/v1/customers/{customer_id}")
    def delete_customer(request: Request, customer_id: str):
        """Crypto-shredding: the customer's Vault key is deleted first, so every stored voiceprint
        (and every backup of one) becomes unreadable for good, then the rows are removed."""
        if principal_of(request).kind != "admin":
            raise ServiceError(403, "forbidden", "this route needs the admin token")
        if not CUSTOMER_ID.fullmatch(customer_id):
            raise ServiceError(422, "bad_customer", "not a valid customer id")
        key_deleted = get_shredder().delete_key(key_name(customer_id))
        return {"ok": True, "key_deleted": key_deleted, "records_deleted": get_store().delete_customer(customer_id)}

    # ---- Comparing two recordings (no voiceprint is stored) -----------------------------------------------------------
    @app.post("/api/v1/compare")
    def compare(
        request: Request,
        file_a: UploadFile = File(...),
        file_b: UploadFile = File(...),
        speaker_a: str = Form(...),
        speaker_b: str = Form(...),
        consent_a: str = Form(""),
        consent_b: str = Form(""),
        channel_a: Optional[int] = Form(None),
        channel_b: Optional[int] = Form(None),
        start_a: Optional[float] = Form(None),
        end_a: Optional[float] = Form(None),
        start_b: Optional[float] = Form(None),
        end_b: Optional[float] = Form(None),
    ):
        customer = customer_of(request)
        ref_a, ref_b = speaker_ref(speaker_a), speaker_ref(speaker_b)
        check_consent(customer, consent_a, ref_a)
        check_consent(customer, consent_b, ref_b)
        model = get_embedder()
        limits = dict(min_speech_seconds=settings.min_speech_seconds, max_seconds=settings.max_audio_seconds)
        a = audio.prepare(read_upload(file_a), channel=channel_a, start=start_a, end=end_a, **limits)
        b = audio.prepare(read_upload(file_b), channel=channel_b, start=start_b, end=end_b, **limits)
        score = cosine(model.embed(a.speech), model.embed(b.speech))
        return {
            "score": round(score, 6),
            "same_speaker": score >= settings.threshold,
            "threshold": settings.threshold,
            "speech_seconds": [round(a.speech_seconds, 2), round(b.speech_seconds, 2)],
        }

    # ---- Batch report ---------------------------------------------------------------------------------------------------
    @app.post("/api/v1/batch-report", status_code=202)
    def batch_report(request: Request, labels: UploadFile = File(...), consents: UploadFile = File(...), files: List[UploadFile] = File(...)):
        customer = customer_of(request)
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
        try:
            receipts = json.loads(consents.file.read(MAX_CONSENTS_BYTES + 1) or b"null")
        except ValueError:
            receipts = None
        if not isinstance(receipts, dict):
            raise ServiceError(422, "bad_consents", "consents must be a JSON object: { \"staff_01\": \"<consent receipt>\", ... }")
        # Every speaker needs valid consent, or nothing is processed.
        problems = []
        for staff in sorted({x.staff_id for x in rows}):
            try:
                check_consent(customer, receipts.get(staff), staff)
            except ServiceError as e:
                problems.append(f"{staff}: {e.code}")
        if problems:
            raise ServiceError(403, "consent_invalid", "no processing was done; " + "; ".join(problems))
        uploads = {batch.base_name(f.filename or ""): f for f in files}
        if len(uploads) != len(files):
            raise ServiceError(422, "bad_files", "two uploaded files have the same name")
        missing = [x.call_id for x in rows if x.file_name not in uploads]
        if missing:
            raise ServiceError(422, "missing_files", f"no upload for call(s): {', '.join(missing)}")
        job = jobs.start(customer.id, rows, {x.file_name: read_upload(uploads[x.file_name]) for x in rows})
        return {"id": job.id, "status": job.status, "calls": job.total}

    @app.get("/api/v1/batch-report/{job_id}")
    def batch_status(request: Request, job_id: str, format: str = "json"):
        job = jobs.get(job_id, customer_of(request).id)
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
    def delete_data(request: Request):
        """Forgets batch jobs and reports: a customer's own, or every customer's for the admin."""
        p = principal_of(request)
        deleted = jobs.delete_all(None if p.kind == "admin" else p.customer_id)
        log.info("data deleted jobs=%d", deleted)
        return {"ok": True, "jobs_deleted": deleted}

    return app

