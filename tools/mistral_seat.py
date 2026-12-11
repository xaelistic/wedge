"""Mistral seat: LLMAdapter wired to the vibe CLI (Athena's compliance route).

Mistral Large 4 prices the jobs: every offer goes through ``vibe -p`` to
api.mistral.ai (EU) and the reply is parsed into the canonical action dict.
The adapter keeps its own guardrails - a hard per-epoch call cap, mandate
floor/ceiling clipping, and a heuristic fallback whenever the reply is
late, malformed, or the CLI is missing - so a game never breaks on the
network. Imported lazily by the play tools only; the offline probes and
the arena never touch this module.

Stdlib only. ~20s per call (vibe startup dominates) - keep games short or
lower the cap.
"""
from __future__ import annotations

import pathlib
import shutil
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from wedge.agents.llm import LLMAdapter  # noqa: E402

NAME = "mistral"
MODEL_NOTE = "mistral-large-4-0 via vibe -p (api.mistral.ai, EU)"
TIMEOUT_S = 90.0


def vibe_transport(prompt: str, timeout: float = TIMEOUT_S) -> str:
    """One headless vibe call. Returns the JSON object from the reply."""
    if shutil.which("vibe") is None:
        raise RuntimeError("vibe CLI not found on PATH")
    proc = subprocess.run(
        ["vibe", "-p", prompt],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=timeout,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"vibe exited {proc.returncode}")
    text = proc.stdout.strip()
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no JSON object in the vibe reply")
    return text[start:end + 1]


def make_seat(seed: int = 0, cap: int = 200) -> LLMAdapter:
    """A mistral seat. One game is one epoch, so ``cap`` bounds the calls."""
    return LLMAdapter(transport=vibe_transport, calls_per_epoch_cap=cap, seed=seed)


__all__ = ["NAME", "MODEL_NOTE", "make_seat", "vibe_transport"]
