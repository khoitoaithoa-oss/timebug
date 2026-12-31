"""Public API and CLI entry point for timebug."""

from tbcore.analysis import summary
from tbcore.cli import main
from tbcore.reader import from_json


def summarize(log):
    """Return the compact summary of a decoded JSON log."""
    return summary(from_json(log))


if __name__ == "__main__":
    raise SystemExit(main())
