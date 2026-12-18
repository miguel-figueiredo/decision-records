"""
Audio transcriber using OpenAI Whisper.
Transcribes a WAV file to text, optionally labelling who spoke each turn.
"""

import json
import subprocess
import sys
import numpy as np
import whisper
from pathlib import Path

from diarize import load_diarization_pipeline, diarize_speakers, renumber_speakers, relabel_words

SAMPLE_RATE = whisper.audio.SAMPLE_RATE

# Whisper's own markers for a segment that is probably not speech
NO_SPEECH_PROB = 0.6
MIN_AVG_LOGPROB = -1.0
# Segments quieter than this (RMS, full scale = 1.0, about -60 dBFS) are treated as silence:
# Whisper tends to invent text ("Thank you.") over a silent or muted channel
MIN_SEGMENT_RMS = 0.001

OTHERS = "Others"


def transcribe_audio(file_name, model_name):
    """Transcribe the recorded audio using Whisper."""
    if not Path(file_name).exists():
        print(f"Audio file not found: {file_name}")
        return None

    try:
        print(f"\nLoading Whisper model '{model_name}'...")
        model = whisper.load_model(model_name)

        print("Transcribing audio...")
        result = model.transcribe(file_name, fp16=False)

        print("\n=== Transcription ===")
        print(result["text"])
        print("=" * 50)

        if "language" in result:
            print(f"Detected language: {result['language']}")

        return result["text"]

    except Exception as e:
        print(f"Error during transcription: {e}", file=sys.stderr)
        return None


def channel_count(file_name):
    """Number of channels in the first audio stream, or None if ffprobe can't tell."""
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a:0",
         "-show_entries", "stream=channels", "-of", "csv=p=0", file_name],
        capture_output=True, text=True
    )
    try:
        return int(result.stdout.strip())
    except ValueError:
        return None


def load_channel(file_name, channel):
    """Load one channel of an audio file as 16 kHz mono float32, the way whisper.load_audio loads a file."""
    cmd = [
        "ffmpeg", "-nostdin", "-threads", "0", "-i", file_name,
        "-af", f"pan=mono|c0=c{channel}",
        "-f", "s16le", "-ac", "1", "-acodec", "pcm_s16le", "-ar", str(SAMPLE_RATE), "-"
    ]
    out = subprocess.run(cmd, capture_output=True, check=True).stdout
    return np.frombuffer(out, np.int16).astype(np.float32) / 32768.0


def is_speech(segment, audio):
    """False for segments Whisper marks as probably silent, or that are too quiet on this channel."""
    if segment["no_speech_prob"] > NO_SPEECH_PROB and segment["avg_logprob"] < MIN_AVG_LOGPROB:
        return False
    chunk = audio[int(segment["start"] * SAMPLE_RATE):int(segment["end"] * SAMPLE_RATE)]
    if chunk.size == 0 or np.sqrt(np.mean(chunk ** 2)) < MIN_SEGMENT_RMS:
        return False
    return bool(segment["text"].strip())


def transcribe_channel(model, audio, speaker):
    """Transcribe one channel and return the words of its speech segments as (start, end, speaker, word).

    Words rather than segments, because a segment can span another speaker's turn on the other channel.
    The end time lets a pyannote speaker turn (see diarize.diarize_speakers) be matched to each word.
    """
    # Not carrying text over between windows keeps one hallucination from seeding the next.
    # Word timestamps are aligned to the audio: plain segment times drift over long silences.
    result = model.transcribe(audio, fp16=False, condition_on_previous_text=False, word_timestamps=True)
    return [
        (word["start"], word["end"], speaker, word["word"].strip())
        for segment in result["segments"]
        if is_speech(segment, audio)
        for word in segment["words"]
        if word["word"].strip()
    ]


def drop_word_ends(words):
    """Drop each word's end time: the (start, speaker, word) triples merge_turns/format_turns use."""
    return [(start, speaker, word) for start, end, speaker, word in words]


def merge_turns(segments):
    """Sort words (or segments) by start time and join consecutive ones of the same speaker into turns."""
    turns = []
    for start, speaker, text in sorted(segments):
        if turns and turns[-1][1] == speaker:
            turns[-1] = (turns[-1][0], speaker, f"{turns[-1][2]} {text}")
        else:
            turns.append((start, speaker, text))
    return turns


def format_timestamp(seconds):
    seconds = int(seconds)
    return f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


def format_turns(turns):
    return "\n".join(f"[{format_timestamp(start)}] {speaker}: {text}" for start, speaker, text in turns)


def save_words(path, words):
    """Write a word list (as returned by transcribe_diarized) to path as JSON."""
    Path(path).write_text(
        json.dumps([
            {"start": start, "end": end, "speaker": speaker, "word": word}
            for start, end, speaker, word in words
        ]),
        encoding="utf-8"
    )


