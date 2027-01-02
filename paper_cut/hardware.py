"""What this computer can run: its memory, its graphics card and its free disk space.

Taken from model_picker.py, without the leaderboard.
"""

from __future__ import annotations

import platform
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import psutil

GIB = 1024**3


@dataclass
class Computer:
    """Sizes are in GiB. gpu_memory is 0 without a graphics card that can run a model."""

    system: str  # "Darwin", "Windows" or "Linux"
    machine: str  # "arm64" or "x64"
    name: str
    memory: float
    gpu: str | None
    gpu_memory: float
    disk: float

    @property
    def shared(self) -> bool:
        """True if the graphics card uses the main memory (Apple Silicon)."""
        return self.system == "Darwin" and self.machine == "arm64"


def run(*cmd: str) -> str:
    """A command's output, or "" if it is missing or fails."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # Windows: do not flash a console
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=15, check=True,
                              creationflags=flags).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def nvidia_gpus() -> list[tuple[str, float]]:
    """Name and memory of each NVIDIA card."""
    out = run("nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits")
    gpus = []
    for line in out.splitlines():
        name, _, mib = line.rpartition(",")
        if mib.strip().isdigit():
            gpus.append((name.strip(), int(mib) / 1024))
    return gpus


def linux_amd_gpus() -> list[tuple[str, float]]:
    """Name and memory of each AMD card on Linux."""
    gpus = []
    for f in Path("/sys/class/drm").glob("card*/device/mem_info_vram_total"):
        try:
            gpus.append(("AMD graphics card", int(f.read_text()) / GIB))
        except (OSError, ValueError):
            pass
    return gpus


def windows_gpus() -> list[tuple[str, float]]:
    """Name and memory of each card, from the registry (WMI's AdapterRAM is capped at 4 GB)."""
    import winreg

    base = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
    gpus = []
    for i in range(32):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, rf"{base}\{i:04d}") as key:
                name = winreg.QueryValueEx(key, "DriverDesc")[0]
                size = winreg.QueryValueEx(key, "HardwareInformation.qwMemorySize")[0]
        except OSError:
            continue
        if isinstance(size, bytes):
            size = int.from_bytes(size, "little")
        gpus.append((name, size / GIB))
    return gpus


def cpu_name(system: str) -> str:
    """The processor's name, as the maker writes it."""
    name = ""
    if system == "Darwin":
        name = run("sysctl", "-n", "machdep.cpu.brand_string")
    elif system == "Linux":
        try:
            found = re.search(r"^model name\s*:\s*(.+)$", Path("/proc/cpuinfo").read_text(), re.M)
            name = found.group(1) if found else ""
        except OSError:
            pass
    elif system == "Windows":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
                name = winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
        except OSError:
            pass
    return name or platform.processor() or platform.machine()


def machine() -> str:
    """The processor family, under the names llama.cpp uses for its downloads."""
    return {"amd64": "x64", "x86_64": "x64", "aarch64": "arm64"}.get(platform.machine().lower(),
                                                                    platform.machine().lower())


def mac_gpu_memory(memory: float) -> float:
    """How much of its memory an Apple Silicon Mac lets the GPU use, unless that was changed."""
    return memory * (2 / 3 if memory <= 36 else 3 / 4)


def this_computer(folder: Path) -> Computer:
    """Look at this computer. *folder* is where models are saved; its disk is measured."""
    system, cpu = platform.system(), cpu_name(platform.system())
    memory = psutil.virtual_memory().total / GIB
    if system == "Darwin" and machine() == "arm64":
        limit = run("sysctl", "-n", "iogpu.wired_limit_mb")
        custom = int(limit) / 1024 if limit.isdigit() else 0
        gpus = [(cpu, custom or mac_gpu_memory(memory))]
    elif system == "Darwin":
        gpus = []  # llama.cpp has no download for Intel Macs
    else:
        gpus = nvidia_gpus()
        if not gpus and system == "Linux":
            gpus = linux_amd_gpus()
        elif not gpus and system == "Windows":
            gpus = windows_gpus()
    gpu, gpu_memory = max(gpus, key=lambda g: g[1], default=(None, 0.0))
    while not folder.exists():
        folder = folder.parent
    return Computer(system, machine(), cpu, memory, gpu, gpu_memory, shutil.disk_usage(folder).free / GIB)
