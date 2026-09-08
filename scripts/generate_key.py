#!/usr/bin/env python
"""Print a fresh Fernet key for the ``TOKEN_ENCRYPTION_KEY`` setting.

Why this exists
---------------
The backend stores your Upstox access token in PostgreSQL. It never stores it
in plain text: the token is encrypted with `Fernet`_, a symmetric-encryption
recipe from the ``cryptography`` package. Fernet needs a secret key, and that
key lives in the ``TOKEN_ENCRYPTION_KEY`` environment variable.

A Fernet key is 32 random bytes written as URL-safe base64 (44 characters,
ending in ``=``). You cannot invent one by typing characters — it has to be
generated. This script generates one.

Usage
-----
From the repository root::

    # Windows PowerShell
    .venv\\Scripts\\python.exe scripts\\generate_key.py

    # Git Bash / Linux / macOS
    .venv/bin/python scripts/generate_key.py

The key is printed on standard output and nothing else is, so you can pipe it::

    .venv/bin/python scripts/generate_key.py >> .env   # then add the KEY= prefix

Copy the printed value into your ``.env``::

    TOKEN_ENCRYPTION_KEY=<the printed value>

Important
---------
Changing this key makes every already-stored token undecryptable. The app
treats that as "not connected", so you simply reconnect Upstox once. Keep the
key out of version control — ``.env`` is already listed in `.gitignore`.

.. _Fernet: https://cryptography.io/en/latest/fernet/
"""

from __future__ import annotations

import sys


def main() -> int:
    try:
        from cryptography.fernet import Fernet
    except ModuleNotFoundError:
        print(
            "The 'cryptography' package is not installed in this interpreter.\n"
            "Run the backend setup first, then use the virtualenv interpreter:\n"
            "  Windows:  .venv\\Scripts\\python.exe scripts\\generate_key.py\n"
            "  Bash:     .venv/bin/python scripts/generate_key.py",
            file=sys.stderr,
        )
        return 1

    key = Fernet.generate_key().decode("ascii")

    # Guidance goes to stderr so that stdout stays a single clean value.
    print("Add this line to your .env file (repository root):", file=sys.stderr)
    print(f"  TOKEN_ENCRYPTION_KEY={key}", file=sys.stderr)
    print("", file=sys.stderr)

    print(key)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
