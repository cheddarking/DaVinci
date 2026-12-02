"""Freeze-safe executable entry point used by NiceGUI's packager."""

from multiprocessing import freeze_support

if __name__ == "__main__":
    freeze_support()
    from davinci.main import main

    main()
