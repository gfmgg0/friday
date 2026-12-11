"""
System Monitor — background metric checks with voice alert support.
Zero subprocess calls on all platforms — uses ctypes/pynvml/psutil/wmi only.
"""
import ctypes
import platform
import time

import psutil

_OS = platform.system()  # "Windows" | "Darwin" | "Linux"

DEFAULT_THRESHOLDS = {
    "cpu":  90.0,
    "ram":  90.0,
    "temp": 85.0,
    "gpu":  95.0,
    "gpu_temp": 85.0,
    "disk_free_gb": 15.0,
}

_COOLDOWN   = 300
_CPU_STREAK = 3

# ── NVML DLL cache (Windows: nvml.dll, Linux: libnvidia-ml.so.1) ─────────────
_nvml_lib: object = None
_nvml_ok:  object = None   # None=untested  True=works  False=unavailable


def _nvml_gpu() -> float:
    """GPU utilisation via NVML — zero subprocess on all platforms."""
    global _nvml_lib, _nvml_ok
    if _nvml_ok is False:
        return -1.0
    try:
        class _Util(ctypes.Structure):
            _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]

        if _nvml_lib is None:
            if _OS == "Windows":
                candidates = ("nvml", r"C:\Windows\System32\nvml.dll")
                _load = ctypes.WinDLL
            else:
                candidates = (
                    "libnvidia-ml.so.1",
                    "libnvidia-ml.so",
                    "libnvidia-ml.dylib",
                )
                _load = ctypes.CDLL
            for name in candidates:
                try:
                    lib = _load(name)
                    lib.nvmlInit_v2()
                    _nvml_lib = lib
                    break
                except Exception:
                    continue

        if _nvml_lib is None:
            _nvml_ok = False
            return -1.0

        dev = ctypes.c_void_p()
        _nvml_lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(dev))
        u = _Util()
        _nvml_lib.nvmlDeviceGetUtilizationRates(dev, ctypes.byref(u))
        _nvml_ok = True
        return float(u.gpu)
    except Exception:
        _nvml_ok = False
        return -1.0


def _get_gpu_info() -> dict:
    """Return GPU load, temp (°C), VRAM (MB), and name via pynvml/NVML."""
    try:
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            import pynvml  # type: ignore
        pynvml.nvmlInit()
        h = pynvml.nvmlDeviceGetHandleByIndex(0)
        name = pynvml.nvmlDeviceGetName(h)
        if isinstance(name, bytes):
            name = name.decode("utf-8", errors="replace")
        util = float(pynvml.nvmlDeviceGetUtilizationRates(h).gpu)
        mem = pynvml.nvmlDeviceGetMemoryInfo(h)
        temp = None
        try:
            temp = float(pynvml.nvmlDeviceGetTemperature(h, 0))
        except Exception:
            pass
        return {
            "name": str(name),
            "load_pct": round(util, 1),
            "temp_c": round(temp, 1) if temp is not None else None,
            "vram_used_mb": round(mem.used / (1024 * 1024)),
            "vram_total_mb": round(mem.total / (1024 * 1024)),
        }
    except Exception:
        pass
    load = _nvml_gpu()
    return {"name": None, "load_pct": round(load, 1) if load >= 0 else None, "temp_c": None, "vram_used_mb": None, "vram_total_mb": None}


def _get_gpu_usage() -> float:
    info = _get_gpu_info()
    return float(info["load_pct"]) if info["load_pct"] is not None else -1.0


def _get_cpu_temp() -> float:
    # psutil — works on Linux; occasionally Windows with proper drivers
    try:
        temps = psutil.sensors_temperatures()
        for name in ["coretemp", "k10temp", "cpu_thermal", "acpitz",
                     "cpu-thermal", "zenpower", "it8688"]:
            if name in temps and temps[name]:
                return temps[name][0].current
        for entries in temps.values():
            if entries:
                return entries[0].current
    except Exception:
        pass

    # Windows: wmi module (pure Python COM, zero subprocess)
    if _OS == "Windows":
        try:
            import wmi  # type: ignore
            w = wmi.WMI(namespace="root/wmi")
            tz = w.MSAcpi_ThermalZoneTemperature()
            if tz:
                return (tz[0].CurrentTemperature / 10.0) - 273.15
        except Exception:
            pass

    return -1.0


