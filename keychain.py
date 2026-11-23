"""Shared helper for reading secrets from the macOS keychain."""

import subprocess


def read_secret(service):
    """Read a generic password item from the macOS keychain. Raises if it isn't found."""
    result = subprocess.run(
        ["security", "find-generic-password", "-s", service, "-w"],
        capture_output=True, text=True, check=True
    )
    return result.stdout.strip()
