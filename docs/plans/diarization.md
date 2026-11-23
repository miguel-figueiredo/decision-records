# Plan: Speaker diarization for transcriptions

## Context
Transcriptions are plain Whisper text (`transcribe.py` returns only `result["text"]`), and `record.py` averages all input channels to mono. Summaries therefore can't say who proposed or decided what, and a future iteration (feedback on the user's own participation) needs to know which turns are the user's. Goal: when a skill asks for it, produce a timestamped, speaker-labelled transcript where the user is identified by name, entirely locally.

## Decisions (from grilling session)
- Local only; no third-party speech APIs.
- Opt-in per skill via frontmatter `diarize: true`; enabled now for `decision-records` and `meeting-summary`.
- User identified by channel: recorder saves 2-channel WAV (ch0 = mic, ch1 = mixdown of the other channels); `[recording] mic_channel` picks the mic input. Headphones assumed (no bleed handling).
- Each channel transcribed separately with Whisper, segments merged by start time; consecutive same-speaker segments merged into a turn.
- One audio file per meeting: a single 2-channel WAV. Channels are extracted in memory (ffmpeg piped to stdout), with no temp files.
- Timestamps come from Whisper's own segment `start` times. Both channels are in the same file, so they share one timeline and their segments can be merged directly. Times count recorded audio, so paused stretches are left out.
- Format: `[HH:MM:SS] Miguel: text`; others `Others` (step 3), later `Speaker 1..N` (step 5). Name from `[diarization] me`.
- Hallucination guard on per-channel runs: `condition_on_previous_text=False`, drop segments with `no_speech_prob > 0.6` and low `avg_logprob` (thresholds in code).
- Mono input + diarizing skill → warning + fallback (plain transcript; after step 5, pyannote with generic labels).
- `--transcription` input used as-is.
- `agent.py` appends one shared note to the system prompt when the transcript is diarized.
- pyannote step: `pyannote.audio` 4.x, `speaker-diarization-community-1`, token from `HF_TOKEN` or keychain `[diarization] hf_keychain_service`, auto speaker count; if it won't install on Python 3.14, stop and report.
- **No automated tests** (user decision, overrides the AGENTS.md Gherkin rule); each step has manual verification.
- On approval, this plan is copied to `docs/plans/diarization.md` (per AGENTS.md), and each step pauses for review before commit.

## Steps

### Step 1 — Record mic and system audio on separate channels
Commit: `Record mic and system audio on separate channels`
- `config.py`: `RecordingConfig.mic_channel: int = 0`; `config.example.toml` + README.
- `record.py`: replace the mono mixdown (TODO at line ~93) with a 2-column block `[block[:, mic], mean(other channels)]`, file opened with `channels=2`; `channels == 1` keeps mono.
- Non-diarized path unchanged: `whisper.load_audio` already downmixes to mono via ffmpeg (`-ac 1`).
- Verify: record a short call, check `soundfile.info()` shows 2 channels, ch0 has only your voice; `python agent.py meeting-summary --audio <file>` still works.

### Step 2 — Let skills request diarization
Commit: `Let skills request diarization`
- `agent.py` `load_skill`: return body + parsed frontmatter (simple `key: value` parsing, no new dependency); read `diarize`.
- `config.py`: optional `DiarizationConfig(me: str = "Me", hf_keychain_service: str | None = None)` under `[diarization]`; example config + README.
- Verify: print/inspect flag for a skill with and without `diarize: true`.

### Step 3 — Diarize two-channel recordings into you vs others
Commit: `Diarize two-channel recordings into me vs others`
- `transcribe.py`: new `transcribe_diarized(file_name, model_name, me_name)`:
  - `soundfile.info` → if not 2 channels, warn and return `transcribe_audio(...)` result (plain).
  - Extract each channel at 16 kHz mono float32 via ffmpeg (`-af pan=mono|c0=cN`, mirroring `whisper.audio.load_audio`); load model once.
  - `model.transcribe(audio, fp16=False, condition_on_previous_text=False)`; filter hallucinated segments.
  - Tag segments (`me_name` / `Others`), sort by `start`, merge consecutive same-speaker, format `[HH:MM:SS] Name: text`.
