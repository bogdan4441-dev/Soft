"""PyInstaller entry point: runs the package as a top-level import (relative imports fail in a bare __main__.py)."""
import sys

from blumaforge.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
