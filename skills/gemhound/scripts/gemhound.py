#!/usr/bin/env python3
"""Gemhound command line entry point. Standard library only, Python 3.9+."""
import os
import sys

if sys.version_info < (3, 9):
    sys.stderr.write("gemhound needs Python 3.9 or newer; this is %s\n" % sys.version.split()[0])
    sys.exit(2)

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from ghlib.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
