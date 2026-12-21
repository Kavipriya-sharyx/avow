"""Downloads the ECAPA-TDNN model at a fixed revision.  Usage: python download_model.py <folder>"""

import sys

from huggingface_hub import snapshot_download

REPO = "speechbrain/spkrec-ecapa-voxceleb"
REVISION = "0f99f2d0ebe89ac095bcc5903c4dd8f72b367286"

snapshot_download(
    REPO,
    revision=REVISION,
    local_dir=sys.argv[1],
    allow_patterns=["hyperparams.yaml", "embedding_model.ckpt", "mean_var_norm_emb.ckpt", "classifier.ckpt", "label_encoder.txt"],
)
