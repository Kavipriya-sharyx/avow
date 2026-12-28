"""Catch rate of the pretrained anti-spoof model on labelled recordings.

    python scripts/spoof_report.py data/spoof

reads data/spoof/real, data/spoof/replayed and data/spoof/cloned and prints a Markdown report to
standard output. Each file is scored as /verify scores it: 16 kHz mono, silence kept, lowest piece.
A file with several channels is scored on its first channel. Nothing is written to disk.

The report names the files: use pseudonyms, and treat it as personal data.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import antispoof, audio  # noqa: E402
from app.config import Settings  # noqa: E402

FOLDERS = ("real", "replayed", "cloned")
EXTENSIONS = {".wav", ".flac", ".ogg", ".opus", ".mp3", ".mpeg", ".m4a", ".mp4", ".aac"}
RATES = {"replayed": "Replay catch rate", "cloned": "Clone catch rate", "real": "False alarm rate on real audio"}


def load(path: Path) -> np.ndarray:
    """WAV, FLAC, OGG and MP3 are read exactly as the service reads them. Phone formats (m4a, aac), which
    the service does not accept, are decoded with PyAV."""
    if path.suffix.lower() in (".m4a", ".mp4", ".aac", ".opus"):
        import av  # noqa: PLC0415

        resampler = av.AudioResampler(format="flt", rate=audio.SAMPLE_RATE)
        parts = []
        with av.open(str(path)) as container:
            for frame in container.decode(audio=0):
                for out in resampler.resample(frame):
                    parts.append(out.to_ndarray().reshape(-1, len(out.layout.channels))[:, 0])
        for out in resampler.resample(None):
            parts.append(out.to_ndarray().reshape(-1, len(out.layout.channels))[:, 0])
        return np.concatenate(parts).astype(np.float32)
    if path.suffix.lower() == ".mpeg":  # MP3 under another name; a damaged packet is skipped, not fatal
        import av  # noqa: PLC0415

        resampler = av.AudioResampler(format="flt", layout="mono", rate=audio.SAMPLE_RATE)
        parts = []
        with av.open(str(path)) as container:
            for packet in container.demux(audio=0):
                try:
                    frames = packet.decode()
                except av.error.InvalidDataError:
                    continue
                for frame in frames:
                    parts += [out.to_ndarray().ravel() for out in resampler.resample(frame)]
        parts += [out.to_ndarray().ravel() for out in resampler.resample(None)]
        return np.concatenate(parts).astype(np.float32)
    samples, rate = audio.read_audio(path.read_bytes(), 1200.0)
    return audio.resample(samples[:, 0], rate)


def score_folders(root: Path, detector: antispoof.Detector, threshold: float) -> dict:
    """{folder: [(file name, score or None, flagged or None, error type)]}"""
    results = {}
    for folder in FOLDERS:
        rows = []
        for path in sorted((root / folder).glob("*")):
            if path.suffix.lower() not in EXTENSIONS:
                continue
            try:
                score = detector.score(load(path))
                rows.append((path.name, score, antispoof.is_spoof(score, threshold), None))
            except Exception as e:  # reported, and left out of the rates
                rows.append((path.name, None, None, type(e).__name__))
        results[folder] = rows
    return results


def markdown(results: dict, threshold: float) -> str:
    lines = ["# Anti-spoof catch rate", "",
             f"- Model: {antispoof.MODEL_NAME}, weights sha256 {antispoof.WEIGHTS_SHA256[:16]}, pretrained, not tuned",
             f"- Threshold: {threshold:g} (flagged when the probability of real speech is below it)", "",
             "| Measure | Flagged | Scored | Rate | Not scored |", "| --- | --- | --- | --- | --- |"]
    for folder in ("replayed", "cloned", "real"):
        rows = results[folder]
        flags = [flagged for _, _, flagged, _ in rows if flagged is not None]
        rate = f"{100 * sum(flags) / len(flags):.1f}%" if flags else "not measured (no files)"
        lines.append(f"| {RATES[folder]} | {sum(flags)} | {len(flags)} | {rate} | {len(rows) - len(flags)} |")
    lines += ["", "| Folder | File | Probability real | Result |", "| --- | --- | --- | --- |"]
    for folder in FOLDERS:
        for name, score, flagged, problem in results[folder]:
            shown = "" if score is None else f"{score:.4f}"
            outcome = f"error: {problem}" if problem else ("spoof" if flagged else "real")
            lines.append(f"| {folder} | {name} | {shown} | {outcome} |")
    return "\n".join(lines) + "\n"


def main() -> None:
    settings = Settings.from_env()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("root", type=Path, help="folder holding real/, replayed/ and cloned/")
    parser.add_argument("--model-dir", default=settings.antispoof_model_dir)
    parser.add_argument("--threshold", type=float, default=0.5, help="measured threshold (the service default, 0, flags nothing)")
    args = parser.parse_args()
    detector = antispoof.AasistDetector(args.model_dir)
    threshold = args.threshold
    sys.stdout.write(markdown(score_folders(args.root, detector, threshold), threshold))


if __name__ == "__main__":
    main()
