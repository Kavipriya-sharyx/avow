"""Downloads the models at fixed revisions.  Usage: python download_model.py <ecapa folder> <asr folder> <antispoof folder>"""

import hashlib
import os
import sys
import urllib.request

from huggingface_hub import snapshot_download

REPO = "speechbrain/spkrec-ecapa-voxceleb"
REVISION = "0f99f2d0ebe89ac095bcc5903c4dd8f72b367286"
ASR_REPO = "Systran/faster-whisper-small"
ASR_REVISION = "536b0662742c02347bc0e980a01041f333bce120"
# Keep in step with app/antispoof.py.
SPOOF_URL = "https://raw.githubusercontent.com/clovaai/aasist/a04c9863f63d44471dde8a6abcb3b082b07cd1d1/models/weights/AASIST.pth"
SPOOF_SHA256 = "51d2d9cf0738172f61e2a384ec50a54a55363240f67c971ed55a92435bc1a1c0"

snapshot_download(
    REPO,
    revision=REVISION,
    local_dir=sys.argv[1],
    allow_patterns=["hyperparams.yaml", "embedding_model.ckpt", "mean_var_norm_emb.ckpt", "classifier.ckpt", "label_encoder.txt"],
)
snapshot_download(
    ASR_REPO,
    revision=ASR_REVISION,
    local_dir=sys.argv[2],
    allow_patterns=["config.json", "model.bin", "tokenizer.json", "vocabulary.txt"],
)
with urllib.request.urlopen(SPOOF_URL, timeout=120) as response:
    weights = response.read()
if hashlib.sha256(weights).hexdigest() != SPOOF_SHA256:
    sys.exit("the anti-spoof weights do not match the expected checksum")
os.makedirs(sys.argv[3], exist_ok=True)
with open(os.path.join(sys.argv[3], "AASIST.pth"), "wb") as out:
    out.write(weights)
