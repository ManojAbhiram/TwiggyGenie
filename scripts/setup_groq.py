"""Configure the local app with a Groq Free plan key without echoing it."""

import re
import sys
from getpass import getpass
from pathlib import Path

from dotenv import set_key


def configure(path: Path, key: str):
    if not re.fullmatch(r"gsk_[A-Za-z0-9_-]+", key):
        raise ValueError("Expected a Groq key starting with gsk_. No changes made.")
    for name, value in {
        "GROQ_API_KEY": key,
        "AI_DEFAULT_MODEL": "openai/gpt-oss-20b",
        "AI_TOKEN_BUDGET": "819200",
        "AI_DEFAULT_PROVIDER": "groq",
    }.items():
        set_key(path, name, value, quote_mode="never")


if __name__ == "__main__":
    if not sys.stdin.isatty():
        sys.exit("Run this in an interactive terminal to hide your key.")
    try:
        configure(
            Path(__file__).resolve().parents[1] / ".env",
            getpass("Groq Free plan API key (hidden): ").strip(),
        )
    except ValueError as error:
        sys.exit(str(error))
    print("Saved to .env. Restart the backend to use Groq.")
