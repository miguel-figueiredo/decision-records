import os
import subprocess
import sys

import anthropic


def _api_key(keychain_service):
    """Read the AI gateway key from ANTHROPIC_API_KEY, or else from the given macOS keychain item."""
    key = os.environ.get("ANTHROPIC_API_KEY")
    if key:
        return key
    result = subprocess.run(
        ["security", "find-generic-password", "-s", keychain_service, "-w"],
        capture_output=True, text=True, check=True
    )
    return result.stdout.strip()


def summarize(text, model, base_url, keychain_service=None, system_prompt=""):
    """Summarize text using a Claude model through the AI gateway."""
    try:
        client = anthropic.Anthropic(
            base_url=base_url,
            api_key=_api_key(keychain_service)
        )
        with client.messages.stream(
            model=model,
            system=system_prompt,
            messages=[
                {"role": "user", "content": f"Transcription:\n{text}"}
            ],
            # ~170 tokens per minute of audio, so 20k tokens should cover ~2 hours of transcription
            max_tokens=20000,
        ) as stream:
            return stream.get_final_text()
    except Exception as e:
        print(f"Error calling AI gateway: {e}", file=sys.stderr)
        return None
