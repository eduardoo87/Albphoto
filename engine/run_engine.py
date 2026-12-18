"""PyInstaller entry point for the packaged engine."""
import multiprocessing

from albengine.server import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
