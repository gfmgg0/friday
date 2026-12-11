"""
Comprehensive Local PC Intelligence & Telemetry action for FRIDAY (`pc_intelligence`).

Gives FRIDAY rich real-time situational awareness over the user's Windows machine across 10 domains:
  - overview   : full snapshot (CPU, RAM, GPU load/temp/VRAM, Disk, Network IP, Uptime, Idle, Monitors)
  - processes  : top CPU & top RAM processes (identify what is slowing down the PC)
  - storage    : disk partitions, I/O counters, and recent files in Downloads/Desktop/Documents
  - network    : active interfaces, local IPs, live download/upload speed, latency, and listening TCP ports -> process
  - hardware   : CPU/GPU specs, audio devices, 3 monitors, Serial/COM ports (Arduino/IoT), Bluetooth/USB, printers
  - windows    : focused window, cursor location, and all visible windows grouped by monitor
  - clipboard  : current clipboard text (wrapped as untrusted data)
  - events     : recent Windows System & Application critical/error events (last 24h)
  - startup    : programs configured to auto-start with Windows
  - dev_env    : active dev/IoT runtimes, listening local dev ports, and workspace Git status
"""
from __future__ import annotations

import ctypes
import os
import platform
import shutil
import socket
import subprocess
import time
from ctypes import wintypes
from pathlib import Path
from typing import Any

import psutil

from core import outcome

if platform.system() == "Windows":
    _WIN_HIDE: dict = {"creationflags": subprocess.CREATE_NO_WINDOW}
else:
    _WIN_HIDE = {}


def _run_ps(script: str, timeout: float = 6.0) -> str:
    if platform.system() != "Windows":
        return ""
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            **_WIN_HIDE,
        )
        return (r.stdout or "").strip()
    except Exception:
        return ""


def _gpu_details() -> list[dict[str, Any]]:
    gpus: list[dict[str, Any]] = []
    try:
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            import pynvml
        pynvml.nvmlInit()
        count = pynvml.nvmlDeviceGetCount()
        for idx in range(count):
            h = pynvml.nvmlDeviceGetHandleByIndex(idx)
            name = pynvml.nvmlDeviceGetName(h)
            if isinstance(name, bytes):
                name = name.decode("utf-8", errors="replace")
            util = pynvml.nvmlDeviceGetUtilizationRates(h)
            mem = pynvml.nvmlDeviceGetMemoryInfo(h)
            temp = None
            try:
                temp = int(pynvml.nvmlDeviceGetTemperature(h, 0))
            except Exception:
                pass
            gpus.append({
                "name": str(name),
                "load_pct": int(util.gpu),
                "temp_c": temp,
                "vram_used_mb": round(mem.used / (1024 * 1024)),
                "vram_total_mb": round(mem.total / (1024 * 1024)),
                "vram_pct": round((mem.used / mem.total) * 100.0, 1) if mem.total else 0.0,
            })
    except Exception:
        pass
    return gpus


def _idle_seconds() -> float | None:
    if platform.system() != "Windows":
        return None
    try:
        class LASTINPUTINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

        lii = LASTINPUTINFO()
        lii.cbSize = ctypes.sizeof(lii)
        if ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
            tick = ctypes.windll.kernel32.GetTickCount64()
            return max(0.0, (tick - lii.dwTime) / 1000.0)
    except Exception:
        pass
    return None


def _local_ips() -> dict[str, str]:
    ips: dict[str, str] = {}
    try:
        stats = psutil.net_if_stats()
        for iface, addrs in psutil.net_if_addrs().items():
            if iface in stats and not stats[iface].isup:
                continue
            for a in addrs:
                if a.family == socket.AF_INET and not a.address.startswith(("127.", "169.254.")):
                    ips[iface] = a.address
                    break
    except Exception:
        pass
    return ips


def _measure_bandwidth(interval: float = 0.35) -> tuple[float, float]:
    """Return (download_mbps, upload_mbps) sampled over `interval` seconds."""
    try:
        c1 = psutil.net_io_counters()
        time.sleep(interval)
        c2 = psutil.net_io_counters()
        dl_mbps = ((c2.bytes_recv - c1.bytes_recv) * 8.0) / (interval * 1_000_000.0)
        ul_mbps = ((c2.bytes_sent - c1.bytes_sent) * 8.0) / (interval * 1_000_000.0)
        return round(max(0.0, dl_mbps), 2), round(max(0.0, ul_mbps), 2)
    except Exception:
        return 0.0, 0.0


