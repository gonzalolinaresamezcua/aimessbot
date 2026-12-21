"""Allow `python -m aimessbot` to run the CLI."""

from aimessbot.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
