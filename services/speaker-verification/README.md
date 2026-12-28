# Speaker verification (ECAPA-TDNN)

A small FastAPI service that compares voices with `speechbrain/spkrec-ecapa-voxceleb` on CPU.

- **Raw audio is never stored.** It is read into memory, used, and dropped. No audio file is ever written.
- **Voiceprints are encrypted per customer.** Each stored embedding gets its own data key from Vault
  Transit; only ciphertext is saved. The customer's master key never leaves Vault.
- **Nothing is processed without consent.** Every request carries an Avow *consent receipt* that is
  checked first.

Voice recordings and voiceprints are biometric data. Never commit them, never log them.

## How it fits together

```
 request ──► token → customer ──► consent receipt checked ──► audio decoded in memory ──► embedding
                                   (403 if not valid)                                        │
        Vault Transit  ◄── fresh data key ─────────────────────────────────────────────────┤
        (customer-<id> key)  ── wrapped copy ──►  AES-256-GCM encrypt, wipe the key ─────────┘
                                                        │
                           Postgres:  ciphertext + nonce + wrapped key + consent receipt + audio SHA-256 + durations
```

Verify decrypts the stored voiceprint in memory, compares, and discards it. Vault or the database
unreachable, or the customer's key missing: the request is refused with `{error, detail}` and nothing is stored.

## Consent (an Avow receipt)

A consent receipt is a normal Avow receipt signed by the operator who recorded the consent:

```json
{ "v": "avow/0.2", "iss": "avow:acme.example:org:acme", "iat": 1797900000, "exp": 1805676000, "jti": "…",
  "log": "avow:acme.example:org:acme", "seq": 1,
  "action": "consent.record", "outcome": "done",
  "evidence": [ { "type": "consent_statement", "hash": "sha256:…" } ],
  "detail": { "purpose": "speaker_verification", "customer_id": "cust_acme", "subject_ref": "staff_01" } }
```

It is accepted only if: the signature, version and dates are valid; the signer is one of the customer's
**trusted issuers** (`customers.json`); `action` is `consent.record` with outcome `done`;
`detail.purpose` is `speaker_verification`; `detail.customer_id` is the calling customer;
`detail.subject_ref` is the speaker in the request; it has an expiry no more than `MAX_CONSENT_DAYS`
(366) away; and it is not in the customer's `revoked_consents`. Otherwise: **403** with one of
`consent_required`, `consent_invalid`, `consent_expired`, `consent_revoked`, `consent_untrusted_issuer`,
`consent_wrong_customer`, `consent_wrong_purpose`, `consent_wrong_subject`.

The receipt id, its hash and the receipt itself are saved with the voiceprint. It is the operator's signed
record that consent was obtained, not the speaker's own signature. To withdraw consent, add its `jti` to
`revoked_consents` and delete the speaker (`DELETE /api/v1/speakers/{id}`).

## Run it (development, from this folder)

Needs Docker and Python 3.9+. The image holds all three models. Replace the `<...>` values. All secrets stay on your machine (`data/` and `.env` are git-ignored).

