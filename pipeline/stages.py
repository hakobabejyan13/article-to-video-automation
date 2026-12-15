"""Stage registry and run order.

A stage function takes a RunContext and returns an exit code (0 = continue).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from pipeline.paths import ArticlePaths

# Stage names that `--from` accepts, in order.
STAGE_NAMES = ["sentences", "scenes", "verify", "docs", "tts", "render", "mux", "check"]

DESCRIPTIONS = {
    "sentences": "split the article into numbered sentences and table rows (no LLM)",
    "scenes": "LLM writes the scenes JSON, citing sentences by number",
    "verify": "plain-code checker; errors go back to the LLM up to llm.max_retries",
    "docs": "script and fact sheet (again after tts, with timecodes)",
    "tts": "spoken text from the lexicon, one audio clip per scene, length check",
    "render": "Remotion renders the video, audio inside each scene",
    "mux": "FFmpeg adds the ducked music bed",
    "check": "ffprobe and sync checks on the final file",
}

REVIEW = "review"

# Full run order. `docs` runs twice; the review gate sits after the first `docs`.
RUN_ORDER = ["sentences", "scenes", "verify", "docs", REVIEW, "tts", "docs", "render", "mux", "check"]


@dataclass
class RunContext:
    paths: ArticlePaths
    config: dict
    meta: dict
    body: str
    review: bool = False
    log: list[str] = field(default_factory=list)
    # Set by `tts` when the voiceover missed video.target_seconds: the speaking rate
    # it measured, so the run can ask for new scenes at that rate.
    measured_wpm: float | None = None
    synth: object | None = None  # the loaded voice, kept for a second tts pass


def required_inputs(stage: str, p: ArticlePaths) -> list[Path]:
    """Files that must exist before `--from <stage>` may start."""
    needs = {
        "sentences": [p.article],
        "scenes": [p.article, p.sentences],
        "verify": [p.article, p.sentences, p.scenes],
        "docs": [p.article, p.sentences, p.scenes, p.verify_report],
        "tts": [p.article, p.sentences, p.scenes, p.verify_report],
        "render": [p.article, p.scenes, p.timing],
        "mux": [p.article, p.timing, p.render_out],
        "check": [p.article, p.timing, p.render_out, p.final_mp4, p.verify_report],
    }
    return needs[stage]


def plan_from(start: str | None) -> list[str]:
    """Steps to run: everything, or from the first occurrence of `start` on."""
    if start is None:
        return list(RUN_ORDER)
    if start not in STAGE_NAMES:
        raise ValueError(f"unknown stage: {start}")
    return RUN_ORDER[RUN_ORDER.index(start) :]


def _registry() -> dict[str, Callable[[RunContext], int]]:
    """The stage functions (imported late to keep `--help` fast)."""
    from pipeline import check, docs, mux, render, scenes, sentences, tts, verify

    return {
        "sentences": sentences.run,
        "scenes": scenes.run,
        "verify": verify.run,
        "docs": docs.run,
        "tts": tts.run,
        "render": render.run,
        "mux": mux.run,
        "check": check.run,
    }


STAGES: dict[str, Callable[[RunContext], int]] = _registry()
