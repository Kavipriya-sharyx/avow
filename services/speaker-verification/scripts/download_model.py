"""Downloads both models at fixed revisions.  Usage: python download_model.py <ecapa folder> <asr folder>"""

import sys

from huggingface_hub import snapshot_download

REPO = "speechbrain/spkrec-ecapa-voxceleb"
REVISION = "0f99f2d0ebe89ac095bcc5903c4dd8f72b367286"
ASR_REPO = "Systran/faster-whisper-small"
ASR_REVISION = "536b0662742c02347bc0e980a01041f333bce120"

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
