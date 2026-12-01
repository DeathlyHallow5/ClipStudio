"""Loads Whisper models on the NVIDIA graphics card when possible, else on the CPU.

Models stay loaded between runs, so the second analysis or export does not
wait for the model again.
"""
import os
import sys
import threading
from pathlib import Path

DEVICES = {"auto": "Авто", "cuda": "Видеокарта (NVIDIA)", "cpu": "Процессор"}

_models = {}
_lock = threading.Lock()
_gpu_error = None


def _add_cuda_libraries():
    """Make the DLLs from the nvidia-cublas-cu12 / nvidia-cudnn-cu12 pip
    packages (site-packages/nvidia/*/bin) visible to CTranslate2."""
    if sys.platform != "win32":
        return
    for base in map(Path, sys.path):
        for bin_dir in (base / "nvidia").glob("*/bin"):
            os.add_dll_directory(str(bin_dir))
            os.environ["PATH"] = str(bin_dir) + os.pathsep + os.environ.get("PATH", "")


_add_cuda_libraries()


def gpu_count():
    try:
        import ctranslate2
        return ctranslate2.get_cuda_device_count()
    except Exception:
        return 0


def _smoke_test(model):
    # Loading succeeds even without cuDNN/cuBLAS; the first real run is what
    # fails. One second of silence exercises the whole pipeline.
    import numpy as np
    segments, _ = model.transcribe(np.zeros(16000, dtype=np.float32), language="en", beam_size=1)
    list(segments)


def load(name, device="auto"):
    """Return (model, where) — where is a Russian label for status messages.

    device: "auto" (graphics card if it works, else CPU), "cuda" or "cpu".
    """
    global _gpu_error
    from faster_whisper import WhisperModel
    with _lock:
        if device == "cuda" or (device == "auto" and _gpu_error is None and gpu_count()):
            if (name, "cuda") in _models:
                return _models[name, "cuda"], "видеокарте"
            error = None
            for compute_type in ("float16", "int8_float32"):
                try:
                    model = WhisperModel(name, device="cuda", compute_type=compute_type)
                    _smoke_test(model)
                    _models[name, "cuda"] = model
                    return model, "видеокарте"
                except Exception as exc:
                    error = exc
            _gpu_error = str(error)
            if device == "cuda":
                raise RuntimeError("Не удалось запустить Whisper на видеокарте. Выбери в настройках "
                                   "«Авто» или «Процессор».\n\n" + _gpu_error[-600:])
        if (name, "cpu") not in _models:
            _models[name, "cpu"] = WhisperModel(name, device="cpu", compute_type="int8")
        return _models[name, "cpu"], "процессоре"


def gpu_problem():
    """Why the graphics card was skipped in "auto" mode, if it was."""
    return _gpu_error