```powershell
# 1. Secrets (PowerShell). Pick random values; use hex so they are URL-safe.
$env:VAULT_DEV_ROOT_TOKEN = python -c "import secrets; print(secrets.token_hex(16))"
$env:SPEAKER_DB_PASSWORD  = python -c "import secrets; print(secrets.token_hex(16))"
$admin = python -c "import secrets; print(secrets.token_urlsafe(32))"
$env:ADMIN_TOKEN_SHA256 = python -c "import hashlib,sys; print(hashlib.sha256(sys.argv[1].encode()).hexdigest())" $admin

# 2. Start Vault and the database, then create the customer keys and Vault tokens
docker compose up -d vault db
$env:VAULT_ROOT_TOKEN = $env:VAULT_DEV_ROOT_TOKEN
python scripts/vault_init.py init cust_acme        # prints SPEAKER_VAULT_TOKEN and SPEAKER_VAULT_SHRED_TOKEN
$env:SPEAKER_VAULT_TOKEN = "<printed value>"; $env:SPEAKER_VAULT_SHRED_TOKEN = "<printed value>"

# 3. A customer, its API token, and a consent issuer
pip install avowprotocol
python scripts/make_consent.py keygen --iss avow:acme.example:org:acme --out data/issuer.private.jwk.json   # prints the public key set
$token = python -c "import secrets; print(secrets.token_urlsafe(32))"
# data/customers.json:
#   { "cust_acme": { "token_sha256": "<sha256 of $token>",
#                    "consent_issuers": { "avow:acme.example:org:acme": { "keys": [ <public JWK from keygen> ] } } } }

# 4. Start the service (127.0.0.1:8791 only)
docker compose up -d --build speaker-verification
curl.exe http://127.0.0.1:8791/health

# 5. Record consent (after the person has agreed), enrol, verify
$consent = python scripts/make_consent.py mint --signer data/issuer.private.jwk.json --customer cust_acme --subject staff_01 --days 90
curl.exe -H "Authorization: Bearer $token" -F file=@data/me1.wav -F speaker_id=staff_01 -F "consent=$consent" http://127.0.0.1:8791/api/v1/enroll
$ch = curl.exe -s -H "Authorization: Bearer $token" -F speaker_id=staff_01 -F "consent=$consent" http://127.0.0.1:8791/api/v1/challenge | ConvertFrom-Json
$ch.digits   # record the speaker saying: "My verification code is <the four digits>" (as data/me2.wav), then within 60 s:
curl.exe -H "Authorization: Bearer $token" -F file=@data/me2.wav -F speaker_id=staff_01 -F "consent=$consent" -F "challenge_id=$($ch.challenge_id)" http://127.0.0.1:8791/api/v1/verify
```

On macOS or Linux use `export` instead of `$env:` and `sha256sum` instead of the Python one-liner.
The dev-mode Vault keeps keys in memory, so voiceprints become unreadable when it restarts. That is
for development only. Staging and production need a real Vault (unsealed, with storage and backups) and
an AppRole (`VAULT_ROLE_ID`, `VAULT_SECRET_ID`) instead of long-lived tokens.

## API

Everything except `/health` needs `Authorization: Bearer <token>`: a customer token (processing) or the
admin token (shredding). Errors are `{"error": "...", "detail": "..."}`. Responses are `Cache-Control: no-store`.

