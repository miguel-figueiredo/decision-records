"""
Loads config.toml into a Config object.
"""

import os
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

DEFAULT_CONFIG_PATH = Path(__file__).parent / "config.toml"


@dataclass(frozen=True)
class RecordingConfig:
    device: int | str  # index, or (part of) the device name, which survives devices being plugged in
    sample_rate: int
    channels: int
    dtype: str = "int16"
    mic_channel: int = 0
    others_channels: list[int] | None = None  # None: every channel except the mic


@dataclass(frozen=True)
class TranscriptionConfig:
    whisper_model: str


@dataclass(frozen=True)
class DiarizationConfig:
    me: str = "Me"  # How the user's own turns are labelled in diarized transcriptions
    hf_keychain_service: str | None = None  # macOS keychain item holding the Hugging Face token for pyannote


@dataclass(frozen=True)
class SummarizationConfig:
    model: str
    base_url: str | None = None
    keychain_service: str | None = None


@dataclass(frozen=True)
class Config:
    recording: RecordingConfig
    transcription: TranscriptionConfig
    summarization: SummarizationConfig
    diarization: DiarizationConfig


def load_config(path=DEFAULT_CONFIG_PATH):
    """Read the TOML config file and return a Config object. Exits on a missing or invalid file."""
    path = Path(path)
    if not path.exists():
        print(
            f"Config file not found: {path}. "
            f"Copy {path.with_name('config.example.toml').name} to {path.name} and adjust it.",
            file=sys.stderr
        )
        sys.exit(1)

    try:
        with path.open("rb") as f:
            data = tomllib.load(f)
        summarization = data["summarization"]
        # ANTHROPIC_BASE_URL takes precedence over the config file, as in Claude Code
        summarization["base_url"] = os.environ.get("ANTHROPIC_BASE_URL") or summarization.get("base_url")
        config = Config(
            recording=RecordingConfig(**data["recording"]),
            transcription=TranscriptionConfig(**data["transcription"]),
            summarization=SummarizationConfig(**summarization),
            diarization=DiarizationConfig(**data.get("diarization", {})),
        )
    except (tomllib.TOMLDecodeError, KeyError, TypeError) as e:
        print(f"Invalid config file {path}: {e}", file=sys.stderr)
        sys.exit(1)

    if not config.summarization.base_url:
        print(
            f"No AI gateway URL configured: set summarization.base_url in {path} "
            "or the ANTHROPIC_BASE_URL environment variable.",
            file=sys.stderr
        )
        sys.exit(1)

    # The API key itself never goes in the config file: it comes from ANTHROPIC_API_KEY or the keychain
    if not os.environ.get("ANTHROPIC_API_KEY") and not config.summarization.keychain_service:
        print(
            f"No API key source configured: set the ANTHROPIC_API_KEY environment variable "
            f"or summarization.keychain_service in {path}.",
            file=sys.stderr
        )
        sys.exit(1)
    return config
