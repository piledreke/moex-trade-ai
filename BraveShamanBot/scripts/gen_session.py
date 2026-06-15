"""One-shot helper: generate a Telethon StringSession.

Run on your own machine (interactive prompt for code/2FA), copy the printed
string into ``TELEGRAM_SESSION_STRING`` of your ``.env``. The microservice
itself never prompts.
"""
from __future__ import annotations

import os
import sys

try:
    from telethon import TelegramClient
    from telethon.sessions import StringSession
except ImportError as exc:
    sys.exit(f"Telethon is required: {exc}")


def main() -> int:
    api_id = int(os.environ.get("TELEGRAM_API_ID", "0") or "0")
    api_hash = os.environ.get("TELEGRAM_API_HASH", "")
    if not api_id or not api_hash:
        sys.exit("Set TELEGRAM_API_ID and TELEGRAM_API_HASH before running.")
    with TelegramClient(StringSession(), api_id, api_hash) as client:
        client.start()
        print("\n=== TELEGRAM_SESSION_STRING ===")
        print(client.session.save())
    return 0


if __name__ == "__main__":
    sys.exit(main())