- `agent.py`: call `transcribe_diarized` when skill has `diarize`; append the shared speaker note to the system prompt when diarized output is produced.
- Verify: run on a 2-channel recording; check turns, timestamps, no "Thank you." turns during muted periods; mono `--audio` file prints warning and produces plain transcript.

### Step 4 — Enable diarization for decision-records and meeting-summary
Commit: `Enable diarization for decision-records and meeting-summary`
- Add `diarize: true` to `skills/decision-records/SKILL.md` and `skills/meeting-summary/SKILL.md` frontmatter; README section on diarization.
- Verify: end-to-end recording with `decision-records`; summary attributes decisions to speakers.

### Step 5 — Separate remote speakers with pyannote
Commit: `Separate remote speakers with pyannote`
- First: check `pyannote.audio` 4.x installs on Python 3.14 + torch 2.9.1; if not, stop and report.
- `requirements.txt` + README (HF token, accepting model terms).
- Token: `HF_TOKEN` env, else keychain via `[diarization] hf_keychain_service` (reuse pattern of `_api_key` in `summarize.py`).
- Run pyannote on the Others channel; assign each Others Whisper segment to the pyannote speaker with greatest time overlap → `Speaker 1..N`.
- Mono fallback becomes: pyannote on the whole file + Whisper, generic `Speaker N` labels (warning that the user can't be identified).
- Verify: call with 2+ remote participants shows distinct speakers; mono file yields `Speaker N` turns.
- The pyannote code (token lookup, pipeline loading, running it, renumbering/matching speakers) lives in its own module, `diarize.py` (see `docs/plans/diarize-module.md`), not in `transcribe.py`.

## Critical files
`record.py`, `transcribe.py`, `agent.py`, `config.py`, `config.example.toml`, `README.md`, `requirements.txt`, `skills/decision-records/SKILL.md`, `skills/meeting-summary/SKILL.md`.

## Deviations from the plan
- **`others_channels` config** (step 1, commit `e2c1202`): averaging every non-mic channel diluted the call audio when only a couple of the recorded channels actually carried it (e.g. 2 BlackHole channels out of 17). `RecordingConfig.others_channels: list[int] | None` (and `[recording] others_channels` in `config.toml`) picks which channels are mixed into ch1; `None` keeps the original behaviour (every channel except the mic).
- **Word-level timestamps** (step 3, commit `cad693d`): the plan called for merging per-segment Whisper timestamps. In practice a Whisper segment can span the other channel's turn, and segment `start` times drift over long silences on a single channel, putting turns out of order once both channels were merged. `transcribe_channel` now calls `model.transcribe(..., word_timestamps=True)` and returns per-word `(start, end, speaker, word)` tuples; turns are built from words instead of segments, which interleaves the two channels correctly.
- **Loudness gate (`MIN_SEGMENT_RMS`)** (step 3): beyond the planned `no_speech_prob`/`avg_logprob` hallucination guard, Whisper still invented text (e.g. "Thank you.") over a muted or silent channel that neither marker caught. `is_speech` additionally computes the segment's RMS from the channel audio and drops it below `MIN_SEGMENT_RMS = 0.001` (about -60 dBFS).
- **HF offline mode** (step 5, `diarize.py`): not in the original plan. Once the pyannote model checkpoint is found in the local Hugging Face cache, `_use_offline_hub_if_cached` flips `huggingface_hub`'s offline flag before loading the pipeline, so later runs make no request at all to huggingface.co (not even an update check), unless the user has already set `HF_HUB_OFFLINE`/`TRANSFORMERS_OFFLINE` themselves.
- **Telemetry opt-out** (step 5, `diarize.py`): not in the original plan. `pyannote.audio` 4.x normally phones usage telemetry home to `otel.pyannote.ai`; `load_diarization_pipeline` sets `PYANNOTE_METRICS_ENABLED=false` before importing `pyannote.audio`, unconditionally disabling it.
- **`hf_keychain_service` moved to step 5**: step 2's plan added `DiarizationConfig(me, hf_keychain_service)` together. In the actual implementation, `hf_keychain_service` wasn't added to `DiarizationConfig`/`config.example.toml` until step 5 (commit `35d31f2`), once pyannote (the only consumer of the token) actually landed; step 2 added only `me`.
