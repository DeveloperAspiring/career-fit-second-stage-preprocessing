"""Adapted from Memorilla, Apache-2.0. Only offline checkpoint loading is included."""
from pathlib import Path
import torch

CHECKPOINT_FILE = "memory.pt"
CONFIG_FILE = "config.json"
WRAPPER_PREFIXES = ("module.", "_orig_mod.")
MEMORY_PREFIX = "memory."


def checkpoint_file(path: str | Path) -> Path:
    """Return the ``memory.pt`` file for a checkpoint directory or file path.

    Args:
        path: A checkpoint directory or a path to a weights file.

    Returns:
        The weights file path.
    """
    path = Path(path).expanduser()
    return path / CHECKPOINT_FILE if path.is_dir() else path


def load_memory_state(path: str | Path) -> dict[str, torch.Tensor]:
    """Load memory-module weights from a checkpoint, normalising common wrappers.

    Accepts a plain state dict, a dict with a ``state_dict`` entry (training checkpoints), keys prefixed by the
    owning module (``memory.``) and keys prefixed by distributed or compiled wrappers.

    Args:
        path: A checkpoint directory or weights file.

    Returns:
        The memory module state dict on CPU.
    """
    state = torch.load(checkpoint_file(path), map_location="cpu", weights_only=True)
    if isinstance(state, dict) and isinstance(state.get("state_dict"), dict):
        state = state["state_dict"]

    for prefix in WRAPPER_PREFIXES:
        if state and all(key.startswith(prefix) for key in state):
            state = {key[len(prefix) :]: value for key, value in state.items()}

    if any(key.startswith(MEMORY_PREFIX) for key in state):
        state = {key[len(MEMORY_PREFIX) :]: value for key, value in state.items() if key.startswith(MEMORY_PREFIX)}
    return dict(state)
