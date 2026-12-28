# Voice Passkey 0.1: voice-based customer verification

**Status:** Draft for review. Version 0.1, 28 December 2026. Product design and API spec; it does not change Avow Core.
**Reviewer:** Manoj K.
**License:** Apache-2.0.

This document describes what the service in `services/speaker-verification/` does today and, separately, the rules it still needs. File references are relative to that folder unless they start with `packages/`, `docs/` or `spec/`. Line numbers are as of 28 December 2026.

Two kinds of statement appear here:

- **Current:** taken from the code, with a file reference.
- **Required (not implemented):** a rule this design asks for that the code does not enforce yet.

The key words MUST, MUST NOT, SHOULD and MAY are used as in RFC 2119.

---

## 1. Overview

Voice Passkey checks that a person on a voice channel sounds like the person who enrolled earlier, and that they said a fresh 4-digit code. It is **one factor** of authentication, never a complete one.

Despite the name, it is not a FIDO or WebAuthn passkey. No key is held by the person.

### 1.1 Terms

The word "customer" means two different things, so this document uses:

| Term here | Meaning | Name in the code |
|---|---|---|
| **Business** | The organisation that calls the API. It has its own token, trusted consent issuers and Vault key. | `customer`, `customer_id` (`app/customers.py`) |
| **Person** | The human being verified, known only by a pseudonym. | `speaker_id`, `speaker_ref` (1 to 32 of `A-Z a-z 0-9 _ -`, `app/main.py:43`) |

### 1.2 Who uses it

- A business's backend calls the API with a bearer token. The person never calls it.
- The business records the person, obtains consent, and decides what to do with the result.

### 1.3 Goals

- Enrol a person's voice with consent and store only an encrypted voiceprint.
- Verify a later recording against it, bound to a fresh spoken challenge.
- Never write raw audio to disk.
- Let a person's data be deleted, and let a business's data be made unreadable by destroying its key.

### 1.4 Non-goals

- Authorising money movement or any sensitive action on its own (§7).
- Proving that a speaker is human. Spoof detection is weak (§9).
- Finding an unknown person in a large set.
- Storing recordings for later audit or dispute playback.
- Replacing Avow identity, grants or receipts.

## 2. Flow

### 2.1 Enrolment

```mermaid
sequenceDiagram
    participant P as Person
    participant B as Business backend
    participant S as Speaker service
    participant V as Vault Transit
    participant D as Postgres
    P->>B: agrees to voice verification
    B->>B: signs an Avow consent receipt
    P->>B: speaks (at least 3 s of speech)
    B->>S: POST /api/v1/enroll (audio, speaker_id, consent)
    Note over S: RAW AUDIO IN MEMORY ONLY
    S->>S: check consent
    S->>V: does the business key exist?
    S->>S: decode, trim silence, make embedding
    S->>V: new data key (plain + wrapped)
    S->>S: AES-256-GCM encrypt, wipe the plain key
    S->>D: ciphertext, nonce, wrapped key, consent, audio SHA-256
    S-->>B: 201 voiceprint_id
    Note over S: audio released when the request ends
```

### 2.2 Verification

```mermaid
sequenceDiagram
    participant P as Person
    participant B as Business backend
    participant S as Speaker service
    participant V as Vault Transit
    participant D as Postgres
    B->>S: POST /api/v1/challenge (speaker_id, consent)
    S->>D: store challenge (60 s, one use)
    S-->>B: challenge_id, digits
    B->>P: "say: my verification code is <digits>"
    P->>B: speaks
    B->>S: POST /api/v1/verify (audio, speaker_id, consent, challenge_id)
    Note over S: RAW AUDIO IN MEMORY ONLY
    S->>D: use up the challenge, erase its digits
    S->>S: speech recognition: were the digits said?
    S->>S: spoof detection
    S->>S: make embedding of the new audio
    S->>V: unwrap the data key
    S->>S: decrypt voiceprint, compare, discard both
    S->>D: verification log (score, hash, no audio)
    S-->>B: passed or not passed
    Note over S: audio released when the request ends
```

