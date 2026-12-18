"""Точка входа для сборки PyInstaller (окно программы)."""
import multiprocessing

from iflasher.gui import run

if __name__ == "__main__":
    multiprocessing.freeze_support()
    raise SystemExit(run())
