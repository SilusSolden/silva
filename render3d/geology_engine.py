"""Memory-safe geology chunks for the local 3D survey.

Points stay float32. A chunk is loaded on its own. If RAM passes 24GB or
VRAM passes 9.5GB, generation pauses instead of taking the whole cloud.
"""

from __future__ import annotations

import ctypes
import gc
import sys
from dataclasses import dataclass, field

import numpy as np

RAM_LIMIT_BYTES = 24 * 1024**3
VRAM_LIMIT_BYTES = int(9.5 * 1024**3)
CHUNK_METERS = np.float32(32.0)
MAX_POINTS_PER_CHUNK = 4096
LAYERS = ("topsoil", "clay", "bedrock", "water")
DEFAULT_DEPTHS = {
    "topsoil": np.float32(0.4),
    "clay": np.float32(2.0),
    "water": np.float32(4.0),
    "bedrock": np.float32(12.0),
}


def as_points(points) -> np.ndarray:
    """Force XYZ rows to float32. float64 input is not kept."""
    array = np.asarray(points, dtype=np.float32)
    if array.size == 0:
        return np.zeros((0, 3), dtype=np.float32)
    if array.ndim == 1:
        array = array.reshape(-1, 3)
    if array.shape[1] != 3:
        raise ValueError("Geology points must be x, y, z.")
    return np.ascontiguousarray(array, dtype=np.float32)


def downsample(points, voxel: float) -> np.ndarray:
    """Keep one float32 point per voxel. The rest of a dense cloud is dropped."""
    cloud = as_points(points)
    if cloud.shape[0] <= 1:
        return cloud
    size = np.float32(max(float(voxel), 1e-3))
    keys = np.floor(cloud / size).astype(np.int32)
    _unique, index = np.unique(keys, axis=0, return_index=True)
    return cloud[np.sort(index)]


def chunk_coords(points) -> np.ndarray:
    cloud = as_points(points)
    if cloud.shape[0] == 0:
        return np.zeros((0, 3), dtype=np.int32)
    return np.floor(cloud / CHUNK_METERS).astype(np.int32)


def ram_bytes() -> int:
    if sys.platform != "win32":
        return 0

    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_ulong),
            ("dwMemoryLoad", ctypes.c_ulong),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    status = MEMORYSTATUSEX()
    status.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return 0
    return int(status.ullTotalPhys - status.ullAvailPhys)


def vram_bytes() -> int:
    try:
        import torch
    except Exception:
        return 0
    try:
        if not torch.cuda.is_available():
            return 0
        return int(torch.cuda.memory_allocated())
    except Exception:
        return 0


def release_device_cache() -> None:
    gc.collect()
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        return


def memory_status(*, ram_used: int | None = None, vram_used: int | None = None) -> dict:
    ram = ram_bytes() if ram_used is None else int(ram_used)
    vram = vram_bytes() if vram_used is None else int(vram_used)
    paused = ram > RAM_LIMIT_BYTES or vram > VRAM_LIMIT_BYTES
    warning = ""
    if paused:
        release_device_cache()
        warning = "Paused generation. RAM or VRAM is over the limit, so the scene was not expanded."
    return {"ram": ram, "vram": vram, "paused": paused, "warning": warning}


@dataclass
class GeologyVolume:
    """Chunked strata. Only the chunks you touch are stored."""

    depths: dict[str, np.float32] = field(default_factory=lambda: dict(DEFAULT_DEPTHS))
    chunks: dict[tuple[int, int, int, str], np.ndarray] = field(default_factory=dict)
    paused: bool = False

    def add_points(self, points, layer: str = "bedrock", *, voxel: float = 1.0, ram_used=None, vram_used=None) -> dict:
        name = str(layer or "bedrock").strip().lower()
        if name not in LAYERS:
            raise ValueError("Unknown geology layer.")
        status = memory_status(ram_used=ram_used, vram_used=vram_used)
        if status["paused"]:
            self.paused = True
            return status
        cloud = downsample(points, voxel)
        coords = chunk_coords(cloud)
        for index in range(cloud.shape[0]):
            key = (int(coords[index, 0]), int(coords[index, 1]), int(coords[index, 2]), name)
            current = self.chunks.get(key)
            row = cloud[index : index + 1]
            if current is None:
                self.chunks[key] = row
                continue
            if current.shape[0] >= MAX_POINTS_PER_CHUNK:
                continue
            self.chunks[key] = np.vstack((current, row))
        status["chunks"] = len(self.chunks)
        status["points"] = int(sum(block.shape[0] for block in self.chunks.values()))
        return status

    def layer_depth(self, layer: str) -> float:
        name = str(layer or "").strip().lower()
        return float(self.depths.get(name, np.float32(0.0)))

    def slice_chunk(self, x: int, y: int, z: int, layer: str) -> np.ndarray:
        key = (int(x), int(y), int(z), str(layer).strip().lower())
        block = self.chunks.get(key)
        if block is None:
            return np.zeros((0, 3), dtype=np.float32)
        return block
