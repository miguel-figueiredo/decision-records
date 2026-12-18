"""
Orchestrates recording, transcription, and summarization.

Usage:
    python agent.py <skill>
    python agent.py <skill> --transcription <file>
    python agent.py <skill> --audio <file>

    <skill>              Name of a skill file in skills/ (without .md extension)
    --transcription      Path to a transcription file. Skips recording and transcription.
    --audio              Path to an audio file. Skips recording but still transcribes.
"""

import sys
import re
import argparse
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from record import list_audio_devices, record_audio
from transcribe import transcribe_audio, transcribe_diarized, save_words, load_words
from summarize import summarize
from config import load_config


@dataclass(frozen=True)
class Skill:
    prompt: str
    diarize: bool = False


def parse_frontmatter(text):
    """Read the top-level `key: value` lines of YAML frontmatter into a dict of strings."""
    meta = {}
    for line in text.splitlines():
        key, sep, value = line.partition(":")
        if sep and not line.startswith((" ", "\t")):
            meta[key.strip()] = value.strip().strip('"\'')
    return meta


def load_skill(name):
    """Load skills/<name>/SKILL.md: its body becomes the prompt, its frontmatter the settings."""
    path = Path(__file__).parent / "skills" / name / "SKILL.md"
    if not path.exists():
        print(f"Skill not found: {path}", file=sys.stderr)
        sys.exit(1)
    content = path.read_text(encoding="utf-8")
    meta = {}
    match = re.match(r"^---\n(.*?)\n---\n", content, flags=re.DOTALL)
    if match:
        meta = parse_frontmatter(match.group(1))
        content = content[match.end():]
    return Skill(prompt=content.strip(), diarize=meta.get("diarize", "").lower() == "true")


DIARIZED_LINE = re.compile(r"^\[\d{2}:\d{2}:\d{2}\] [^:]+: ", re.MULTILINE)


def looks_diarized(transcription):
    """True for a transcription in the `[HH:MM:SS] Speaker: text` format written by transcribe_diarized."""
    return bool(DIARIZED_LINE.match(transcription.lstrip()))


def speaker_note(me_name):
    """Explains the diarized transcription format to the summarizer.

    `me_name` may not appear at all: a recording with no separate mic channel can't identify the
    user, and labels everyone (the user included) `Speaker 1`, `Speaker 2`, etc.
    """
    return (
        "\n\n## Speakers\n\n"
        "The transcription is diarized: each line is `[HH:MM:SS] Speaker: text`, where the time counts "
        "from the start of the recording. "
        f"`{me_name}`, if present, is the user who recorded the meeting; every other label "
        "(including `Speaker 1`, `Speaker 2`, etc. if the user isn't identified by name) is another participant. "
        "Attribute decisions, proposals, and action items to the speakers who made them "
        "when the transcription makes that clear."
    )


def list_skills():
    skills_dir = Path(__file__).parent / "skills"
    return sorted(p.name for p in skills_dir.iterdir() if (p / "SKILL.md").exists())


def main():
    skills = list_skills()
    parser = argparse.ArgumentParser(description="Record, transcribe, and summarize audio.")
    parser.add_argument("skill", choices=skills, help="Skill to use for summarization.")
    parser.add_argument(
        "--transcription",
        metavar="FILE",
        type=Path,
        help="Path to a transcription file. Skips recording and transcription.",
    )
    parser.add_argument(
        "--audio",
        metavar="FILE",
        type=Path,
        help="Path to an audio file. Skips recording but still transcribes.",
    )
    args = parser.parse_args()
    config = load_config()

    if args.transcription and args.audio:
        parser.error("--transcription and --audio are mutually exclusive.")

    skill = load_skill(args.skill)
    if skill.diarize:
        print(f"Skill '{args.skill}' requests diarization.")

    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    transcription_path = Path(f"transcriptions/transcription_{timestamp}.txt")
    summary_path = Path(f"summaries/summary_{timestamp}.md")
    transcription_path.parent.mkdir(exist_ok=True)
    summary_path.parent.mkdir(exist_ok=True)

    if args.transcription:
        if not args.transcription.exists():
            print(f"Transcription file not found: {args.transcription}", file=sys.stderr)
            sys.exit(1)
        transcription = args.transcription.read_text(encoding="utf-8")
        diarized = looks_diarized(transcription)
        words = load_words(args.transcription.with_suffix(".words.json"))
    else:
        if args.audio:
            if not args.audio.exists():
                print(f"Audio file not found: {args.audio}", file=sys.stderr)
                sys.exit(1)
            audio_file = str(args.audio)
        else:
            audio_file = f"audio/output_{timestamp}.wav"
            Path("audio").mkdir(exist_ok=True)

            print("=== Audio Recorder & Transcriber ===\n")
            list_audio_devices()

            if not record_audio(
                config.recording.device, config.recording.sample_rate,
                config.recording.channels, audio_file, config.recording.dtype,
                config.recording.mic_channel, config.recording.others_channels
            ):
                print("Recording failed.")
                return

        if skill.diarize:
            transcription, diarized, words = transcribe_diarized(
                audio_file, config.transcription.whisper_model, config.diarization.me,
                config.diarization.hf_keychain_service
            )
        else:
            transcription = transcribe_audio(audio_file, config.transcription.whisper_model)
            diarized, words = False, None
        if not transcription:
            print("No transcription available.")
            return

        transcription_path.write_text(transcription, encoding="utf-8")
        print(f"Transcription saved to {transcription_path}")

        if words:
            words_path = transcription_path.with_suffix(".words.json")
            save_words(words_path, words)
            print(f"Words saved to {words_path}")

    system_prompt = skill.prompt
    if diarized:
        system_prompt += speaker_note(config.diarization.me)

    print("\nSummarizing with AI gateway...")
    summary = summarize(
        transcription, config.summarization.model,
        base_url=config.summarization.base_url,
        keychain_service=config.summarization.keychain_service,
        system_prompt=system_prompt
    )
    if not summary:
        print("Summarization failed.")
        return

    print("\n=== Summary ===")
    print(summary)
    print("=" * 50)

    summary_path.write_text(summary, encoding="utf-8")
    print(f"\nSummary saved to {summary_path}")


if __name__ == "__main__":
    main()