A wrong code or a flagged spoof ends the flow early. In both cases the voiceprint is not decrypted and no score is computed (`app/main.py:295-303`).

### 2.3 Where the raw audio lives, and when it is deleted

| Stage | Where | Released |
|---|---|---|
| Upload received | Memory. An upload over 1 MiB sits in a temporary file in `/tmp`, which is a tmpfs (RAM) | The handle is closed as soon as the bytes are read (`app/main.py:120-127`) |
| Uploaded bytes | Process memory | Dropped after decoding (`app/main.py:219-222`, `282-285`) |
| Decoded samples | Process memory | Dropped when the request ends |
| Transcript | Process memory | Deleted right after the digit comparison (`app/main.py:294`) |

- The service refuses to start if `/tmp` is not RAM-backed (`app/ramguard.py`, `app/main.py:134-135`). `ALLOW_DISK_TEMP=true` switches this check off; it MUST NOT be set outside a throwaway test.
- The web framework receives the whole upload **before** the handler checks consent. Consent is checked before the audio is *decoded or analysed*, not before it arrives. A refused request releases the upload when the request ends.
- "Released" means the program drops its reference. Audio buffers are not overwritten with zeros.
- The container has a memory limit equal to its swap limit (no swapping) and core dumps off (`docker-compose.yml`).

## 3. API

### 3.1 Conventions

- Base path `/api/v1`. Request bodies are `multipart/form-data`. Responses are JSON.
- Auth: `Authorization: Bearer <token>`. A **business token** is for processing. The **admin token** is only for crypto-shredding (§3.5.2). The service stores SHA-256 hashes of tokens and compares them in constant time (`app/customers.py:43-50`, `app/auth.py:58-62`).
- Errors: `{"error": "<code>", "detail": "<text>"}` (`app/main.py:180-195`).
- Responses carry `Cache-Control: no-store` (`app/auth.py:88`).
- There is no endpoint that returns an embedding, and no OpenAPI page (`app/main.py:176`).

### 3.2 Errors common to all endpoints

| Status | `error` | When |
|---|---|---|
| 400 | `bad_request` | A required field is missing or has the wrong type |
| 401 | `unauthorized` | Missing or wrong bearer token |
| 403 | `forbidden` | Wrong kind of token for the route |
| 404 | `not_found` | No such route, or no tokens are configured at all (the API is off) |
| 405 | `method_not_allowed` | Wrong HTTP method |
| 411 | `length_required` | POST without `Content-Length` |
| 413 | `too_large` | Request over 300 MB, or a file over 60 MB |
| 429 | `too_many_requests` | 5 failed authentications from one address within 15 minutes (`app/auth.py:26`) |
| 500 | `internal` | Unexpected failure |

**Consent errors** (enrol, challenge, verify). All are 403 (`app/consent.py`):

| `error` | When |
|---|---|
| `consent_required` | No receipt sent |
| `consent_invalid` | Unreadable, over 8,000 characters, bad signature, version or date, wrong action or outcome, no expiry, or lifetime over 366 days |
| `consent_expired` | Past `exp` |
| `consent_revoked` | Its `jti` is in the business's revoked list |
| `consent_untrusted_issuer` | Signer is not a trusted issuer for this business |
| `consent_wrong_purpose` | `purpose` is not `speaker_verification` |
| `consent_wrong_customer` | Given to another business |
| `consent_wrong_subject` | Given for another person |

### 3.3 Enrol

`POST /api/v1/enroll` (business token). Creates or **replaces** the person's voiceprint.

| Field | Required | Meaning |
|---|---|---|
| `file` | yes | WAV, FLAC, OGG or MP3 (not M4A). Repeat the field for up to 20 clips of the same person; their embeddings are averaged |
| `speaker_id` | yes | The person's pseudonym |
| `consent` | yes | Avow consent receipt (compact JWS) |
| `staff_channel` | for stereo | Channel holding the person's voice (0 = left). Never guessed |
| `staff_start`, `staff_end` | no | Time window in seconds |