def load_words(path):
    """Read a word list saved by save_words. None if path doesn't exist."""
    path = Path(path)
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    return [(entry["start"], entry["end"], entry["speaker"], entry["word"]) for entry in data]


def _diarize_two_channel(file_name, model_name, me_name, hf_keychain_service):
    """Diarize a 2-channel recording: ch0 stays me_name, ch1 is split into Speaker 1..N by pyannote
    (or stays Others if pyannote can't run or fails).

    Returns (text, words): words is the merged (start, end, speaker, word) list -- me_words plus
    the relabelled others_words, sorted by start -- the same words format_turns' text is built
    from, just before drop_word_ends discards the end time merge_turns doesn't need.
    """
    print(f"\nLoading Whisper model '{model_name}'...")
    model = whisper.load_model(model_name)

    print(f"Transcribing channel 0 ({me_name})...")
    me_words = transcribe_channel(model, load_channel(file_name, 0), me_name)

    print(f"Transcribing channel 1 ({OTHERS})...")
    others_audio = load_channel(file_name, 1)
    others_words = transcribe_channel(model, others_audio, OTHERS)

    pipeline = load_diarization_pipeline(hf_keychain_service)
    if pipeline is not None:
        try:
            turns = renumber_speakers(diarize_speakers(pipeline, others_audio, SAMPLE_RATE))
            others_words = relabel_words(others_words, turns)
        except Exception as e:
            print(
                f"Warning: pyannote failed while diarizing ({e}). Remote participants stay labelled "
                f"'{OTHERS}' instead of being split by speaker.",
                file=sys.stderr
            )

    words = sorted(me_words + others_words)
    return format_turns(merge_turns(drop_word_ends(words))), words


def _diarize_mono(file_name, model_name, hf_keychain_service, channels):
    """Diarize a non-2-channel recording: pyannote splits the whole file into Speaker 1..N.

    There's no separate mic channel, so the user can't be told apart from everyone else. Falls
    back to a plain transcription (no diarization) if pyannote can't run or fails, as before step 5.
    """
    pipeline = load_diarization_pipeline(hf_keychain_service)
    if pipeline is None:
        print(
            f"Warning: without pyannote, diarization needs a 2-channel recording (mic + others), "
            f"but {file_name} has {channels or 'an unknown number of'} channel(s). "
            "Falling back to a plain transcription.",
            file=sys.stderr
        )
        return transcribe_audio(file_name, model_name), False

    # Diarize before transcribing, so a pyannote failure falls back without a wasted transcription.
    audio = whisper.audio.load_audio(file_name)
    try:
        turns = renumber_speakers(diarize_speakers(pipeline, audio, SAMPLE_RATE))
    except Exception as e:
        print(
            f"Warning: pyannote failed while diarizing ({e}). Falling back to a plain transcription.",
            file=sys.stderr
        )
        return transcribe_audio(file_name, model_name), False

    print(
        "Warning: this isn't a 2-channel recording, so the user can't be identified by channel; "
        "every speaker, including the user, will be labelled 'Speaker N'.",
        file=sys.stderr
    )

    print(f"\nLoading Whisper model '{model_name}'...")
    model = whisper.load_model(model_name)

    print(f"Transcribing channel ({OTHERS})...")
    words = transcribe_channel(model, audio, OTHERS)
    words = relabel_words(words, turns)

    return format_turns(merge_turns(drop_word_ends(words))), True


def transcribe_diarized(file_name, model_name, me_name, hf_keychain_service=None):
    """Transcribe a recording into speaker turns, identifying the user by channel where possible.

    2-channel recordings (ch0 = the user's mic, ch1 = everyone else): each channel is transcribed
    separately; ch1 is split into `Speaker 1..N` by pyannote (local diarization), ch0 stays
    `me_name`. Other files: Whisper transcribes the mono mix and pyannote splits the whole
    recording into `Speaker 1..N` -- the user can't be identified from a single channel, so a
    warning is printed. If pyannote can't run: the 2-channel case keeps the `Others` label; the
    other case falls back fully to a plain transcription, as it did before pyannote.

    Returns (text, diarized, words). words is the merged (start, end, speaker, word) list from
    the 2-channel path, or None for mono / fallback / error paths (no per-word data to save).
    """
    if not Path(file_name).exists():
        print(f"Audio file not found: {file_name}")
        return None, False, None

    try:
        channels = channel_count(file_name)
        if channels == 2:
            text, words = _diarize_two_channel(file_name, model_name, me_name, hf_keychain_service)
            diarized = True
        else:
            text, diarized = _diarize_mono(file_name, model_name, hf_keychain_service, channels)
            words = None

        if diarized:
            print("\n=== Transcription ===")
            print(text)
            print("=" * 50)
        return text, diarized, words

    except Exception as e:
        print(f"Error during transcription: {e}", file=sys.stderr)
        return None, False, None
