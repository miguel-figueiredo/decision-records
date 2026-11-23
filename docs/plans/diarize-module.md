# Plan: Extract pyannote diarization into `diarize.py`

## Context
The step-5 work (separating remote speakers with pyannote) is uncommitted, and it added about 120 lines of pyannote code to `transcribe.py`: Hugging Face token lookup, offline-cache handling, loading the pipeline, running it, renumbering speakers, and matching words to speaker turns. All of that is a separate concern from Whisper transcription. The goal is to move it into its own module, `diarize.py`, before step 5 is committed, so that step 5 lands already split. Behaviour stays exactly the same.

Decisions (from the questions):
- Scope: **only the pyannote code** moves. `transcribe.py` keeps Whisper, channel I/O, the turn merge/format helpers, `_diarize_two_channel`, `_diarize_mono` and `transcribe_diarized`.
- This is **folded into step 5**: one commit, with no separate refactor commit.
- **No automated tests**, the same as the diarization plan. Verification is manual.

## Step list
1. **Separate remote speakers with pyannote (with `diarize.py`)**. This is step 5 of `docs/plans/diarization.md`, restructured.
   Commit: `Separate remote speakers with pyannote`

## Step 1 — implementation
New `diarize.py` (with a docstring: "Local speaker diarization with pyannote.audio"). Move these unchanged from `transcribe.py`:
- `PYANNOTE_MODEL` and its gated-model comment
- `_hf_token`, `_model_cached`, `_use_offline_hub_if_cached`
- `load_diarization_pipeline`
- `diarize_speakers`: add a `sample_rate` parameter so `diarize.py` doesn't import `transcribe`/`whisper` (this avoids a circular import). Callers pass `SAMPLE_RATE`.
- `renumber_speakers`, `_overlap`, `_gap`, `assign_speaker`, `relabel_words`
- The imports `os`, `subprocess`, `sys` and `from keychain import read_secret` move with them.

`transcribe.py`:
- `from diarize import load_diarization_pipeline, diarize_speakers, renumber_speakers, relabel_words`
- Remove the `os` and `keychain` imports, which are no longer used there. `subprocess` stays, because `channel_count` and `load_channel` use it.
- `_diarize_two_channel` and `_diarize_mono` call `diarize_speakers(pipeline, audio, SAMPLE_RATE)`.
- Update the `transcribe_channel` docstring reference to `diarize.diarize_speakers`.

`agent.py`: no change, because it still imports `transcribe_audio, transcribe_diarized` from `transcribe`.

README "Files" section: add a **`diarize.py`** entry, change the `transcribe.py` line to say it uses `diarize.py` for pyannote, and update the `keychain.py` line (the Hugging Face token is now read by `diarize.py`).

`docs/plans/diarization.md` step 5: note that the pyannote code lives in `diarize.py`. Copy this plan to `docs/plans/diarize-module.md`.

## Tests (Gherkin, verified manually per the user's decision)
```gherkin
Feature: pyannote code lives in diarize.py
  Scenario: Modules import cleanly
    When I run `python -c "import diarize, transcribe, agent"`
    Then it exits with no error

  Scenario: transcribe.py has no pyannote internals left
    When I grep transcribe.py for "pyannote|_hf_token|PYANNOTE_MODEL|read_secret"
    Then only comments and docstrings match

  Scenario: Two-channel diarized run is unchanged
    Given a 2-channel recording in audio/
    When I run `python agent.py meeting-summary --audio <file>`
    Then the transcription has "[HH:MM:SS] Me:" and "Speaker N:" lines as before

  Scenario: Mono file still diarizes with generic labels
    Given a mono audio file
    When I run `python agent.py meeting-summary --audio <file>`
    Then the warning about not identifying the user is printed
    And the turns are labelled "Speaker N"
```

## Review gates
Per AGENTS.md: an agent implements the step, then I stop for your review. I commit only after you approve.