def _disk_summary() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for part in psutil.disk_partitions(all=False):
        mp = part.mountpoint
        if mp in seen:
            continue
        seen.add(mp)
        try:
            du = shutil.disk_usage(mp)
            pct = round((du.used / du.total) * 100.0, 1) if du.total else 0.0
            out.append({
                "drive": mp,
                "fstype": part.fstype,
                "used_gb": round(du.used / 1e9, 1),
                "free_gb": round(du.free / 1e9, 1),
                "total_gb": round(du.total / 1e9, 1),
                "used_pct": pct,
            })
        except Exception:
            continue
    return out


def _recent_user_files(limit: int = 10) -> list[dict[str, Any]]:
    folders: list[Path] = [Path.home() / "Downloads", Path.home() / "Documents"]
    try:
        for child in Path.home().iterdir():
            if child.is_dir() and child.name.lower().startswith("onedrive"):
                for sub in ("Área de Trabalho", "Desktop", "Documentos", "Documents", "Documentos/Arquivos de Downloads"):
                    cand = child / sub
                    if cand.is_dir():
                        folders.append(cand)
    except Exception:
        pass

    found: list[tuple[float, Path]] = []
    seen_dirs: set[Path] = set()
    for folder in folders:
        try:
            rf = folder.resolve()
            if rf in seen_dirs or not rf.is_dir():
                continue
            seen_dirs.add(rf)
            for item in rf.iterdir():
                if item.is_file() and not item.name.startswith(".") and item.suffix.lower() != ".lnk":
                    found.append((item.stat().st_mtime, item))
        except Exception:
            continue

    found.sort(key=lambda x: x[0], reverse=True)
    res: list[dict[str, Any]] = []
    for mtime, p in found[:limit]:
        res.append({
            "name": p.name,
            "folder": p.parent.name,
            "size_kb": round(p.stat().st_size / 1024.0, 1),
            "modified": time.strftime("%d/%m %H:%M", time.localtime(mtime)),
        })
    return res


def _top_processes(limit: int = 8) -> dict[str, Any]:
    # Prime CPU percentages briefly for accurate readings
    procs = list(psutil.process_iter(["pid", "name", "memory_info"]))
    for p in procs:
        try:
            p.cpu_percent(interval=None)
        except Exception:
            pass
    time.sleep(0.25)

    entries: list[dict[str, Any]] = []
    ncpu = max(1, psutil.cpu_count(logical=True) or 1)
    for p in procs:
        try:
            name = p.info.get("name") or ""
            if not name or name.lower() in ("system idle process", "idle"):
                continue
            mi = p.info.get("memory_info")
            ram_mb = round((mi.rss if mi else 0) / (1024 * 1024), 1)
            cpu_pct = round(p.cpu_percent(interval=None) / ncpu, 1)
            entries.append({"pid": p.pid, "name": name, "ram_mb": ram_mb, "cpu_pct": cpu_pct})
        except Exception:
            continue

    by_ram = sorted(entries, key=lambda x: x["ram_mb"], reverse=True)[:limit]
    by_cpu = sorted(entries, key=lambda x: x["cpu_pct"], reverse=True)[:limit]
    return {
        "total_processes": len(psutil.pids()),
        "top_ram": by_ram,
        "top_cpu": by_cpu,
    }


def _listening_ports(limit: int = 20) -> list[dict[str, Any]]:
    pid_names: dict[int, str] = {}
    out: list[dict[str, Any]] = []
    seen: set[tuple[int, int]] = set()
    try:
        for c in psutil.net_connections(kind="tcp"):
            if c.status != "LISTEN" or not c.laddr:
                continue
            port = int(c.laddr.port)
            pid = int(c.pid or 0)
            if (port, pid) in seen:
                continue
            seen.add((port, pid))
            if pid not in pid_names:
                try:
                    pid_names[pid] = psutil.Process(pid).name() if pid else "System"
                except Exception:
                    pid_names[pid] = f"pid:{pid}"
            out.append({"port": port, "process": pid_names[pid], "pid": pid, "ip": c.laddr.ip})
    except Exception:
        pass
    out.sort(key=lambda x: x["port"])
    return out[:limit]


