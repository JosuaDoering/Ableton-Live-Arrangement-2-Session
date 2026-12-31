"""PyInstaller entry point for the standalone app."""

import multiprocessing

from ableton_live_arrangement_2_session.gui import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