| Route | Who | What |
|---|---|---|
| `GET /health` | anyone | `{ok, version, time, model_loaded}` |
| `POST /api/v1/enroll` | customer | form: `file`, `speaker_id`, `consent`, optional `staff_channel`, `staff_start`, `staff_end` → stores an encrypted voiceprint (201) |
| `POST /api/v1/challenge` | customer | form: `speaker_id`, `consent` → `{challenge_id, digits, expires_at, expires_in}` (201) |
| `POST /api/v1/verify` | customer | enrol form + **`challenge_id`** → `{passed, reason, score, same_speaker, threshold, advisory: true}`; see below |
| `POST /api/v1/compare` | customer | form: `file_a`, `file_b`, `speaker_a`, `speaker_b`, `consent_a`, `consent_b` (+ optional channel/start/end per file) → score; nothing stored |
| `POST /api/v1/batch-report` | customer | form: `labels` (CSV), `consents` (JSON `{staff_id: receipt}`), `files` → job id (202). Every speaker needs valid consent or nothing runs |
| `GET /api/v1/batch-report/{id}` | customer | `?format=json` (default), `markdown`, `histogram` |
| `DELETE /api/v1/data` | customer, admin | forget batch jobs and reports (a customer's own; all for the admin) |
| `DELETE /api/v1/speakers/{speaker_id}` | customer | delete that speaker's voiceprint and verification log |
| `DELETE /api/v1/customers/{customer_id}` | admin | **crypto-shred**: delete the customer's Vault key, then its rows. Needs `VAULT_SHRED_TOKEN` |

A match is advisory only: **voice alone never approves money or any sensitive action.**
There is no endpoint that returns an embedding.

## Spoken challenge

`/verify` only passes if the recording says the four digits of a fresh challenge **and** the voice matches.
The speaker says a sentence around the digits, in English or Tamil, for example
"My verification code is 8 3 1 5" or "என் சரிபார்ப்பு எண் எட்டு மூணு ஒண்ணு அஞ்சு". At least 3 seconds of speech
is still needed, so a short sentence said quickly can be refused with `insufficient_speech`.

- A challenge belongs to one customer and speaker, lasts `CHALLENGE_TTL_SECONDS` (60) and works **once**: the first
  `/verify` with it uses it up, whether that passes, fails or ends in an audio or service error.
- A speaker gets at most `CHALLENGE_LIMIT` (5) challenges per `CHALLENGE_WINDOW_SECONDS` (600); more is **429**
  `too_many_challenges`.
- Speech recognition is a local faster-whisper `small` model. It is never told the expected digits. It hears the chosen
  channel and time window, at most `CHALLENGE_MAX_AUDIO_SECONDS` (30).
- Digit words and numerals count and other words are ignored. Exactly the four digits must be said; "twenty",
  "double", "hundred" and the like fail, as does speech the model is unsure of.

| Outcome | Response |
|---|---|
| Passed | 200 `passed: true`, `reason: null` |
| Wrong or unclear digits | 200 `passed: false`, `reason: challenge_mismatch` (no voice score) |
| Right digits, other voice | 200 `passed: false`, `reason: speaker_mismatch` |
| Challenge expired, used, or not this customer's and speaker's | 410 `challenge_expired`, 409 `challenge_used`, 404 `challenge_not_found` |
| No `challenge_id` | 422 `challenge_required` |
| Speech recognition unavailable or failing | 503 `asr_unavailable` |
| Right digits, spoof flagged | 200 `passed: false`, `reason: spoof_detected` (no voice score) |
| Spoof detection unavailable or failing | 503 `antispoof_unavailable` |

The challenge stops an old recording from being replayed. On its own it does **not** stop a cloned voice that can say
any digits on demand, or a recording spliced together from single digits.

## Spoof detection

After the digits are confirmed and before the voice is matched, `/verify` asks a pretrained AASIST model
([clovaai/aasist](https://github.com/clovaai/aasist), MIT, commit `a04c986`, on CPU, built into the image) whether the
speech is real. It gets the same audio as speech recognition, silence kept.

- Flagged: **200** `passed: false`, `reason: spoof_detected`. The voice is not scored and the voiceprint is not decrypted.
- Model missing, failing or returning no probability: **503** `antispoof_unavailable`. It never passes.
- `ANTISPOOF_THRESHOLD` (0.5): flagged when the probability of real speech is below it; 0 flags nothing. 0.5 is not
  calibrated. **In our tests it flagged 14 of 20 real recordings, caught 3 of 10 AI clones and 6 of 7 replays**, so
  expect real speakers to be refused, and do not treat a pass as proof that the speaker is human.
- The model was trained on 16 kHz English speech from ASVspoof 2019 logical access (text-to-speech and voice
  conversion). It was **not** trained on replayed audio, on Tamil, or on current cloning tools.
- It reads 64,600 samples (about 4 s). A shorter recording is repeated to fill that; a longer one is read in pieces
  that cover all of it, and the lowest score counts.

## Who is speaking

`POST /api/v1/identify` (form: `file`, `consents` = JSON `{speaker_id: receipt}`, optional channel/start/end) returns one
`result`: `FAKE`, the speaker id in capitals, `NOT_MATCHED` or `RETRY`.

- Spoof detection runs first; `FAKE` is final and no voice is scored.
- A name needs a score of at least `SAME_SPEAKER_THRESHOLD`. Being the closest is not enough.
- `RETRY`: silent, unreadable or under 3 s of speech, or a model failed. At most 30 s of audio.
- It takes any words and uses **no challenge**, so only the spoof model stands against a replayed recording, and that
  model was not trained on replays.

Enrol a person from several clips by repeating `file` in `/enroll`: the voiceprint is their average.
`scripts/identify_eval.py` splits `data/` into enrolment, threshold and test recordings, picks both thresholds on the
threshold set only and reports the test set.

Catch rates are measured with recordings in `data/spoof/real`, `data/spoof/replayed` and `data/spoof/cloned`
(git-ignored):

```powershell
docker run --rm --network none -v "${PWD}\scripts:/srv/scripts:ro" -v "${PWD}\data\spoof:/spoof:ro" avow-speaker-verification python scripts/spoof_report.py /spoof
```

## What is kept, and where

| Data | Where | Gone when |
|---|---|---|
| Uploaded audio | memory only | the request ends (a >1 MiB upload may sit in the multipart spool in `/tmp`, which must be a tmpfs: the service refuses to start otherwise) |
| Embeddings (plain) | memory only | right after use |
| Transcript | memory only | right after the digits are compared |
| Data keys (plain) | memory only, milliseconds | overwritten right after use (best effort in Python; no swap, no core dumps) |
| **Voiceprint**: ciphertext, nonce, wrapped data key, customer, consent receipt (id, hash, JWS), audio SHA-256, durations, sample rate, model revision | Postgres `voiceprints` | speaker or customer deleted; customer key shredded |
| Verification log: score, threshold, audio SHA-256, consent id, time | Postgres `verifications` | speaker or customer deleted |
| Challenge: id, customer, speaker, times, and the digits until it is used | Postgres `challenges` | digits erased on use; rows removed after an hour (at the next challenge request) or with the speaker or customer |
| Batch reports (scores, call and staff ids) | memory only | `DELETE /api/v1/data`, or restart |
| Logs | routes, status, customer id, job and call ids, timings | log rotation (3 × 10 MB). Never audio, embeddings, file names or receipts |

**Disputes without audio:** the verification log lets you show which recording (by its SHA-256, if the customer
still has the file), when, with which model and consent, produced which score. You cannot replay or re-score it
after a model change (people must enrol again), listen to why a match failed, or audit audio quality.

## Keys: rotate and delete

- **Rotate** a customer's key: `VAULT_ROOT_TOKEN=… python scripts/vault_init.py rotate cust_acme`, then
  `docker compose run --rm speaker-verification python -m app.rewrap cust_acme` (Vault re-wraps the data keys; nothing
  is decrypted). Afterwards an admin may raise the key's `min_decryption_version` in Vault.
- **Delete one speaker:** `DELETE /api/v1/speakers/staff_01`. A database backup taken earlier still holds that
  ciphertext, and it stays readable while the customer's key exists. Keep backups of the `speaker` database short-lived.
- **Delete a customer:** `DELETE /api/v1/customers/cust_acme` with the admin token. Deleting the Vault key makes every
  stored voiceprint and every backup of one unreadable for good. Also remove the customer from `customers.json`.

## Labelling calls for the batch report

`labels.csv` (see `labels.example.csv`): `call_id, file_path, staff_id` and, optionally, `staff_channel`
(stereo: `0` = left, `1` = right; never guessed) and `staff_start`, `staff_end` (mono: seconds where the staff member speaks).
A mono call without a window may contain both speakers, so it is skipped (`mono_without_segment`) unless `ALLOW_MONO_WHOLE_FILE=true`.
WAV, FLAC, OGG or MP3, not M4A. Run it with
`python scripts/run_batch.py data/labels.csv --consents data/consents.json --delete`.
`staff_id` values are pseudonyms such as `staff_01`. Get consent from everyone audible on a recording.

## Audio processing

The chosen channel is resampled to 16 kHz mono, cut to the time window, and silent 30 ms frames are dropped.
Under 3 seconds of speech is refused. Silence removal is loudness-based: it does not remove noise or music.
Audio over 30 s is embedded in windows and averaged.

## Settings

`CUSTOMERS_FILE`, `ADMIN_TOKEN_SHA256`, `VAULT_ADDR`, `VAULT_TOKEN` or `VAULT_ROLE_ID` + `VAULT_SECRET_ID`,
`VAULT_SHRED_TOKEN`, `VAULT_TRANSIT_MOUNT` (transit), `DATABASE_URL`, `SAME_SPEAKER_THRESHOLD` (0.25),
`MAX_CONSENT_DAYS` (366), `CHALLENGE_TTL_SECONDS` (60), `CHALLENGE_LIMIT` (5), `CHALLENGE_WINDOW_SECONDS` (600),
`CHALLENGE_MAX_AUDIO_SECONDS` (30), `ASR_MODEL_DIR`, `MIN_SPEECH_SECONDS` (3), `MAX_AUDIO_SECONDS` (1200), `MAX_FILE_MB` (60),
`MAX_REQUEST_MB` (300), `MAX_BATCH_FILES` (100), `ALLOW_MONO_WHOLE_FILE`, `MODEL_DIR`,
`ENABLE_DIARIZATION`, `HF_TOKEN`. See `.env.example` and `docker-compose.yml`.
`ALLOW_DISK_TEMP=true` turns off the RAM-only startup check. Never set it outside a throwaway test.

## Tests

```powershell
python -m venv $env:TEMP\spk-venv
& $env:TEMP\spk-venv\Scripts\pip install -r requirements-dev.txt
& $env:TEMP\spk-venv\Scripts\python -m pytest
```

The fast tests use a fake model, a fake Vault Transit (it really encrypts, with one secret per key name), an in-memory
store and synthetic tones. They cover: the encrypt/decrypt round trip, customer B's key not opening customer A's data,
no / invalid / expired / revoked / wrong-customer / wrong-purpose / wrong-speaker consent (all 403), Vault down (nothing
stored), no audio written to disk after success and after errors (a Python audit hook records every file opened for
writing), logs free of audio, and a stored record free of any plaintext embedding.

With the compose stack running, `RUN_INTEGRATION=1` adds tests against the real Vault and Postgres (see the header of
`tests/test_integration.py` for the variables). The real-model test runs inside the image:

```powershell
docker run --rm -e RUN_REAL_MODEL=1 -v "${PWD}\tests:/srv/tests:ro" -v "${PWD}\pytest.ini:/srv/pytest.ini:ro" --user root avow-speaker-verification sh -c "pip install -q pytest==8.3.4 httpx==0.28.1 && python -m pytest -q"
```

The spoken-challenge tests use a fake recogniser. `tests/test_real_speech.py` uses real recordings and both real
models: put `8315.wav` (English) and `8315_ta.wav` (Tamil) in `data/challenge/`, then

```powershell
docker run --rm -e RUN_REAL_SPEECH=1 -e REAL_SPEECH_DIR=/speech -v "${PWD}\data\challenge:/speech:ro" -v "${PWD}\tests:/srv/tests:ro" -v "${PWD}\pytest.ini:/srv/pytest.ini:ro" --user root avow-speaker-verification sh -c "pip install -q pytest==8.3.4 httpx==0.28.1 && python -m pytest -v tests/test_real_speech.py"
```

## Diarization (optional)

With `ENABLE_DIARIZATION=true`, pyannote finds the speaker who talks most inside `staff_start`/`staff_end` and uses
all of that speaker's audio in the call. It is not in the Docker image and has not been run with the real pyannote
models. To try it locally, install `requirements-diarization.txt`, set `HF_TOKEN`, `MODEL_DIR` and
`ALLOW_DISK_TEMP=true`, then `uvicorn app.main:create_app --factory --port 8791`.

## Updating pinned versions

`requirements*.txt` pin the direct dependencies, `constraints.txt` the indirect ones. To refresh, empty
`constraints.txt`, build, then save `docker run --rm avow-speaker-verification pip freeze` into it (drop the `+cpu` suffixes).