def get_system_status() -> dict:
    """Rich snapshot of current system metrics for the system_status tool."""
    import shutil

    cpu  = psutil.cpu_percent(interval=0.2)
    ram  = psutil.virtual_memory()
    temp = _get_cpu_temp()
    gpu_info = _get_gpu_info()

    disk_root = "C:\\" if _OS == "Windows" else "/"
    disk_free_gb = None
    disk_used_pct = None
    try:
        du = shutil.disk_usage(disk_root)
        disk_free_gb = round(du.free / 1e9, 1)
        disk_used_pct = round((du.used / du.total) * 100.0, 1) if du.total else None
    except Exception:
        pass

    top_ram_proc = None
    try:
        heaviest = max(
            psutil.process_iter(["name", "memory_info"]),
            key=lambda p: (p.info.get("memory_info").rss if p.info.get("memory_info") else 0),
        )
        rss_mb = round(heaviest.info["memory_info"].rss / (1024 * 1024), 1)
        top_ram_proc = f"{heaviest.info['name']} ({rss_mb} MB)"
    except Exception:
        pass

    boot_time   = psutil.boot_time()
    uptime_secs = time.time() - boot_time
    uptime_h    = int(uptime_secs // 3600)
    uptime_m    = int((uptime_secs % 3600) // 60)

    return {
        "cpu_percent":   round(cpu, 1),
        "ram_percent":   round(ram.percent, 1),
        "ram_used_gb":   round(ram.used   / 1024 ** 3, 1),
        "ram_total_gb":  round(ram.total  / 1024 ** 3, 1),
        "cpu_temp_c":    round(temp, 1) if temp > 0 else None,
        "gpu_name":      gpu_info["name"],
        "gpu_percent":   gpu_info["load_pct"],
        "gpu_temp_c":    gpu_info["temp_c"],
        "gpu_vram_mb":   f"{gpu_info['vram_used_mb']}/{gpu_info['vram_total_mb']}" if gpu_info["vram_total_mb"] else None,
        "disk_free_gb":  disk_free_gb,
        "disk_used_pct": disk_used_pct,
        "top_ram_proc":  top_ram_proc,
        "uptime":        f"{uptime_h}h {uptime_m}m",
        "process_count": len(psutil.pids()),
    }


class SystemMonitor:
    """
    Stateful monitor — cooldown state persists across session reconnections.
    Call check() periodically; returns a [SYSTEM_ALERT] string or None.
    """

    def __init__(self, thresholds: dict | None = None):
        self.thresholds   = {**DEFAULT_THRESHOLDS, **(thresholds or {})}
        self._last_alert: dict[str, float] = {}
        self._cpu_streak  = 0

    def _can_alert(self, key: str) -> bool:
        return (time.monotonic() - self._last_alert.get(key, 0)) > _COOLDOWN

    def _record(self, key: str):
        self._last_alert[key] = time.monotonic()

    def check(self) -> str | None:
        import shutil
        try:
            cpu  = psutil.cpu_percent(interval=None)
            ram  = psutil.virtual_memory().percent
            temp = _get_cpu_temp()
            gpu_info = _get_gpu_info()
            gpu = float(gpu_info["load_pct"]) if gpu_info["load_pct"] is not None else -1.0
            gpu_temp = float(gpu_info["temp_c"]) if gpu_info["temp_c"] is not None else -1.0
            disk_root = "C:\\" if _OS == "Windows" else "/"
            disk_free_gb = shutil.disk_usage(disk_root).free / 1e9
        except Exception:
            return None

        alerts: list[str] = []

        if cpu >= self.thresholds["cpu"]:
            self._cpu_streak += 1
            if self._cpu_streak >= _CPU_STREAK and self._can_alert("cpu"):
                alerts.append(
                    f"[SYSTEM_ALERT] CPU usage has been critically high ({cpu:.0f}%) "
                    "for several seconds. Warn the user in their language and suggest "
                    "closing heavy applications."
                )
                self._record("cpu")
                self._cpu_streak = 0
        else:
            self._cpu_streak = 0

        if ram >= self.thresholds["ram"] and self._can_alert("ram"):
            alerts.append(
                f"[SYSTEM_ALERT] RAM is at {ram:.0f}% — nearly exhausted. "
                "Warn the user in their language and suggest freeing memory."
            )
            self._record("ram")

        if temp > 0 and temp >= self.thresholds["temp"] and self._can_alert("temp"):
            alerts.append(
                f"[SYSTEM_ALERT] CPU temperature is {temp:.0f}°C — above the safe limit. "
                "Warn the user in their language and advise reducing system load "
                "or checking cooling."
            )
            self._record("temp")

        if gpu >= 0 and gpu >= self.thresholds["gpu"] and self._can_alert("gpu"):
            alerts.append(
                f"[SYSTEM_ALERT] GPU load is at {gpu:.0f}%. "
                "Briefly inform the user in their language."
            )
            self._record("gpu")

        if gpu_temp > 0 and gpu_temp >= self.thresholds["gpu_temp"] and self._can_alert("gpu_temp"):
            alerts.append(
                f"[SYSTEM_ALERT] GPU temperature reached {gpu_temp:.0f}°C. "
                "Warn the user briefly in Brazilian Portuguese."
            )
            self._record("gpu_temp")

        if disk_free_gb <= self.thresholds["disk_free_gb"] and self._can_alert("disk"):
            alerts.append(
                f"[SYSTEM_ALERT] Disk C: is running low on space ({disk_free_gb:.1f} GB free). "
                "Inform the user briefly in Brazilian Portuguese."
            )
            self._record("disk")

        return " ".join(alerts) if alerts else None