The `staff_` prefix is historical; the fields apply to the person being enrolled. The same channel and window apply to every clip. Each clip needs at least 3 s of speech.

Response `201`:

```json
{
  "voiceprint_id": "0123456789abcdef0123456789abcdef",
  "speaker_id": "person_example",
  "speech_seconds": 12.4,
  "consent_id": "consent_example",
  "model_revision": "0f99f2d0ebe89ac095bcc5903c4dd8f72b367286"
}
```

Errors, in addition to §3.2:

| Status | `error` | When |
|---|---|---|
| 403 | consent errors (§3.2) | |
| 403 | `decryption_failed` | Vault rejected the key operation |
| 413 | `too_many_files` | More than 20 clips |
| 413 | `audio_too_long` | A clip over 1,200 s |
| 422 | `bad_speaker` | `speaker_id` not a valid pseudonym |
| 422 | `bad_audio`, `bad_channel`, `channel_required`, `bad_segment`, `insufficient_speech` | Audio problem (`app/audio.py`) |
| 503 | `model_not_loaded` | Speaker model missing |
| 503 | `vault_unavailable`, `key_missing` | Vault unreachable, refused, or no key for the business. Nothing is stored |
| 503 | `store_unavailable` | Database unreachable |

**Idempotency:** not idempotent. Each success creates a new `voiceprint_id` and replaces the previous voiceprint. There is no idempotency key.

Enrolment has **no challenge and no spoof check** (`app/main.py:202-238`). Whoever holds a business token and a valid consent receipt can replace a person's voiceprint with any audio.

### 3.4 Challenge and Verify

#### 3.4.1 Challenge

`POST /api/v1/challenge` (business token).

| Field | Required |
|---|---|
| `speaker_id` | yes |
| `consent` | yes |

Response `201` (`app/main.py:248-258`):

```json
{
  "challenge_id": "challenge_abc",
  "digits": "0000",
  "expires_at": 1798000060,
  "expires_in": 60
}
```

Real `challenge_id` values are 32 hex characters. `digits` are 4 random digits from a cryptographic generator (`app/challenge.py`).

A challenge belongs to one business and one person, lasts 60 s (`CHALLENGE_TTL_SECONDS`) and works once. A person gets at most 5 per 600 s (`CHALLENGE_LIMIT`, `CHALLENGE_WINDOW_SECONDS`).

| Status | `error` | When |
|---|---|---|
| 403 | consent errors (§3.2) | |
| 404 | `not_enrolled` | No voiceprint for this person |
| 409 | `model_changed` | Voiceprint made with another model version; enrol again |
| 422 | `bad_speaker` | Invalid pseudonym |
| 429 | `too_many_challenges` | Limit reached |
| 503 | `store_unavailable` | Database unreachable |

**Idempotency:** not idempotent. Every call creates a new challenge and counts against the limit. Earlier unused challenges stay valid until they expire.

#### 3.4.2 Verify

`POST /api/v1/verify` (business token).

| Field | Required | Meaning |
|---|---|---|
| `file` | yes | One recording, at most 30 s after channel and window selection |
| `speaker_id` | yes | |
| `consent` | yes | |
| `challenge_id` | yes | From §3.4.1 |
| `staff_channel`, `staff_start`, `staff_end` | as in §3.3 | |

The person says a sentence containing the four digits, in English or Tamil. Digit words and numerals count and other words are ignored. Words such as "twenty" or "double" make the attempt fail (`app/challenge.py`).

**Results.** The task vocabulary maps to the code as follows. The strings `match`, `no_match` and `no_enrolment` do **not** exist in the API.

| Result | What the API returns |
|---|---|
| match | 200, `passed: true`, `reason: null` |
| no_match (other voice) | 200, `passed: false`, `reason: "speaker_mismatch"` |
| no_match (wrong or unclear code) | 200, `passed: false`, `reason: "challenge_mismatch"`, no score |
| no_match (spoof flagged) | 200, `passed: false`, `reason: "spoof_detected"`, no score |
| no_enrolment | 404, `error: "not_enrolled"` |

