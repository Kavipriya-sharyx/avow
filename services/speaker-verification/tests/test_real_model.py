"""Optional: loads the real ECAPA model. Synthetic audio only, so it checks wiring, not accuracy."""

import os

import numpy as np
import pytest

from synth import HIGH, LOW, voice

pytestmark = [
    pytest.mark.real_model,
    pytest.mark.skipif(os.environ.get("RUN_REAL_MODEL") != "1", reason="set RUN_REAL_MODEL=1 and MODEL_DIR"),
]


def test_real_model():
    from app.model import SpeechBrainEmbedder, cosine

    model = SpeechBrainEmbedder(os.environ.get("MODEL_DIR", "/opt/model"))
    a, again, b = model.embed(voice(LOW, 4)), model.embed(voice(LOW, 4)), model.embed(voice(HIGH, 4))
    assert a.shape == (192,) and np.isfinite(a).all()
    assert np.linalg.norm(a) == pytest.approx(1, abs=1e-5)
    assert cosine(a, again) == pytest.approx(1, abs=1e-5)
    assert cosine(a, b) < 0.99
    assert model.embed(voice(LOW, 65)).shape == (192,)  # several windows
