#!/usr/bin/env python3
"""Compatibility launcher. Use `lwiki serve` for new callers."""

import os
import sys

if __name__ == "__main__":
    try:
        os.execvp("lwiki", ["lwiki", "serve", *sys.argv[1:]])
    except FileNotFoundError:
        sys.exit("lazy-wiki: install lwiki and make it available on PATH (see docs/install.md)")
