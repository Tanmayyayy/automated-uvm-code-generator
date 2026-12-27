"""The commands that build and run a testbench in each simulator.

Every step is written to a small script first. It keeps the quoting simple on
Windows, and the script can be run again by hand when something goes wrong.
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

WINDOWS = os.name == "nt"


class SetupError(Exception):
    """A simulator or a testbench can't be found."""


class Processes:
    """Runs scripts, and can stop the ones that are still running."""

    def __init__(self):
        self.running = set()
        self.stopped = False
        self.lock = threading.Lock()

    def run(self, script: Path, folder: Path, log: Path, timeout: float):
        """Return (exit code, seconds). The exit code is None after a timeout."""
        shell = ["cmd", "/d", "/c", "call", str(script)] if WINDOWS else ["bash", str(script)]
        start = time.monotonic()
        with open(log, "wb") as output:
            with self.lock:
                if self.stopped:
                    return 1, 0.0
                process = subprocess.Popen(
                    shell, cwd=folder, stdin=subprocess.DEVNULL, stdout=output,
                    stderr=subprocess.STDOUT, start_new_session=not WINDOWS)
                self.running.add(process)
            try:
                code = process.wait(timeout)
            except subprocess.TimeoutExpired:
                code = None
                self._kill(process)
            finally:
                with self.lock:
                    self.running.discard(process)
        return code, time.monotonic() - start

    def stop(self) -> None:
        with self.lock:
            self.stopped = True
            running = list(self.running)
        for process in running:
            self._kill(process)

    @staticmethod
    def _kill(process) -> None:
        """Stop a script together with the simulator that it started."""
        if WINDOWS:
            subprocess.run(["taskkill", "/t", "/f", "/pid", str(process.pid)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        process.wait()


class Vivado:
    """xvlog, xelab and xsim, with the UVM 1.2 that comes with Vivado."""

    name = "vivado"
    build_lock = contextlib.nullcontext()       # builds can run side by side
    parallel_tests = False                      # tests of one build share files

    def __init__(self, folder: str | None = None):
        self.settings = self._find(folder)
        self.version = self.settings.parent.name if self.settings else ""

    @staticmethod
    def _find(folder: str | None) -> Path | None:
        """The settings64 script, or None if the tools are already on the path."""
        script = "settings64.bat" if WINDOWS else "settings64.sh"
        if folder:
            path = Path(folder) / script
            if not path.is_file():
                raise SetupError(f"{path} was not found")
            return path
        if shutil.which("xvlog"):
            return None
        roots = ["C:/Xilinx/Vivado"] if WINDOWS else ["/opt/Xilinx/Vivado", "/tools/Xilinx/Vivado"]
        found = [path for root in roots for path in Path(root).glob(f"*/{script}")]
        if os.environ.get("XILINX_VIVADO"):
            found = [Path(os.environ["XILINX_VIVADO"]) / script]
        if not found:
            raise SetupError("Vivado was not found. Give its folder with --vivado, "
                             "such as C:\\Xilinx\\Vivado\\2024.1")
        return max(found, key=lambda p: [int(n) for n in re.findall(r"\d+", p.parent.name)])

    def _script(self, path: Path, commands: list[str]) -> Path:
        """Stop at the first command that fails."""
        if WINDOWS:
            lines = ["@echo off"]
            if self.settings:
                lines.append(f'call "{self.settings}"')
            for command in commands:
                lines += [f"call {command}", "if errorlevel 1 exit /b 1"]
            lines.append("exit /b 0")
            path = path.with_suffix(".bat")
            # write_text() has no `newline` option before Python 3.10.
            path.write_bytes(("\r\n".join(lines) + "\r\n").encode())
        else:
            lines = [f'source "{self.settings}"'] if self.settings else []
            path = path.with_suffix(".sh")
            path.write_text("\n".join([*lines, "set -e", *commands]) + "\n")
        return path

    def build(self, module: str, scripts: Path) -> Path:
        return self._script(scripts / "build", [
            "xvlog -sv -L uvm -f filelist.f",
            f"xelab {module}_tb_top -L uvm -timescale 1ns/1ps -s {module}_sim"])

    def simulate(self, module: str, test: str, seed: int, script: Path, bug: int = 0) -> Path:
        chosen = f' -testplusarg "UVMGEN_BUG={bug}"' if bug else ""
        return self._script(script, [
            f'xsim {module}_sim -R -testplusarg "UVM_TESTNAME={test}"{chosen} -sv_seed {seed}'])

    def clean(self) -> None:
        pass


def _compilers() -> int:
    """How many C++ compilers fit in memory. For UVM, each needs almost 1 GB."""
    try:
        text = Path("/proc/meminfo").read_text()
        free = int(re.search(r"MemAvailable:\s+(\d+) kB", text)[1]) // 1_000_000
    except (OSError, TypeError):
        free = 2
    return max(1, min(os.cpu_count() or 1, free - 1))


class Verilator:
    """Verilator 5, with a separate copy of the UVM library.

    It has no X, so it can't tell that an output has no model yet.
    """

    name = "verilator"
    # A build already uses all the memory it can get, so build one at a time.
    build_lock = threading.Lock()
    parallel_tests = True

    def __init__(self, uvm: str | None = None):
        if WINDOWS or not shutil.which("verilator"):
            raise SetupError("Verilator was not found on the path")
        folder = uvm or os.environ.get("UVM_HOME")
        if not folder:
            raise SetupError("Verilator needs the UVM source. Give its src folder with "
                             "--uvm, or set UVM_HOME")
        folders = [Path(folder), Path(folder) / "src"]
        self.uvm = next((f.resolve() for f in folders if (f / "uvm_pkg.sv").is_file()), None)
        if not self.uvm:
            raise SetupError(f"there is no uvm_pkg.sv in {folder}")
        if not (shutil.which("z3") or os.environ.get("VERILATOR_SOLVER")):
            print("warning: z3 was not found on the path. Verilator needs it for random "
                  "values with constraints", file=sys.stderr)
        self.version = subprocess.run(["verilator", "--version"], stdout=subprocess.PIPE,
                                      universal_newlines=True).stdout.split()[1]
        # make can't handle spaces, so the build goes to a temporary folder.
        self.builds = Path(tempfile.mkdtemp(prefix="uvmgen_"))
        self.folders = {}

    def build(self, module: str, scripts: Path) -> Path:
        folder = self.folders[scripts] = self.builds / f"{module}_{len(self.folders)}"
        path = scripts / "build.sh"
        path.write_text(
            f'verilator --binary --timing -j {_compilers()} --timescale 1ns/1ps -O0 -Wno-fatal -Wno-lint '
            f'-Wno-style +define+UVM_NO_DPI "-I{self.uvm}" --top-module {module}_tb_top '
            f'--Mdir "{folder}" -o sim "{self.uvm}/uvm_pkg.sv" -I../tb '
            # Verilator reads -i in a file list differently, so skip that line.
            f"$(grep -v '^-i ' filelist.f)\n")
        return path

    def simulate(self, module: str, test: str, seed: int, script: Path, bug: int = 0) -> Path:
        path = script.with_suffix(".sh")
        chosen = f" +UVMGEN_BUG={bug}" if bug else ""
        path.write_text(f'"{self.folders[script.parent]}/sim" +verilator+seed+{seed} '
                        f"+UVM_TESTNAME={test}{chosen}\n")
        return path

    def clean(self) -> None:
        shutil.rmtree(self.builds, ignore_errors=True)


# To add a simulator, write a class with `name`, `version`, `build_lock`,
# `parallel_tests`, build(), simulate() and clean(), and list it here. `auto`
# takes the first one that is found.
SIMULATORS = {
    "vivado": lambda args: Vivado(args.vivado),
    "verilator": lambda args: Verilator(args.uvm),
}


def choose(args):
    """Return the simulator that the command line asks for."""
    if args.simulator != "auto":
        return SIMULATORS[args.simulator](args)
    problems = []
    for make in SIMULATORS.values():
        try:
            return make(args)
        except SetupError as err:
            problems.append(str(err))
    raise SetupError("no simulator was found:\n  " + "\n  ".join(problems))
