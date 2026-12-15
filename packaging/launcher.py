"""Entry point for the packaged app (PyInstaller needs a script, not `-m`)."""

import sys

from assetmgr.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
