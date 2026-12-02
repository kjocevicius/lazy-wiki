# /// script
# requires-python = "==3.13.5"
# dependencies = ["agent-client-protocol>=1,<2"]
# ///
"""Wiki server entry point with its optional ACP dependency managed by uv."""

from lazy_wiki import main

if __name__ == "__main__":
    main()