Scored response (match or other voice):

```json
{
  "passed": true,
  "reason": null,
  "score": 0.61,
  "same_speaker": true,
  "threshold": 0.25,
  "speaker_id": "person_example",
  "speech_seconds": 4.2,
  "advisory": true
}
```

Unscored response:

```json
{ "passed": false, "reason": "challenge_mismatch", "speaker_id": "person_example", "advisory": true }
```

`advisory: true` means the result alone approves nothing (§7).

**Order of checks** (`app/main.py:271-320`): token, consent, models and services loaded, enrolment, `challenge_id` present, **challenge used up**, Vault key, audio, speech recognition, spoof detection, speaker embedding, decrypt and compare, log.

| Status | `error` | When | Challenge used up? |
|---|---|---|---|
| 403 | consent errors (§3.2) | | no |
| 404 | `not_enrolled` | No voiceprint | no |
| 409 | `model_changed` | Enrol again | no |
| 422 | `bad_speaker` | Invalid pseudonym | no |
| 422 | `challenge_required` | No `challenge_id` | no |
| 404 | `challenge_not_found` | Unknown, or for another person or business | no |
| 409 | `challenge_used` | Already used | already was |
| 410 | `challenge_expired` | Older than its lifetime | no (it is dead) |
| 503 | `model_not_loaded`, `asr_unavailable`, `antispoof_unavailable` | A model is not loaded | no |
| 503 | `store_unavailable` | Database unreachable | depends on when it failed |
| 503 | `vault_unavailable`, `key_missing` | Vault unreachable or key missing | yes (no if Vault is not configured) |
| 413 | `too_large` | A file over 60 MB | yes |
| 403 | `decryption_failed` | Vault could not unwrap the data key | yes |
| 500 | `decryption_failed` | The stored record does not decrypt | yes |
| 413 | `audio_too_long` | Over 30 s (or a file over 1,200 s) | yes |
| 422 | `bad_audio`, `bad_channel`, `channel_required`, `bad_segment`, `insufficient_speech` | Audio problem | yes |
| 503 | `asr_unavailable`, `antispoof_unavailable`, `speaker_model_failed` | A model failed during the request | yes |

**Idempotency:** not idempotent by design. Sending the same `challenge_id` again returns 409 `challenge_used`. If a response is lost, the caller cannot recover it and MUST ask for a new challenge. The use-up step is atomic (`app/store.py:293-306`).

### 3.5 Delete

#### 3.5.1 Delete one person

`DELETE /api/v1/speakers/{speaker_id}` (business token). No body, no consent needed.

```json
{ "ok": true, "records_deleted": 3 }
```

It removes the person's voiceprint (ciphertext and the only live copy of its wrapped data key), verification log rows and challenges (`app/store.py:308-315`). `records_deleted` counts voiceprint and log rows, not challenges.

**It does not shred a key.** The Vault key belongs to the business, not the person. A database backup made earlier still holds the ciphertext and wrapped key, and stays readable while the business key exists.

| Status | `error` | When |
|---|---|---|
| 422 | `bad_speaker` | Invalid pseudonym |
| 503 | `store_unavailable` | Database unreachable |

**Idempotency:** idempotent. A repeat, or an unknown person, returns 200 with `records_deleted: 0`.

#### 3.5.2 Shred a business

`DELETE /api/v1/customers/{customer_id}` (**admin** token). Deletes the business's Vault key first, then all its rows. Every stored voiceprint of that business, including copies in backups, becomes unreadable.

```json
{ "ok": true, "key_deleted": true, "records_deleted": 42 }
```

