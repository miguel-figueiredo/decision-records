# Decision Records

Records audio from your microphone, transcribes it using OpenAI Whisper, and summarizes it with Claude through an AI gateway.

## Requirements

- Python 3.7+
- [pip](https://pip.pypa.io/en/stable/)

## Installation

### 1. Clone the repository or download the files

### 2. Set up a Python virtual environment

**macOS/Linux:**
```sh
python3 -m venv .venv
source .venv/bin/activate
```

**Windows:**
```sh
python -m venv .venv
.venv\Scripts\activate
```

### 3. Install dependencies

```sh
pip install -r requirements.txt
```

### 4. Create your configuration

```sh
cp config.example.toml config.toml
```

Then edit `config.toml` (see [Configuration](#configuration)). `config.toml` is ignored by git, so your local settings stay out of the repository.

### 5. Install ffmpeg

Whisper uses `ffmpeg` to read audio, and diarization uses it (and `ffprobe`) to split a recording into channels:

- **macOS:** `brew install ffmpeg`
- **Ubuntu:** `sudo apt-get install ffmpeg`
- **Windows:** Download from [ffmpeg.org](https://ffmpeg.org/download.html) and add to PATH.

## Usage

```sh
python agent.py
```

- Lists available audio devices
- Starts recording from the configured device
- Press Enter to stop recording
- Transcribes the audio using Whisper
- Summarizes the transcription with Claude through the AI gateway

## Diarization

Skills whose frontmatter sets `diarize: true` (currently `decision-records` and `meeting-summary`) get a transcription that says who spoke each turn. Remote participants are split into distinct speakers using [pyannote.audio](https://github.com/pyannote/pyannote-audio), running entirely locally:

```
[00:03:12] Miguel: I think we should split the importer.
[00:03:20] Speaker 1: Agreed, but not before the release.
[00:03:25] Speaker 2: I can take that on.
```

- It needs a 2-channel recording, as made by `record.py` from multi-channel input: your mic (`[recording] mic_channel`) on ch0, everyone else on ch1. Each channel is transcribed separately; ch1 is split into `Speaker 1`, `Speaker 2`, ... by pyannote, numbered in order of first appearance.
- Your turns are labelled with `[diarization] me`; everyone else is `Speaker N`.
- Times count from the start of the recording; paused stretches are not included.
- With headphones on, your mic only picks up your voice. Without them, the others' voices can also be attributed to you.
- Files that aren't 2-channel (mono recordings, older recordings, many `--audio` files) have no separate mic channel, so the user can't be identified: pyannote still splits them into `Speaker 1`, `Speaker 2`, ... (with a warning that the user is just one more unidentified speaker). If pyannote itself can't run on such a file, it falls back further, to a plain, non-diarized transcription.
- When the transcription is diarized, the summarizer is told how to read the speaker labels. This also applies to a `--transcription` file in that format.

### Setting up pyannote (one-time)

Separating remote participants needs a Hugging Face account and a one-time model download:

1. Accept the model terms at [huggingface.co/pyannote/speaker-diarization-community-1](https://huggingface.co/pyannote/speaker-diarization-community-1) (gated: requires accepting the conditions before it can be downloaded).
2. Create a read-only access token at [huggingface.co/settings/tokens](https://huggingface.co/settings/tokens).
3. Make the token available, either:
   - as the `HF_TOKEN` environment variable, or
   - stored in the macOS keychain and referenced from `config.toml`:
     ```sh
     security add-generic-password -s huggingface-token -a "$USER" -w <token>
     ```
     ```toml
     [diarization]
     hf_keychain_service = "huggingface-token"
     ```
   `HF_TOKEN` takes precedence over the keychain. If neither is set, pyannote falls back to a token from `hf auth login`, if one is cached.
4. The first diarized run downloads the model (a few hundred MB) once. Every later run checks the local Hugging Face cache (respecting `HF_HOME`/`HF_HUB_CACHE`) and, once the model is cached, switches Hugging Face Hub into offline mode automatically — no request of any kind (not even an update check) reaches huggingface.co again. Setting `HF_HUB_OFFLINE` yourself is still respected and never overridden.

If pyannote can't run (no token, the model terms weren't accepted, no network on first run, etc.), a warning is printed and diarization falls back as described above — it never fails the whole run. Usage telemetry that pyannote.audio 4.x normally sends (to `otel.pyannote.ai`) is disabled unconditionally.

To find your mic channel, run this while speaking and take the channel with the highest level:

```sh
python -c "import sounddevice as sd, numpy as np; d=sd.rec(48000, samplerate=16000, channels=17, device='Mixed Input'); sd.wait(); print(np.round(np.sqrt((d.astype(float)**2).mean(axis=0)),4))"
```

## Project Structure

- **`record.py`** — Records audio from the microphone and saves to WAV. Multi-channel input is saved as 2 channels: your mic (ch0) and a mix of all other channels (ch1).
- **`transcribe.py`** — Transcribes the WAV file using Whisper, optionally as speaker turns (diarization), splitting remote participants with pyannote via `diarize.py`.
- **`diarize.py`** — Local speaker diarization with pyannote.audio: loads the pipeline, runs it, and matches its speaker turns to transcribed words.
- **`summarize.py`** — Summarizes text with Claude through the AI gateway.
- **`keychain.py`** — Reads a secret from the macOS keychain, shared by `summarize.py` (API key) and `diarize.py` (Hugging Face token).
- **`agent.py`** — Orchestrates recording, transcription, and summarization.
- **`config.py`** — Loads `config.toml` into a `Config` object.
- **`config.example.toml`** — Template for `config.toml`, the local (git-ignored) recording, transcription, and summarization settings.

## Configuration

Settings live in `config.toml` (created from `config.example.toml`, not committed to git) and are loaded by `config.py` into a `Config` object used by `agent.py`.

### `[recording]`

- `device`: Audio device index, or (part of) its name, e.g. `"Mixed Input"`. Indices change when devices are connected or disconnected; names don't.
- `sample_rate`: Sample rate in Hz (default: `16000`)
- `channels`: Number of audio channels
- `dtype`: Sample format (default: `int16`)
- `mic_channel`: Input channel of your microphone (default: `0`). With multi-channel input, it is saved on its own as ch0 and all other channels are mixed into ch1, so your voice can be told apart from the other participants. Check the channel order of your Aggregate Device in **Audio MIDI Setup**.
- `others_channels`: Input channels mixed into ch1, the other participants (default: every channel except the mic). Averaging is what mixes them, so list only the channels that carry the call audio: with a 2-output Multi-Output Device feeding BlackHole, that's its first two channels. Including silent channels makes ch1 quieter.

### `[transcription]`

- `whisper_model`: Whisper model to use (default: `turbo`; options: `tiny`, `base`, `small`, `medium`, `large`, `turbo`)

### `[diarization]`

Optional. Used by skills whose frontmatter sets `diarize: true`.

- `me`: Your name, used to label your own turns (the mic channel) in diarized transcriptions (default: `Me`)
- `hf_keychain_service`: Name of the macOS keychain item holding a Hugging Face token, used to download the gated pyannote speaker diarization model. Not needed if `HF_TOKEN` is set (which takes precedence) or a token is cached from `hf auth login`. See [Setting up pyannote](#setting-up-pyannote-one-time).

### `[summarization]`

- `model`: Claude model name on the AI gateway (default: `claude-haiku-4-5`)
- `base_url`: AI gateway URL. No default: set it here or in the `ANTHROPIC_BASE_URL` environment variable (which takes precedence).

- `keychain_service`: Name of the macOS keychain item that holds the API key. Required unless `ANTHROPIC_API_KEY` is set.

The API key itself is never stored in the config file. It is read from the `ANTHROPIC_API_KEY` environment variable if set, otherwise from the keychain item named by `keychain_service`.

## Audio Capture with BlackHole

[BlackHole](https://existential.audio/blackhole/) is a macOS virtual audio driver for routing audio between applications — useful for capturing both sides of a call.

### Setup

1. Install BlackHole:
   ```sh
   brew install blackhole-16ch
   ```

2. In **Audio MIDI Setup**, create a **Multi-Output Device** with your speakers and BlackHole 16ch, then set it as your system sound output.

3. (Optional) Create an **Aggregate Device** combining your microphone and BlackHole 16ch to capture mic and system audio together.

4. Find the device index:
   ```sh
   python agent.py
   ```
   Note the index of BlackHole 16ch or your Aggregate Device from the printed list.

5. Update `config.toml`:
   ```toml
   [recording]
   device = 7      # Replace with your device index
   channels = 16   # 16 for blackhole-16ch, 2 for blackhole-2ch
   ```

### Typical Workflows

| Scenario | macOS Sound Output | `DEVICE` |
|---|---|---|
| Record system audio only | Multi-Output Device | BlackHole 16ch |
| Record microphone only | Any | Built-in Microphone |
| Record mic + system audio | Multi-Output Device | Aggregate Device |

### Troubleshooting

- **No audio captured:** Ensure macOS sound output is set to the Multi-Output Device.
- **Echo or feedback:** Do not enable monitoring on BlackHole in Audio MIDI Setup.
- **Device not found:** Run `python agent.py` to list devices; reinstall with `brew reinstall blackhole-16ch` if missing.
- **Permission errors:** Go to **System Settings → Privacy & Security → Microphone** and grant access to your terminal.

## Notes

- To deactivate the virtual environment: `deactivate`
- If transcription fails, ensure `ffmpeg` is installed
