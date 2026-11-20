"""
Audio recorder using sounddevice.
Records audio from the microphone and saves it to a WAV file.
"""

import queue
import sys
import termios
import tty
import sounddevice as sd
import soundfile as sf
import numpy as np
import threading

# Global state
recording = True
paused = False
q = queue.Queue()


def callback(indata, frames, time, status):
    """This is called (from a separate thread) for each audio block."""
    if status:
        print(status, file=sys.stderr)
    if paused:
        return
    q.put(indata.copy())


def wait_for_keys():
    """Toggle pause with Space and stop recording with Enter."""
    global recording, paused
    print("Recording... Press Space to pause/resume, Enter to stop.")
    fd = sys.stdin.fileno()
    old_settings = termios.tcgetattr(fd)
    try:
        tty.setcbreak(fd)
        while recording:
            key = sys.stdin.read(1)
            if key == ' ':
                paused = not paused
                if paused:
                    print("Paused. Press Space to resume, Enter to stop.")
                else:
                    print("Recording resumed.")
            elif key in ('\n', '\r'):
                recording = False
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)


def list_audio_devices():
    """Display available audio devices."""
    print("\n=== Available Audio Devices ===")
    print(sd.query_devices())
    print("=" * 50 + "\n")


def split_mic_and_others(block, mic_channel, others_channels):
    """Return a 2-column block: the mic channel, and the mean of the others channels."""
    mic = block[:, mic_channel]
    others = block[:, others_channels].mean(axis=1)
    return np.column_stack((mic, others.astype(block.dtype)))


def record_audio(device, sample_rate, channels, file_name, dtype='int16', mic_channel=0, others_channels=None):
    """Record audio from the microphone.

    Multi-channel input is saved as a 2-channel file: ch0 is the mic channel,
    ch1 is the mix of the others channels (e.g. system audio from BlackHole).
    Without others_channels, every channel except the mic is mixed into ch1.
    """
    global q, recording, paused
    recording = True
    paused = False

    print(f"Using device: {device}")
    print(f"Sample rate: {sample_rate} Hz")
    print(f"Channels: {channels}")
    if channels > 1:
        if not 0 <= mic_channel < channels:
            print(f"mic_channel {mic_channel} is out of range for {channels} channels", file=sys.stderr)
            return False
        if others_channels is None:
            others_channels = [c for c in range(channels) if c != mic_channel]
        others_channels = list(others_channels)
        if not others_channels or any(not 0 <= c < channels or c == mic_channel for c in others_channels):
            print(
                f"others_channels {others_channels} must be non-empty, within 0-{channels - 1}, "
                f"and not include mic_channel {mic_channel}",
                file=sys.stderr
            )
            return False
        print(f"Mic channel: {mic_channel}")
        print(f"Others channels: {others_channels}")
    out_channels = 2 if channels > 1 else 1

    # Daemon, so a failure while recording doesn't leave the process waiting for a key press
    stop_thread = threading.Thread(target=wait_for_keys, daemon=True)

    try:
        with sf.SoundFile(file_name, mode='w', samplerate=sample_rate, channels=out_channels) as file:
            with sd.InputStream(
                samplerate=sample_rate,
                channels=channels,
                dtype=dtype,
                device=device,
                callback=callback
            ):
                # Only listen for keys once the stream is open, so an open error returns straight away
                stop_thread.start()
                while recording:
                    try:
                        block = q.get(timeout=0.1)
                    except queue.Empty:
                        continue
                    if channels > 1:
                        data = split_mic_and_others(block, mic_channel, others_channels)
                    else:
                        data = block
                    file.write(data)
    except Exception as e:
        print(f"Error during recording: {e}", file=sys.stderr)
        return False

    stop_thread.join()
    return True


def stop_recording():
    """Stop the recording by setting the global flag."""
    global recording
    recording = False