| Status | `error` | When |
|---|---|---|
| 403 | `forbidden` | Not the admin token |
| 422 | `bad_customer` | Invalid id |
| 503 | `shred_not_configured` | No `VAULT_SHRED_TOKEN` |
| 503 | `vault_unavailable` | Vault unreachable or refused; no rows are deleted |
| 503 | `store_unavailable` | Database unreachable; the key may already be gone. Retry |

**Idempotency:** safe to repeat. A key already gone gives `key_deleted: false`.

It does not remove the business from the customers file, and does not clear batch reports held in memory.

### 3.6 Other routes in the service

These exist but are **not part of Voice Passkey** and MUST NOT be used to authenticate anyone:

| Route | Why not |
|---|---|
| `POST /api/v1/identify` | Picks a name among up to 10 people. **No challenge**, no attempt limit, no verification log |
| `POST /api/v1/compare` | Compares two uploads. No challenge, no spoof check |
| `POST/GET /api/v1/batch-report` | Offline analysis |
| `DELETE /api/v1/data` | Clears batch jobs |

`GET /health` needs no token.

## 4. Data kept

### 4.1 Stored

| Data | Where | Retention | Deleted by |
|---|---|---|---|
| Voiceprint ciphertext and nonce (AES-256-GCM) | `voiceprints` | **TBD (needs decision)**; today until deleted | Delete person, shred business, or replaced by re-enrolment |
| Wrapped data key, Vault key name | `voiceprints` | Same | Same |
| `customer_id`, person pseudonym, model revision | `voiceprints` | Same | Same |
| Consent receipt: id, hash and **the full signed receipt** | `voiceprints` | Same | Same |
| Non-sensitive metadata: audio length, speech length, sample rate, creation time | `voiceprints` | Same | Same |
| Audio SHA-256 (of the uploaded file) | `voiceprints`, `verifications` | Same as the row | Delete person, shred business |
| Result log: score, threshold, match or not, audio SHA-256, speech length, consent id, model revision, time | `verifications` | **TBD (needs decision)**; today no expiry | Delete person, shred business. Survives re-enrolment |
| Challenge: id, business, person, times, digits until used | `challenges` | At least 1 hour, removed at a later challenge request (`app/store.py:64-65, 122, 283`) | Delete person, shred business |
| Service logs: route, status, business id, timing, error type | Container log | Size-based: 3 files of 10 MB (`docker-compose.yml`) | Log rotation |
| Business token hash, trusted public keys, revoked consent ids | Customers file | Until edited | Operator |
| Database backups | Outside this service | **TBD (needs decision)** | Outside this service |

Scores and metadata are stored **unencrypted**. Only the embedding is encrypted.

Field lists: `app/store.py:18-61`. Schema: `app/store.py:182-227`.

### 4.2 Never stored

| Data | Note |
|---|---|
| Raw audio | §2.3 |
| Plain voiceprints (embeddings) | In memory only |
| Transcripts | In memory only |
| Challenge digits after use | Erased in the same transaction that uses the challenge |
| Plain data keys | Overwritten after use. Best effort in Python |
| Vault master keys | Never leave Vault |
| Secrets, tokens, receipts or audio **in logs** | Logs name the route template and error type only (`app/auth.py:105-110`) |

Note: digits of a challenge that expired **unused** stay in the database until the row is purged, which happens only when someone asks for a later challenge.

## 5. Consent

Enrol, challenge and verify each need an Avow receipt: a signed JWS with `action: "consent.record"` and `outcome: "done"`.

```json
{
  "action": "consent.record",
  "outcome": "done",
  "iat": 1798000000,
  "exp": 1805776000,
  "jti": "consent_example",
  "detail": { "purpose": "speaker_verification", "customer_id": "cust_example", "subject_ref": "person_example" }
}
```

(Shortened. A real receipt also has `v`, `iss`, `log`, `seq` and a signature; see `spec/avow-core-0.2.md` §8.)

### 5.1 What is checked