def _internet_latency_ms() -> float | None:
    t0 = time.perf_counter()
    try:
        with socket.create_connection(("8.8.8.8", 53), timeout=2.0):
            return round((time.perf_counter() - t0) * 1000.0, 1)
    except Exception:
        return None


def get_machine_profile_brief() -> str:
    """Compact one-line hardware/environment summary for FRIDAY's system prompt at startup."""
    try:
        host = socket.gethostname()
        ram = psutil.virtual_memory()
        cores = psutil.cpu_count(logical=False) or 0
        threads = psutil.cpu_count(logical=True) or 0
        gpus = _gpu_details()
        gpu_txt = ", ".join(
            f"{g['name']} ({g['vram_total_mb']}MB VRAM, {g['temp_c']}°C)" if g["temp_c"] is not None
            else f"{g['name']} ({g['vram_total_mb']}MB VRAM)"
            for g in gpus
        ) or "GPU integrada"
        disks = _disk_summary()
        disk_txt = ", ".join(f"{d['drive']} {d['free_gb']}GB livres/{d['total_gb']}GB" for d in disks[:2])
        ips = _local_ips()
        ip_txt = ", ".join(f"{k}={v}" for k, v in ips.items()) or "sem rede"
        return (
            f"Host: {host} | {platform.system()} {platform.release()} | "
            f"CPU: {cores}c/{threads}t | RAM: {ram.total/1e9:.1f}GB ({ram.percent:.0f}% em uso) | "
            f"GPU: {gpu_txt} | Disco: {disk_txt} | Rede: {ip_txt}"
        )
    except Exception:
        return f"Host: {socket.gethostname()} | {platform.system()} {platform.release()}"


