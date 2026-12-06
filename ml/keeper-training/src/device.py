"""Cross-vendor PyTorch device selection (NVIDIA CUDA, AMD ROCm, Windows DirectML, Apple MPS, CPU)."""

from contextlib import nullcontext
import os
import torch


def select_device(preferred: str | None = None) -> tuple[torch.device, str]:
    """Select the best available accelerator, or respect preferred/KEEPER_DEVICE override.

    Supported values: "auto", "cuda", "rocm", "directml", "dml", "mps", "cpu".
    """
    choice = (preferred or os.environ.get("KEEPER_DEVICE") or "auto").strip().lower()

    if choice in ("cuda", "rocm"):
        if not torch.cuda.is_available():
            raise RuntimeError(f"Requested device '{choice}', but torch.cuda.is_available() is False.")
        return _describe_cuda()

    if choice in ("directml", "dml") or choice.startswith(("directml:", "dml:")):
        idx = int(choice.split(":", 1)[1]) if ":" in choice else None
        return _load_directml(required=True, explicit_index=idx)

    if choice == "mps":
        if not (hasattr(torch.backends, "mps") and torch.backends.mps.is_available()):
            raise RuntimeError("Requested device 'mps', but Apple MPS is not available.")
        return torch.device("mps"), "mps (Apple Silicon)"

    if choice == "cpu":
        return torch.device("cpu"), "cpu"

    if choice != "auto":
        raise ValueError(f"Unknown device '{choice}'. Expected auto|cuda|rocm|directml|mps|cpu.")

    # Auto-detect priority: CUDA/ROCm -> Windows DirectML (AMD/Intel) -> Apple MPS -> CPU
    if torch.cuda.is_available():
        return _describe_cuda()

    dml = _load_directml(required=False)
    if dml is not None:
        return dml

    if hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
        return torch.device("mps"), "mps (Apple Silicon)"

    return torch.device("cpu"), "cpu"


def _describe_cuda() -> tuple[torch.device, str]:
    backend = "rocm" if getattr(torch.version, "hip", None) else "cuda"
    try:
        name = torch.cuda.get_device_name(0)
    except Exception:
        name = "GPU 0"
    return torch.device("cuda"), f"{backend} ({name})"


def _load_directml(required: bool, explicit_index: int | None = None) -> tuple[torch.device, str] | None:
    try:
        import torch_directml  # type: ignore[import-not-found]
    except ImportError:
        if required:
            raise RuntimeError(
                "Requested DirectML, but 'torch-directml' is not installed. "
                "Install it with: pip install torch-directml"
            )
        return None

    count = torch_directml.device_count()
    if count <= 0:
        if required:
            raise RuntimeError("No DirectML GPU devices found.")
        return None

    def clean_name(i: int) -> str:
        try:
            return torch_directml.device_name(i).rstrip("\x00").strip()
        except Exception:
            return f"DirectML GPU {i}"

    if explicit_index is not None:
        chosen = explicit_index
    else:
        # Prefer discrete GPUs over integrated/software adapters when multiple adapters exist.
        integrated_markers = (
            "microsoft basic render",
            "amd radeon(tm) graphics",
            "radeon(tm) graphics",
            "intel(r) uhd",
            "intel(r) hd",
            "intel(r) iris",
        )
        chosen = torch_directml.default_device()
        for i in range(count):
            lower = clean_name(i).lower()
            if not any(m in lower for m in integrated_markers):
                chosen = i
                break

    dev = torch_directml.device(chosen)
    return dev, f"directml:{chosen} ({clean_name(chosen)})"


def autocast_context(device: torch.device):
    """Return an appropriate mixed-precision autocast context for the active device."""
    if device.type == "cuda":
        bf16_ok = hasattr(torch.cuda, "is_bf16_supported") and torch.cuda.is_bf16_supported()
        dtype = torch.bfloat16 if bf16_ok else torch.float16
        return torch.amp.autocast("cuda", dtype=dtype, enabled=True)
    return nullcontext()


def pin_memory_for(device: torch.device) -> bool:
    return device.type == "cuda"