| Check | Done by |
|---|---|
| Receipt type, EdDSA signature, version, `iat` not in the future, `exp` not passed, revocation | Avow Python SDK `verify` (`packages/python/src/avow/verify.py`), called at `app/consent.py:57-63` |
| Signing key is in this business's trusted issuers, and `iss` is one of them | `app/consent.py:59, 71` |
| `action` and `outcome` | `app/consent.py:73` |
| `detail.purpose` | `app/consent.py:76` |
| `detail.customer_id` is the calling business | `app/consent.py:78` |
| `detail.subject_ref` is the person in the request | `app/consent.py:80` |
| `exp` present, and `exp − iat` at most 366 days (`MAX_CONSENT_DAYS`) | `app/consent.py:82-86` |

### 5.2 How consent is recorded

The business's operator signs the receipt after the person agrees. It is the operator's record, **not the person's own signature**. `scripts/make_consent.py` can add a hash of the consent statement as evidence; the service does not require it. Enrolment stores the receipt id, its hash and the receipt (`app/main.py:235`). Each scored verification stores the id of the receipt presented then. Challenges store no receipt reference.

### 5.3 Expiry

A request with an expired receipt gets 403 `consent_expired`. **The voiceprint is not deleted** and there is no purge job.

### 5.4 Revocation

1. Add the receipt's `jti` to `revoked_consents` in the customers file.
2. **Restart the service.** The file is read only at startup (`app/main.py:69-70`).
3. Call `DELETE /api/v1/speakers/{speaker_id}`. Revocation does not delete anything by itself.

Only the receipt **sent with the request** is checked. The receipt stored at enrolment is not re-checked, so a different, valid receipt for the same person still works with the old voiceprint. The service does not read the Avow status list (`spec/avow-core-0.2.md` §11).

**Required (not implemented):** withdrawing consent MUST stop all use of the voiceprint immediately and delete it.

## 6. Security model

### 6.1 Envelope encryption

- One Vault Transit key per business, `customer-<id>`, type `aes256-gcm96` (`app/vault.py:19, 114-115`).
- Each enrolment gets a fresh 256-bit data key from Vault and a random 12-byte nonce. The embedding (192 numbers) is encrypted with AES-256-GCM, and the plain data key is overwritten (`app/crypto.py:50-60`).
- Only the wrapped data key is stored.
- The additional authenticated data binds the ciphertext to business, record id, consent id and model revision (`app/crypto.py:41-42`). A row copied to another record or business does not decrypt.

"Per-customer" encryption here means **per business**. People within one business share its Vault key; each has their own data key.

### 6.2 Vault access

- The service's policy can read keys, create data keys, unwrap and rewrap. It cannot delete keys.
- A separate shred credential can change and delete keys (`scripts/vault_init.py`).
- AppRole login is supported (`VAULT_ROLE_ID`, `VAULT_SECRET_ID`).
- Key rotation: rotate in Vault, then `python -m app.rewrap <customer_id>` re-wraps data keys without decrypting any voiceprint.

### 6.3 Fail closed

| Failure | Behaviour |
|---|---|
| Consent missing or invalid | 403 |
| Vault unreachable or key missing | 503 at enrol and verify |
| Database unreachable | 503 |
| Speaker, speech or spoof model missing or failing | 503. Never a pass |
| Spoof score not a number between 0 and 1 | 503 (`app/antispoof.py:84-88`) |
| Voice score not a finite number | 503 |
| `/tmp` not RAM-backed | Service does not start |

Challenge does not contact Vault, so it can succeed while Vault is down; the following verify then fails.

### 6.4 No raw audio on disk

The container filesystem is read-only, `/tmp` is a tmpfs, capabilities are dropped, and swap and core dumps are off (`docker-compose.yml`). `tests/test_no_disk.py` checks that no audio file is opened for writing.

## 7. Risk rules

> ### Voice alone never moves money.

Voice Passkey is **one factor**. A payment, transfer, refund or payee change MUST NOT be authorised by a voice match alone. It always needs an additional approval step. This is already a project rule: "payments always need a one-time code as well" (`docs/development.md`).

