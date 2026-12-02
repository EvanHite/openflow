"""Downloading and loading the speech models (Parakeet v3 and Silero VAD)."""

from __future__ import annotations

import logging
import time
from pathlib import Path

from . import paths

log = logging.getLogger(__name__)

ASR_MODEL = "nemo-parakeet-tdt-0.6b-v3"
VAD_MODEL = "silero"


def asr_dir(quantization: str | None) -> Path:
    return paths.MODELS_DIR / f"parakeet-tdt-0.6b-v3-{quantization or 'fp32'}"


def vad_dir() -> Path:
    return paths.MODELS_DIR / "silero-vad"


def download(quantization: str | None = "int8") -> None:
    """Fetch model files from Hugging Face into the models folder (once)."""
    from onnx_asr.loader import create_asr_resolver, create_vad_resolver

    paths.MODELS_DIR.mkdir(parents=True, exist_ok=True)
    create_asr_resolver(ASR_MODEL, asr_dir(quantization), offline=False).resolve_model(quantization=quantization)
    create_vad_resolver(VAD_MODEL, vad_dir(), offline=False).resolve_model()


def is_downloaded(quantization: str | None = "int8") -> bool:
    d = asr_dir(quantization)
    suffix = f".{quantization}" if quantization else ""
    needed = [d / f"encoder-model{suffix}.onnx", d / f"decoder_joint-model{suffix}.onnx", d / "vocab.txt"]
    return all(p.is_file() for p in needed) and (vad_dir() / "silero_vad.onnx").is_file()


def providers_for(device: str) -> list[str]:
    if device == "dml":
        return ["DmlExecutionProvider", "CPUExecutionProvider"]
    if device == "cuda":
        return ["CUDAExecutionProvider", "CPUExecutionProvider"]
    return ["CPUExecutionProvider"]


def load_asr(quantization: str | None = "int8", device: str = "cpu", threads: int = 0):
    """Load Parakeet. threads=0 lets onnxruntime pick (one per physical core)."""
    import onnx_asr
    import onnxruntime as rt

    opts = rt.SessionOptions()
    if threads:
        opts.intra_op_num_threads = threads
    opts.inter_op_num_threads = 1
    t0 = time.perf_counter()
    model = onnx_asr.load_model(
        ASR_MODEL,
        asr_dir(quantization),
        quantization=quantization,
        sess_options=opts,
        providers=providers_for(device),
    )
    log.info("speech model loaded in %.2fs (%s, %s)", time.perf_counter() - t0, quantization, device)
    return model


def vad_model_path() -> Path:
    return vad_dir() / "silero_vad.onnx"
