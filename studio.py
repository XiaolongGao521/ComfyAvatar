#!/usr/bin/env python
"""Run the account pipeline: python studio.py <command> ...  (see README.md)"""
import sys

from comfyavatar.studio.cli import main

if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        # A word the Windows console cannot show (an accented name, "áo yếm") prints as "?" instead of stopping the run.
        stream.reconfigure(errors="replace")
    sys.exit(main())