**Current:** the service only marks results `advisory: true`. It has no one-time code, approval step or notion of an action. **The calling business must enforce this rule.**

### 7.1 Actions and required factors (proposed policy)

| Action type | Examples | Required factors | Status |
|---|---|---|---|
| Read-only information | Opening hours, order status | Voice Passkey pass on an already identified channel. Sensitive data (balance, address) is **TBD (needs decision)** | Proposed |
| Account changes | Phone number, email, address, password reset | Voice pass **and** a one-time code sent to a contact registered **before** this conversation | Proposed |
| Money movement | Payment, transfer, refund, **payee change** | Voice pass **and** a one-time code, at minimum. Extra human approval: **TBD (needs decision)** | One-time code is a project rule; not built here |

A failed or unavailable Voice Passkey check MUST NOT lower the factors needed. The fallback method is **TBD (needs decision)**. Voice enrolment and re-enrolment are account changes and SHOULD need the same factors.

### 7.2 Attempt limits and lockout

| Control | Current |
|---|---|
| Challenges per person | 5 per 600 s, which bounds verify attempts |
| Failed verifications | **Not counted. No lockout** |
| Failed authentication | 5 per address per 15 minutes, held in memory in one process |

Deleting a person also deletes their challenges, which resets their challenge count.

**Required (not implemented):** lock a person after repeated failed verifications and need another factor to unlock. Number of failures, window and lock duration: **TBD (needs decision)**.

### 7.3 Spoof handling (replay and AI clones)

**Current:**
- A fresh challenge stops an old recording with different digits.
- A pretrained AASIST model scores the audio. Speech with a "real" probability below 0.5 (`ANTISPOOF_THRESHOLD`) gives `spoof_detected`. Setting 0 flags nothing.
- It is weak (§9). A pass is **not** evidence of a live human.

**Required (not implemented):** record spoof flags and code mismatches in an internal security log, and count them towards lockout. Today only scored comparisons are logged (`app/main.py:316-320`), so these attempts leave no record beyond a normal access log line.

### 7.4 Error messages

**Required:** the person on the channel MUST get one generic message for every failure, such as "We could not verify you". Detailed reasons stay in internal logs.

**Current:** the API returns `reason`, `score` and `threshold`, and specific error codes, to the business backend, and does not log the reason internally. A business MUST NOT pass these on to the person. Whether the service itself should stop returning them is open (§10).

### 7.5 Threshold review

- Speaker threshold: 0.25 (`SAME_SPEAKER_THRESHOLD`, inclusive). Spoof threshold: 0.5. **Neither is calibrated** on this product's audio.
- Before production use, both MUST be chosen from an evaluation on representative audio, reporting false accepts and false rejects.
- Changes SHOULD be reviewed like other Voice Passkey security changes, with a second reviewer (`docs/development.md`).
- Review frequency and accepted error rates: **TBD (needs decision)**.
- The service does not range-check `SAME_SPEAKER_THRESHOLD`; a very low value would accept anyone who says the code.

## 8. Implementation status

| Feature | Status | Note |
|---|---|---|
| Enrol, including several clips | Implemented | No challenge or spoof check |
| Challenge: 4 digits, one use, expiry, rate limit | Implemented | |
| Spoken code check by speech recognition (faster-whisper `small`) | Implemented | Earlier plans listed this as future work |
| Verify with speaker matching | Implemented | Returns `passed` and `reason`, not `match` / `no_match` / `no_enrolment` |
| Anti-spoof model (AASIST) | **Partially implemented** | Runs in verify; poor accuracy; not at enrol. Earlier plans listed this as future work |
| Consent receipt check | Implemented | |
| Consent revocation | **Partially implemented** | Manual list, restart needed, nothing deleted |
| Envelope encryption with Vault Transit, key rotation | Implemented | |
| Delete a person | Implemented | Removes rows; no per-person key shred |
| Per-person key shredding | Planned (needs decision) | |
| Shred a business key | Implemented | |
| RAM-only audio | Implemented | |
| Attempt lockout | Planned | |
| Second factor / one-time code | Planned | Not part of this service |
| Security log of failed attempts | Planned | |
| Generic error messages | Planned | |
| Retention periods and purge | **Partially implemented** | Only challenges and container logs are trimmed |
| Production Vault and database setup | Planned | Compose file is development only |
| Automated tests | **Partially implemented** | See §9 |

