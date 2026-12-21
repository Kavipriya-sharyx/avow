# Speaker verification (ECAPA-TDNN)

A small FastAPI service that compares voices with `speechbrain/spkrec-ecapa-voxceleb` on CPU, and
reports same-speaker vs different-speaker scores over a set of recorded test calls.

**Voice recordings and embeddings are biometric data.** Never commit them, never log them, and
delete them after the test.

## Run it (Windows PowerShell, from this folder)

```powershell
# 1. Make a token. Keep the token; only its SHA-256 goes into .env.
Copy-Item .env.example .env
python -c "import secrets,hashlib; t=secrets.token_urlsafe(32); print('token:', t); print('API_TOKEN_SHA256=' + hashlib.sha256(t.encode()).hexdigest())"
notepad .env            # paste the API_TOKEN_SHA256 value
$env:API_TOKEN = "<the token>"

# 2. Build and start (127.0.0.1:8791 only)
docker compose up -d --build
curl.exe http://127.0.0.1:8791/health

# 3. Compare two files
curl.exe -H "Authorization: Bearer $env:API_TOKEN" -F file_a=@a.wav -F file_b=@b.wav http://127.0.0.1:8791/api/v1/compare

# 4. Report over many calls (see below)
python scripts/run_batch.py data/labels.csv --delete

# 5. Afterwards
python scripts/purge.py --local --no-server   # removes data/ (recordings and reports)
docker compose down
```

On macOS or Linux use `export API_TOKEN=...`, `cp` and `curl`.

## Labelling the calls

Put the recordings and `labels.csv` in `data/` (ignored by git). Start from `labels.example.csv`;
`file_path` is relative to the folder of `labels.csv`.

| Column | Needed | Meaning |
|---|---|---|
| `call_id` | yes | Unique; letters, digits, `.`, `_`, `-` |
| `file_path` | yes | WAV, FLAC, OGG or MP3 (not M4A: convert it first) |
| `staff_id` | yes | A pseudonym such as `staff_01`, never a name |
| `staff_channel` | stereo | `0` = left, `1` = right. Never guessed |
| `staff_start`, `staff_end` | mono | Seconds where the staff member speaks |

A mono call without a time window may contain both speakers, so it is skipped
(`mono_without_segment`). If your mono files hold only the staff member, set
`ALLOW_MONO_WHOLE_FILE=true`.

Each staff member needs at least two usable calls, and there must be at least two staff members.
Get consent from **everyone** audible on a recording, not only the staff member.

## API

Everything except `/health` needs `Authorization: Bearer <token>`. Without a configured hash those
routes answer 404. Five wrong tokens from one address block it for 15 minutes. Errors are
`{"error": "...", "detail": "..."}`.

| Route | Form fields | Returns |
|---|---|---|
| `GET /health` | | `{ok, version, time, model_loaded}` |
| `POST /api/v1/embed` | `file`, optional `staff_channel`, `staff_start`, `staff_end` | 192-number embedding |
| `POST /api/v1/compare` | `file_a`, `file_b`, optional `channel_a/b`, `start_a/b`, `end_a/b` | `score`, `same_speaker`, `threshold`, `speech_seconds` |
| `POST /api/v1/batch-report` | `labels` (the CSV), `files` (one per row, matched by file name) | job `id` (202) |
| `GET /api/v1/batch-report/{id}` | `?format=json` (default), `markdown`, `histogram` | progress, then the report |
| `DELETE /api/v1/data` | | stops jobs, deletes reports and temp files |

`/embed` returns biometric data: do not save its output unless you have to.

## What is kept, and where

| Data | Where | Gone when |
|---|---|---|
| Uploaded audio | memory-only `/tmp` in the container | processed, or `DELETE` |
| Embeddings | process memory | the request or job ends |
| Reports (scores, call and staff IDs) | process memory | `DELETE` or restart |
| Saved report files | `data/reports/` on your machine | `purge.py --local` |
| Logs | call IDs, job IDs, routes, timings | log rotation (3 × 10 MB) |

## Audio processing

The chosen channel is resampled to 16 kHz mono, then cut to the time window, then silent 30 ms
frames are dropped. Under 3 seconds of remaining speech is refused. The silence removal is based on
loudness: it does not remove noise or music. Audio over 30 s is embedded in windows and averaged.

## Settings

`API_TOKEN_SHA256`, `SAME_SPEAKER_THRESHOLD` (0.25), `MIN_SPEECH_SECONDS` (3),
`MAX_AUDIO_SECONDS` (1200), `MAX_FILE_MB` (60), `MAX_REQUEST_MB` (300), `MAX_BATCH_FILES` (100),
`MODEL_DIR`, `UPLOAD_TMP_DIR`, `ALLOW_MONO_WHOLE_FILE`, `ENABLE_DIARIZATION`, `HF_TOKEN`.
`docker-compose.yml` passes through the first two and `ALLOW_MONO_WHOLE_FILE`; add others there.

## Tests

```powershell
python -m venv $env:TEMP\spk-venv
& $env:TEMP\spk-venv\Scripts\pip install -r requirements-dev.txt
& $env:TEMP\spk-venv\Scripts\python -m pytest
```

The fast tests use a fake model and synthetic tones. The real-model test runs inside the image:

```powershell
docker run --rm -e RUN_REAL_MODEL=1 -v "${PWD}\tests:/srv/tests:ro" -v "${PWD}\pytest.ini:/srv/pytest.ini:ro" --user root avow-speaker-verification sh -c "pip install -q pytest==8.3.4 httpx==0.28.1 && python -m pytest -q"
```

## Diarization (optional)

With `ENABLE_DIARIZATION=true`, pyannote finds the speaker who talks most inside
`staff_start`/`staff_end` and uses all of that speaker's audio in the call. It is not in the Docker
image and has not been run with the real pyannote models. To try it locally, install
`requirements-diarization.txt`, set `HF_TOKEN`, `MODEL_DIR` (a folder filled by
`scripts/download_model.py`) and `ENABLE_DIARIZATION`, then run
`uvicorn app.main:create_app --factory --port 8791`.

## Updating pinned versions

`requirements*.txt` pin the direct dependencies, `constraints.txt` the indirect ones. To refresh,
empty `constraints.txt`, build, then save `docker run --rm avow-speaker-verification pip freeze`
into it without the `torch` and `torchaudio` lines' `+cpu` suffix.
