"""
Audio transcriber using OpenAI Whisper.
Transcribes a WAV file to text, optionally labelling who spoke each turn.
"""

import subprocess
import sys
import numpy as np
import whisper
from pathlib import Path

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
    """Transcribe one channel and return the words of its speech segments as (start, speaker, word).

    Words rather than segments, because a segment can span another speaker's turn on the other channel.
    """
    # Not carrying text over between windows keeps one hallucination from seeding the next.
    # Word timestamps are aligned to the audio: plain segment times drift over long silences.
    result = model.transcribe(audio, fp16=False, condition_on_previous_text=False, word_timestamps=True)
    return [
        (word["start"], speaker, word["word"].strip())
        for segment in result["segments"]
        if is_speech(segment, audio)
        for word in segment["words"]
        if word["word"].strip()
    ]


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


def transcribe_diarized(file_name, model_name, me_name):
    """Transcribe a 2-channel recording (ch0 = the user's mic, ch1 = everyone else) into speaker turns.

    Returns (text, diarized). Files that aren't 2-channel fall back to a plain transcription,
    with diarized = False.
    """
    if not Path(file_name).exists():
        print(f"Audio file not found: {file_name}")
        return None, False

    channels = channel_count(file_name)
    if channels != 2:
        print(
            f"Warning: diarization needs a 2-channel recording (mic + others), "
            f"but {file_name} has {channels or 'an unknown number of'} channel(s). "
            "Falling back to a plain transcription.",
            file=sys.stderr
        )
        return transcribe_audio(file_name, model_name), False

    try:
        print(f"\nLoading Whisper model '{model_name}'...")
        model = whisper.load_model(model_name)

        segments = []
        for channel, speaker in ((0, me_name), (1, OTHERS)):
            print(f"Transcribing channel {channel} ({speaker})...")
            segments += transcribe_channel(model, load_channel(file_name, channel), speaker)

        text = format_turns(merge_turns(segments))

        print("\n=== Transcription ===")
        print(text)
        print("=" * 50)

        return text, True

    except Exception as e:
        print(f"Error during transcription: {e}", file=sys.stderr)
        return None, False
