"""Local speaker diarization with pyannote.audio"""

import os
import subprocess
import sys

from keychain import read_secret

# Gated model: terms must be accepted at https://huggingface.co/pyannote/speaker-diarization-community-1
PYANNOTE_MODEL = "pyannote/speaker-diarization-community-1"


def _hf_token(hf_keychain_service):
    """Resolve the Hugging Face token for the gated pyannote model.

    HF_TOKEN takes precedence; otherwise the macOS keychain item named by hf_keychain_service.
    None if neither is configured, so huggingface_hub falls back to a cached `hf auth login`.
    """
    token = os.environ.get("HF_TOKEN")
    if token:
        return token
    if hf_keychain_service:
        try:
            return read_secret(hf_keychain_service)
        except subprocess.CalledProcessError:
            return None
    return None


def _model_cached(checkpoint):
    """True if the pipeline's config is already in the local Hugging Face cache."""
    import huggingface_hub
    return isinstance(huggingface_hub.try_to_load_from_cache(checkpoint, "config.yaml"), str)


def _use_offline_hub_if_cached(checkpoint):
    """Switch huggingface_hub to offline mode when checkpoint is already cached, so loading the
    pipeline makes no request at all (not even an update check) to huggingface.co.

    huggingface_hub reads this flag from a module-level variable on every request, so setting it
    here -- after huggingface_hub has already been imported -- is still honoured. An HF_HUB_OFFLINE
    or TRANSFORMERS_OFFLINE already set by the user is left untouched either way.
    """
    import huggingface_hub.constants as hf_constants

    if "HF_HUB_OFFLINE" in os.environ or "TRANSFORMERS_OFFLINE" in os.environ:
        return
    if _model_cached(checkpoint):
        hf_constants.HF_HUB_OFFLINE = True
        print(f"'{checkpoint}' is already cached locally; running pyannote offline (no network requests).")
    else:
        print(f"'{checkpoint}' isn't cached yet; downloading it once (future runs will be offline).")


def load_diarization_pipeline(hf_keychain_service):
    """Load the pyannote speaker diarization pipeline, with telemetry disabled.

    Call once per run. Returns None (with a warning on stderr) if it can't be loaded -- no token,
    gated model terms not accepted, or a download/runtime error -- so a diarization failure never
    fails the whole run.
    """
    # Read once at import time by pyannote.audio.telemetry, so it must be set before that import.
    os.environ["PYANNOTE_METRICS_ENABLED"] = "false"
    try:
        _use_offline_hub_if_cached(PYANNOTE_MODEL)
        from pyannote.audio import Pipeline

        print(f"Loading pyannote speaker diarization pipeline ({PYANNOTE_MODEL})...")
        return Pipeline.from_pretrained(PYANNOTE_MODEL, token=_hf_token(hf_keychain_service))
    except Exception as e:
        print(
            f"Warning: couldn't load the pyannote speaker diarization pipeline ({e}). "
            "Remote participants will stay labelled 'Others' instead of being split by speaker. "
            f"Accept the model terms at https://huggingface.co/{PYANNOTE_MODEL}, then configure a "
            "Hugging Face token: the HF_TOKEN environment variable, or [diarization] hf_keychain_service "
            "in config.toml.",
            file=sys.stderr
        )
        return None


def diarize_speakers(pipeline, audio, sample_rate):
    """Run the pyannote pipeline on a 16 kHz mono float32 array.

    Returns non-overlapping (start, end, label) speaker turns (pyannote's
    exclusive_speaker_diarization, meant for aligning with a transcription).
    """
    import torch

    waveform = torch.from_numpy(audio).unsqueeze(0)
    output = pipeline({"waveform": waveform, "sample_rate": sample_rate})
    return [(segment.start, segment.end, label) for segment, label in output.exclusive_speaker_diarization]


def renumber_speakers(turns):
    """Rename pyannote labels to 'Speaker 1', 'Speaker 2', ... in order of first appearance."""
    order = []
    for start, end, label in sorted(turns):
        if label not in order:
            order.append(label)
    names = {label: f"Speaker {i + 1}" for i, label in enumerate(order)}
    return [(start, end, names[label]) for start, end, label in turns]


def _overlap(a_start, a_end, b_start, b_end):
    return max(0.0, min(a_end, b_end) - max(a_start, b_start))


def _gap(a_start, a_end, b_start, b_end):
    """Distance between two intervals; 0 if they touch or overlap."""
    if a_end <= b_start:
        return b_start - a_end
    if b_end <= a_start:
        return a_start - b_end
    return 0.0


def assign_speaker(start, end, turns):
    """Label of the turn (start, end, label) overlapping [start, end] the most, or -- if none
    overlaps -- the nearest turn."""
    best_overlap = max(turns, key=lambda turn: _overlap(start, end, turn[0], turn[1]))
    if _overlap(start, end, best_overlap[0], best_overlap[1]) > 0:
        return best_overlap[2]
    return min(turns, key=lambda turn: _gap(start, end, turn[0], turn[1]))[2]


def relabel_words(words, turns):
    """Replace each word's speaker with the label of the pyannote turn it belongs to.

    Unchanged if turns is empty (pyannote found no speech on the channel): each word keeps its
    existing label instead of assign_speaker being asked to pick from no turns at all.
    """
    if not turns:
        return words
    return [(start, end, assign_speaker(start, end, turns), word) for start, end, speaker, word in words]