## 9. Known limitations

### 9.1 Accuracy

- **Spoof detection is unreliable.** Project tests reported in `README.md`: it flagged 14 of 20 real recordings, caught 3 of 10 AI clones and 6 of 7 replays. With so many real recordings flagged, the replay figure does not show that replays are recognised. The model was not trained on replayed audio, Tamil or current cloning tools.
- **AI clones can match the voiceprint.** In a local identification run (two enrolled people, report kept outside the repository), 4 of 5 AI clones were returned as the cloned person. That run used `identify`, not `verify`. The spoken code does not stop a clone that can say any digits.
- **Phone and compressed audio.** No evaluation on telephone audio exists. In the same local run, several messaging-app recordings of the enrolled people were not recognised.
- **Small test set.** Two enrolled people and a few dozen clips. No false accept or false reject rate here can be generalised. In that run other voices scored up to 0.635, well above the default speaker threshold of 0.25, so the default may accept the wrong person.
- **Tamil digits** are supported in code; the repository records no result on real Tamil speech.
- Silence removal is loudness-based and does not remove noise or music.

### 9.2 Setup

- The compose file runs **Vault in dev mode**: keys are in memory, so every voiceprint becomes unreadable after a Vault restart. Traffic to Vault and Postgres is not encrypted.
- Vault tokens created by `scripts/vault_init.py` last 720 hours and are not renewable. Without AppRole the service stops working when they expire.
- No database backup or retention setup.
- `GET /health` reports only whether the speaker model loaded, not speech recognition, spoof detection, Vault or the database.

### 9.3 Gaps found in the code

1. No lockout; failed attempts other than voice mismatches are not logged (§7.2, §7.3).
2. Enrolment can replace a voiceprint with no liveness or identity check (§3.3).
3. Revocation needs a restart, deletes nothing, and checks only the presented receipt (§5.4).
4. `identify` returns a person's name with no challenge (§3.6).
5. The API returns scores and thresholds, which helps an attacker tune a spoof (§7.4).
6. The authentication limit is per client address and in memory. Behind a reverse proxy, callers may share one address.
7. Five tests in `tests/test_verify.py` fail: they call verify without `challenge_id` and get 422.
8. CI does not run the speaker service tests (`.github/workflows/ci.yml` runs only `packages/python`).
9. `README.md` says every request carries a consent receipt; the delete routes and batch status do not.

## 10. Open questions for Manoj K

1. **Delete and key shredding:** is deleting a person's rows enough, or is a key per person needed so that backups also become unreadable?
2. **Retention:** how long for voiceprints, verification logs, challenges and backups? Delete voiceprints automatically when consent expires?
3. **Result names:** keep `passed` / `reason`, or add `match` / `no_match` / `no_enrolment` (an API change)?
4. **Client errors:** should the service stop returning `score`, `threshold` and `reason`?
5. **Lockout:** how many failures, over what window, locked how long, unlocked by what?
6. **Second factor:** who builds the one-time code, and over which channel? Is human approval needed above an amount?
7. **Spoof detection:** keep flagging at 0.5 although it refuses many real people, turn it off (0) and rely on other factors, or choose another model?
8. **Launch bar:** what false accept and false reject rates are acceptable, and who collects consented evaluation audio?
9. **Enrolment:** should it require a challenge, a spoof check or another factor?
10. **`identify` and `compare`:** disable them in production?
11. **Process:** is this product spec fine in `spec/`, or does `GOVERNANCE.md` require an Avow Proposal (`spec/proposals/`)?
12. **Publication:** the repository is open source. Is it acceptable to publish the weaknesses in §9 before they are fixed?
