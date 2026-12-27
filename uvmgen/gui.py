"""Starts the GUI in gui.tcl.

The GUI is a Tcl/Tk script. Tcl/Tk comes with Python on Windows, as tkinter, so
nothing else has to be installed there. On Linux, tkinter is often a separate
package, and then the script runs in Tk's own program, wish.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

from uvmgen.simulators import WINDOWS, SetupError

SCRIPT = Path(__file__).with_suffix(".tcl")


def python_program() -> str:
    """The Python that the script starts for each command."""
    # Python from the Microsoft Store gives an alias here, an empty file that
    # Windows redirects to the real program. Tcl can only start the real one.
    if WINDOWS and os.path.getsize(sys.executable) == 0:
        return os.path.join(sys.base_prefix, "python.exe")
    return sys.executable


def _run_in_python(tkinter, arguments: list[str]) -> int:
    if WINDOWS:
        import ctypes
        try:                                    # sharp text on a scaled display
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            pass
    try:
        root = tkinter.Tk(className="uvmgen")
    except tkinter.TclError as err:
        raise SetupError(f"the window can't be opened: {err}") from None
    root.tk.call("set", "argv", tuple(arguments))
    root.tk.call("source", "-encoding", "utf-8", str(SCRIPT))
    root.mainloop()
    return 0


def run(args) -> int:
    # What the script needs: how to call the tool, and what to open.
    arguments = [python_program(), str(SCRIPT.parent.parent),
                 str(args.config.resolve()) if args.config else ""]
    try:
        import tkinter
    except ImportError:
        wish = shutil.which("wish") or shutil.which("wish8.6")
        if not wish:
            hint = ("Install Python from python.org, which includes it" if WINDOWS
                    else "On Ubuntu: sudo apt install tk")
            raise SetupError(f"the GUI needs Tcl/Tk. {hint}") from None
        return subprocess.run([wish, str(SCRIPT), *arguments]).returncode
    return _run_in_python(tkinter, arguments)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("config", nargs="?", type=Path, help="config file to open")


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m uvmgen.gui",
                                     description="Opens the graphical interface.")
    add_arguments(parser)
    try:
        return run(parser.parse_args())
    except SetupError as err:
        print(f"error: {err}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
