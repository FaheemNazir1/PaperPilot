"""
Runtime performance telemetry and host resource diagnostics for PaperPilot.

Tracks model initialization times, rolling retrieval/inference latencies,
and CPU/RAM/GPU metrics without storing or exposing API keys or user document text.
"""
from __future__ import annotations

import ctypes
import os
import platform
import threading
import time
from collections import defaultdict, deque
from typing import Any, Deque, Dict

_LOCK = threading.Lock()
_MAX_SAMPLES = 50

_INIT_TIMES_MS: Dict[str, float] = {}
_TIMINGS_MS: Dict[str, Deque[float]] = defaultdict(lambda: deque(maxlen=_MAX_SAMPLES))
_STARTED_AT = time.time()


def record_init_time(component: str, elapsed_ms: float) -> None:
    with _LOCK:
        _INIT_TIMES_MS[component] = round(float(elapsed_ms), 2)


def record_timing(metric: str, elapsed_ms: float) -> None:
    with _LOCK:
        _TIMINGS_MS[metric].append(round(float(elapsed_ms), 2))


def get_runtime_metrics() -> Dict[str, Any]:
    with _LOCK:
        init_copy = dict(_INIT_TIMES_MS)
        latencies: Dict[str, Any] = {}
        for name, samples in _TIMINGS_MS.items():
            vals = list(samples)
            if not vals:
                continue
            latencies[name] = {
                "count": len(vals),
                "avgMs": round(sum(vals) / len(vals), 2),
                "lastMs": vals[-1],
                "minMs": min(vals),
                "maxMs": max(vals),
            }
    return {
        "uptimeSeconds": round(time.time() - _STARTED_AT, 1),
        "initTimesMs": init_copy,
        "latencies": latencies,
    }


def _windows_memory_info() -> Dict[str, Any]:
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
            ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    stat = MEMORYSTATUSEX()
    stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat))  # type: ignore[attr-defined]
    total_mb = round(stat.ullTotalPhys / (1024 * 1024), 1)
    avail_mb = round(stat.ullAvailPhys / (1024 * 1024), 1)
    return {
        "ramTotalMb": total_mb,
        "ramUsedMb": round(total_mb - avail_mb, 1),
        "ramPercent": float(stat.dwMemoryLoad),
    }


def get_system_usage() -> Dict[str, Any]:
    info: Dict[str, Any] = {
        "platform": platform.system(),
        "pythonVersion": platform.python_version(),
        "cpuCount": os.cpu_count() or 1,
        "cpuPercent": None,
        "ramTotalMb": None,
        "ramUsedMb": None,
        "ramPercent": None,
        "gpuAvailable": False,
        "gpuName": None,
        "gpuMemoryAllocatedMb": None,
    }
    try:
        import psutil  # type: ignore

        info["cpuPercent"] = psutil.cpu_percent(interval=None)
        vm = psutil.virtual_memory()
        info["ramTotalMb"] = round(vm.total / (1024 * 1024), 1)
        info["ramUsedMb"] = round(vm.used / (1024 * 1024), 1)
        info["ramPercent"] = float(vm.percent)
    except Exception:
        if os.name == "nt":
            try:
                info.update(_windows_memory_info())
            except Exception:
                pass
    try:
        import torch

        if torch.cuda.is_available():
            info["gpuAvailable"] = True
            info["gpuName"] = torch.cuda.get_device_name(0)
            info["gpuMemoryAllocatedMb"] = round(torch.cuda.memory_allocated(0) / (1024 * 1024), 1)
    except Exception:
        pass
    return info
