"""Point d'entrée de SentinelVision.exe (PyInstaller). Mêmes options que python -m sentinel_demo."""
import multiprocessing
import sys

if __name__ == "__main__":
    multiprocessing.freeze_support()
    from sentinel_demo.__main__ import main
    sys.exit(main())
