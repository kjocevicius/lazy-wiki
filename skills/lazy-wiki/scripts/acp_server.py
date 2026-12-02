# /// script
# requires-python = "==3.13.5"
# dependencies = ["agent-client-protocol>=1,<2"]
# ///
"""Wiki server entry point with its optional ACP dependency managed by uv."""

import sys

if __name__ == "__main__":
    if sys.argv[1:] == ["--print-python"]:
        import acp  # noqa: F401 - verify ACP can be imported before reporting the interpreter.

        print(sys.executable)
    else:
        from lazy_wiki import main

        main()
