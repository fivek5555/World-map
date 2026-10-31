"""WorldForge v0.10.0 desktop entry point."""
import sys

if sys.version_info < (3, 12):
    raise SystemExit("WorldForge requires Python 3.12 or newer.")

from worldforge.app import main

if __name__ == "__main__":
    raise SystemExit(main())