def _domain_overview() -> str:
    cpu = psutil.cpu_percent(interval=0.2)
    freq = psutil.cpu_freq()
    ram = psutil.virtual_memory()
    bat = psutil.sensors_battery()
    uptime_s = max(0.0, time.time() - psutil.boot_time())
    uh, um = int(uptime_s // 3600), int((uptime_s % 3600) // 60)
    idle_s = _idle_seconds()
    gpus = _gpu_details()
    disks = _disk_summary()
    ips = _local_ips()
    dl, ul = _measure_bandwidth(0.30)

    lines = [
        f"Computador: {socket.gethostname()} ({platform.platform()})",
        f"CPU: {cpu:.1f}% ({psutil.cpu_count(logical=False)} núcleos / {psutil.cpu_count(logical=True)} threads"
        + (f", {freq.current:.0f} MHz)" if freq else ")"),
        f"RAM: {ram.used/1e9:.1f} / {ram.total/1e9:.1f} GB ({ram.percent:.1f}% em uso, {ram.available/1e9:.1f} GB livres)",
    ]
    for g in gpus:
        t_str = f", {g['temp_c']}°C" if g["temp_c"] is not None else ""
        lines.append(f"GPU: {g['name']} — uso {g['load_pct']}%{t_str}, VRAM {g['vram_used_mb']}/{g['vram_total_mb']} MB ({g['vram_pct']}%)")
    for d in disks:
        lines.append(f"Disco {d['drive']}: {d['used_gb']}/{d['total_gb']} GB ({d['used_pct']}% usado, {d['free_gb']} GB livres)")
    if bat:
        plug = "conectado na tomada" if bat.power_plugged else "na bateria"
        lines.append(f"Bateria: {bat.percent:.0f}% ({plug})")
    lines.append(f"Rede: {', '.join(f'{k}: {v}' for k, v in ips.items()) or 'desconectado'} | tráfego agora: ↓ {dl} Mbps / ↑ {ul} Mbps")
    idle_str = f" | inativo há {int(idle_s)}s" if idle_s is not None else ""
    lines.append(f"Uptime: {uh}h {um}m | Processos ativos: {len(psutil.pids())}{idle_str}")

    try:
        from actions.screen_processor import get_screen_context
        ctx = get_screen_context()
        if ctx:
            lines.append(ctx)
    except Exception:
        pass
    return "\n".join(lines)


def _domain_processes(limit: int = 8) -> str:
    data = _top_processes(limit=limit)
    lines = [f"Total de processos: {data['total_processes']}"]
    lines.append("Top processos por RAM:")
    for p in data["top_ram"]:
        lines.append(f"  - {p['name']} (PID {p['pid']}): {p['ram_mb']} MB RAM | {p['cpu_pct']}% CPU")
    lines.append("Top processos por CPU:")
    for p in data["top_cpu"]:
        lines.append(f"  - {p['name']} (PID {p['pid']}): {p['cpu_pct']}% CPU | {p['ram_mb']} MB RAM")
    return "\n".join(lines)


def _domain_storage(limit: int = 10) -> str:
    disks = _disk_summary()
    io_c = psutil.disk_io_counters()
    lines = ["Armazenamento:"]
    for d in disks:
        lines.append(f"  - {d['drive']} ({d['fstype']}): {d['used_gb']}/{d['total_gb']} GB ({d['used_pct']}% usado, {d['free_gb']} GB livres)")
    if io_c:
        lines.append(f"I/O acumulado desde o boot: leitura {io_c.read_bytes/1e9:.2f} GB | escrita {io_c.write_bytes/1e9:.2f} GB")
    rec = _recent_user_files(limit=limit)
    if rec:
        lines.append("Arquivos modificados recentemente (Downloads / Área de Trabalho / Documentos):")
        for f in rec:
            lines.append(f"  - [{f['modified']}] {f['name']} ({f['size_kb']} KB, pasta {f['folder']})")
    return "\n".join(lines)


def _domain_network() -> str:
    ips = _local_ips()
    dl, ul = _measure_bandwidth(0.35)
    lat = _internet_latency_ms()
    ports = _listening_ports(limit=18)
    lines = [
        f"Interfaces ativas: {', '.join(f'{k}={v}' for k, v in ips.items()) or 'nenhuma'}",
        f"Tráfego instantâneo: Download {dl} Mbps | Upload {ul} Mbps",
        f"Latência Internet (8.8.8.8): {lat} ms" if lat is not None else "Latência Internet: sem resposta direta (possível proxy/firewall)",
    ]
    wifi = _run_ps("netsh wlan show interfaces | Select-String 'SSID|Sinal|Signal|Estado|State'", timeout=4.0)
    if wifi:
        lines.append("Wi-Fi:\n" + wifi)
    if ports:
        dev_ports = [p for p in ports if p["port"] not in (135, 139, 445) and p["port"] < 49000]
        show = dev_ports or ports[:12]
        lines.append("Portas TCP em escuta:")
        for p in show[:12]:
            lines.append(f"  - :{p['port']} ({p['process']}, PID {p['pid']})")
    return "\n".join(lines)


def _domain_hardware() -> str:
    lines = [f"Host: {socket.gethostname()} | Arquitetura: {platform.machine()}"]
    for g in _gpu_details():
        t_str = f", {g['temp_c']}°C" if g["temp_c"] is not None else ""
        lines.append(f"NVIDIA GPU: {g['name']} — {g['vram_total_mb']} MB VRAM, uso {g['load_pct']}%{t_str}")

    try:
        from actions.screen_processor import list_screens
        mons = list_screens()
        lines.append(f"Monitores ({len(mons)}): " + "; ".join(m["label"] for m in mons))
    except Exception:
        pass

    ps_hw = _run_ps(
        "$out = @();"
        "$cpu = (Get-CimInstance Win32_Processor | Select-Object -First 1).Name; $out += 'CPU: ' + $cpu;"
        "$gpus = (Get-CimInstance Win32_VideoController | ForEach-Object { $_.Name }) -join ', '; $out += 'GPUs Windows: ' + $gpus;"
        "$snd = (Get-CimInstance Win32_SoundDevice | Where-Object { $_.Status -eq 'OK' } | ForEach-Object { $_.Name }) -join ', '; $out += 'Audio: ' + $snd;"
        "$com = (Get-CimInstance Win32_PnPEntity -Filter \"Caption LIKE '%(COM%'\" -ErrorAction SilentlyContinue | ForEach-Object { $_.Caption }) -join ', '; $out += 'Portas Seriais/COM: ' + $(if ($com) { $com } else { 'nenhuma' });"
        "$bt = (Get-PnpDevice -Class Bluetooth -Status OK -ErrorAction SilentlyContinue | Select-Object -First 8 -ExpandProperty FriendlyName) -join ', '; $out += 'Bluetooth OK: ' + $(if ($bt) { $bt } else { 'nenhum' });"
        "$prn = (Get-CimInstance Win32_Printer | ForEach-Object { $_.Name + $(if ($_.Default) {' [Padrao]'} else {''}) }) -join ', '; $out += 'Impressoras: ' + $(if ($prn) { $prn } else { 'nenhuma' });"
        "$out -join \"`n\"",
        timeout=7.0,
    )
    if ps_hw:
        lines.append(ps_hw)
    return "\n".join(lines)


def _domain_windows() -> str:
    from actions.screen_processor import get_screen_context
    return get_screen_context() or "Não foi possível listar as janelas abertas."


def _domain_clipboard() -> str:
    try:
        import pyperclip
        txt = pyperclip.paste()
        if not txt:
            return "A área de transferência (Ctrl+C) está vazia ou contém mídia não-textual."
        preview = txt[:1500]
        suffix = f"\n... (truncado de {len(txt)} caracteres)" if len(txt) > 1500 else ""
        return outcome.untrusted("clipboard", preview + suffix)
    except Exception as exc:
        return f"Não foi possível ler a área de transferência: {exc}"


def _domain_events(hours: int = 24, limit: int = 8) -> str:
    hours = max(1, min(168, int(hours or 24)))
    limit = max(1, min(20, int(limit or 8)))
    ps = (
        f"$since = (Get-Date).AddHours(-{hours}); "
        f"$ev = @(); "
        f"foreach ($log in @('System','Application')) {{ "
        f"  $ev += Get-WinEvent -FilterHashtable @{{LogName=$log; Level=1,2; StartTime=$since}} -MaxEvents {limit} -ErrorAction SilentlyContinue "
        f"}}; "
        f"$ev | Sort-Object TimeCreated -Descending | Select-Object -First {limit} | ForEach-Object {{ "
        f"  $msg = ($_.Message -replace '\\s+', ' '); if ($msg.Length -gt 160) {{ $msg = $msg.Substring(0, 160) + '...' }}; "
        f"  \"[$($_.TimeCreated.ToString('dd/MM HH:mm'))] [$($_.LogName)/$($_.ProviderName) #$($_.Id)] $msg\" "
        f"}}"
    )
    out = _run_ps(ps, timeout=7.0)
    if not out:
        return f"Nenhum erro crítico ou falha de sistema/aplicativo registrado nas últimas {hours}h."
    return f"Eventos de erro nas últimas {hours}h:\n" + out


def _domain_startup() -> str:
    ps = (
        "$items = @(); "
        "foreach ($k in @('HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Run','HKLM:\\Software\\Microsoft\\Windows\\CurrentVersion\\Run')) { "
        "  if (Test-Path $k) { "
        "    $p = Get-ItemProperty $k; "
        "    $p.PSObject.Properties | Where-Object { $_.Name -notlike 'PS*' } | ForEach-Object { $items += \"[Reg] $($_.Name) -> $($_.Value)\" } "
        "  } "
        "}; "
        "$sd = \"$env:APPDATA\\Microsoft\\Windows\\Start Menu\\Programs\\Startup\"; "
        "if (Test-Path $sd) { Get-ChildItem $sd | ForEach-Object { $items += \"[Startup] $($_.Name)\" } }; "
        "$items -join \"`n\""
    )
    out = _run_ps(ps, timeout=5.0)
    return "Programas configurados para iniciar com o Windows:\n" + (out or "Nenhum encontrado.")


def _domain_dev_env() -> str:
    lines: list[str] = []
    # Active dev tools / runtimes currently running
    dev_keywords = ("python", "node", "code", "antigravity", "agy", "arduino", "mqtt", "mosquitto", "docker", "wsl", "java", "ollama", "codex")
    running_dev: dict[str, int] = {}
    for p in psutil.process_iter(["name"]):
        try:
            n = (p.info.get("name") or "").lower()
            if any(k in n for k in dev_keywords):
                running_dev[n] = running_dev.get(n, 0) + 1
        except Exception:
            continue
    lines.append(
        "Processos Dev/IoT ativos: "
        + (", ".join(f"{k} (x{v})" for k, v in sorted(running_dev.items())) if running_dev else "nenhum")
    )
    # Dev listening ports
    ports = [p for p in _listening_ports(30) if p["port"] in (1883, 3000, 3001, 4200, 5000, 5173, 8000, 8080, 8888, 9000, 11434) or p["process"].lower().startswith(("python", "node", "mosquitto", "ollama"))]
    if ports:
        lines.append("Servidores locais em escuta: " + ", ".join(f":{p['port']} ({p['process']})" for p in ports))
    # Current project git status
    repo = Path(__file__).resolve().parent.parent
    try:
        br = subprocess.run(["git", "-C", str(repo), "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=True, timeout=3, **_WIN_HIDE).stdout.strip()
        st = subprocess.run(["git", "-C", str(repo), "status", "-s"], capture_output=True, text=True, timeout=3, **_WIN_HIDE).stdout.strip()
        changed = len([ln for ln in st.splitlines() if ln.strip()])
        lines.append(f"Repositório FRIDAY ({repo.name}): branch '{br}', {changed} arquivo(s) modificado(s)")
    except Exception:
        pass
    return "\n".join(lines)


def pc_intelligence(
    parameters: dict[str, Any],
    player: Any = None,
    speak: Any = None,
    session_memory: Any = None,
) -> str:
    params = parameters or {}
    domain = str(params.get("domain") or "overview").strip().lower()
    limit = int(params.get("limit") or 8)
    hours = int(params.get("hours") or 24)

    dispatch = {
        "overview":  _domain_overview,
        "processes": lambda: _domain_processes(limit=limit),
        "storage":   lambda: _domain_storage(limit=limit),
        "network":   _domain_network,
        "hardware":  _domain_hardware,
        "windows":   _domain_windows,
        "clipboard": _domain_clipboard,
        "events":    lambda: _domain_events(hours=hours, limit=limit),
        "startup":   _domain_startup,
        "dev_env":   _domain_dev_env,
    }
    fn = dispatch.get(domain)
    if fn is None:
        return outcome.failed(
            "pc_intelligence",
            f"Domínio desconhecido '{domain}'. Use: {', '.join(dispatch.keys())}.",
        )
    try:
        report = fn()
        return outcome.done("pc_intelligence", domain=domain, report=report)
    except Exception as exc:
        return outcome.failed("pc_intelligence", f"Falha ao coletar '{domain}': {exc}")


TOOL = {
    "name": "pc_intelligence",
    "description": (
        "Rich real-time PC intelligence & diagnostics for the user's Windows machine across 10 domains: "
        "'overview' (full CPU/RAM/GPU load+temp+VRAM/disk/network/uptime/idle/monitors snapshot), "
        "'processes' (top CPU & RAM hogs — find what is slowing down the PC), "
        "'storage' (all drives free/used GB, I/O, and recent files in Downloads/Desktop/Documents), "
        "'network' (IPs, Wi-Fi, live download/upload Mbps, latency, listening TCP ports -> process), "
        "'hardware' (CPU, GPUs, audio devices, 3 monitors, Serial/COM ports for Arduino/IoT, Bluetooth, printers), "
        "'windows' (focused window, mouse position, all visible windows per monitor), "
        "'clipboard' (read current Ctrl+C text to summarize/translate/analyze), "
        "'events' (Windows Event Log critical/error diagnostics in last 24h), "
        "'startup' (apps starting with Windows), and "
        "'dev_env' (active Python/Node/Arduino/MQTT/Docker processes, local dev ports, Git branch)."
    ),
    "brief": (
        "Inspects detailed PC info: overview, top RAM/CPU processes, storage & recent files, network/ports/speed, hardware/COM/Bluetooth/printers, open windows, clipboard, Windows error logs, startup apps, dev/IoT env."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "domain": {
                "type": "STRING",
                "enum": [
                    "overview", "processes", "storage", "network", "hardware",
                    "windows", "clipboard", "events", "startup", "dev_env",
                ],
                "description": "Which PC information domain to inspect (default: 'overview').",
            },
            "limit": {
                "type": "INTEGER",
                "description": "Optional max items for processes, storage recent files, or events (default: 8).",
            },
            "hours": {
                "type": "INTEGER",
                "description": "Lookback hours for 'events' (default: 24).",
            },
        },
        "required": ["domain"],
    },
    "handler": pc_intelligence,
}
