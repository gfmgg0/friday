"""
FRIDAY Pokémon Desktop Companion — inspired by Ez-quasedev/pokepet.

A frameless, pixel-crisp, translucent PyQt6 desktop avatar for FRIDAY that:
  - Uses all 560 official sprites extracted from Ez-quasedev/pokepet
    (56 Pokémon × 5 styles: Black & White animated GIFs, HGSS, GBA FireRed,
     GBA Emerald, GBC Crystal × Normal & Shiny).
  - Walks autonomously across the entire desktop (all connected monitors or
    current screen), with hopping, gravity, squash & stretch, drag & drop,
    particles, evolutions, and petting/special-move interactions.
  - Speaks live with FRIDAY: displays her real-time spoken responses in a
    floating speech bubble, pulses with her royal-purple aura (#8a2be2) when
    speaking/listening, shows a subtle thinking indicator, and naps (Zzz)
    when muted/sleeping.
  - Stays ALWAYS ON TOP of every application EXCEPT Microsoft Teams
    (via flicker-free Win32 SetWindowPos Z-order management).
"""
from __future__ import annotations

import math
import platform
import random
import sys
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from PIL import Image, ImageSequence
from PyQt6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QAction,
    QBrush,
    QColor,
    QCursor,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
)
from PyQt6.QtWidgets import QMenu, QWidget


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


SPRITES_ROOT = _base_dir() / "assets" / "pokepet"

STYLE_LABELS = {
    "bw":      "Animado (Black & White)",
    "hgss":    "Pixel Detalhado (HGSS)",
    "gba":     "Game Boy Advance (FireRed)",
    "emerald": "Game Boy Advance (Emerald)",
    "gbc":     "Game Boy Color (Crystal)",
}

BEHAVIOR_LABELS = {
    "roam_all": "Livre por todas as telas",
    "roam":     "Livre na tela atual",
    "corner":   "Ficar no cantinho",
    "pinned":   "Posição fixa",
}


_WING_FLYER_IDS = {6, 130, 149, 249, 384}  # Charizard, Gyarados, Dragonite, Lugia, Rayquaza
_FLOAT_FLYER_IDS = {39, 40, 92, 93, 94, 148, 150, 151, 282}  # Jigglypuff, Wigglytuff, Gastly, Haunter, Gengar, Dragonair, Mewtwo, Mew, Gardevoir


def _fold(text: str) -> str:
    s = unicodedata.normalize("NFKD", str(text or ""))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return "".join(ch for ch in s.lower() if ch.isalnum())


# ── Species Catalog (56 Pokémon from Ez-quasedev/pokepet) ────────────────────
@dataclass(frozen=True)
class PokemonSpecies:
    id: int
    name: str
    family: str
    move_name: str
    particle: str          # heart | spark | flame | bubble | leaf | star | note | zzz | ghost
    accent: str            # hex color
    evolves_to: tuple[int, ...] = ()
    cry: str = ""
    flight_mode: str = "none"   # "none" | "wing" | "float"

    @property
    def can_fly(self) -> bool:
        return self.flight_mode != "none"


def _build_species_catalog() -> list[PokemonSpecies]:
    sp: list[PokemonSpecies] = []

    def add(pid, name, family, move, particle, accent, evos=(), cry=""):
        fmode = "wing" if pid in _WING_FLYER_IDS else ("float" if pid in _FLOAT_FLYER_IDS else "none")
        sp.append(PokemonSpecies(pid, name, family, move, particle, accent, tuple(evos), cry or name, fmode))

    f = "Linha Pikachu (Pichu → Raichu)"
    add(172, "Pichu", f, "Choquezinho", "spark", "#ffe15a", (25,), "Pichu")
    add(25, "Pikachu", f, "Choque do Trovão", "spark", "#ffd228", (26,), "Pika! Pika")
    add(26, "Raichu", f, "Trovão Máximo", "spark", "#f5a523", (), "Raaai-chu")

    f = "Linha Charmander (→ Charizard)"
    add(4, "Charmander", f, "Brasa", "flame", "#ff732d", (5,), "Char! Char")
    add(5, "Charmeleon", f, "Lança-Chamas", "flame", "#eb4628", (6,), "Charmeleon")
    add(6, "Charizard", f, "Explosão de Fogo", "flame", "#ff5f1e", (), "ROAAAR")

    f = "Linha Bulbasaur (→ Venusaur)"
    add(1, "Bulbasaur", f, "Folha Navalha", "leaf", "#50c86e", (2,), "Bulba! Saur")
    add(2, "Ivysaur", f, "Chicote de Vinha", "leaf", "#41b973", (3,), "Ivy-saur")
    add(3, "Venusaur", f, "Raio Solar", "leaf", "#37af5f", (), "Venu-saur")

    f = "Linha Squirtle (→ Blastoise)"
    add(7, "Squirtle", f, "Jato de Bolhas", "bubble", "#46b4ff", (8,), "Squirtle")
    add(8, "Wartortle", f, "Pulso d'Água", "bubble", "#4196f0", (9,), "Wartortle")
    add(9, "Blastoise", f, "Hidro Bomba", "bubble", "#2d7de6", (), "Blastoise")

    f = "Linha Eevee (6 formas)"
    add(133, "Eevee", f, "Estrela Cadente", "star", "#d79b5f", (134, 135, 136, 196, 197), "Vee! Vee")
    add(134, "Vaporeon", f, "Jato d'Água", "bubble", "#4bbef0", (), "Vapo-reon")
    add(135, "Jolteon", f, "Relâmpago", "spark", "#ffe137", (), "Jolt-eon")
    add(136, "Flareon", f, "Labareda", "flame", "#f5692d", (), "Flare-on")
    add(196, "Espeon", f, "Psíquico", "star", "#d791eb", (), "Espe-on")
    add(197, "Umbreon", f, "Pulso Sombrio", "ghost", "#7882b9", (), "Umbre-on")

    f = "Linha Gengar (Gastly → Gengar)"
    add(92, "Gastly", f, "Sombra Noturna", "ghost", "#965fdc", (93,), "Gastly~")
    add(93, "Haunter", f, "Garra Sombria", "ghost", "#a564eb", (94,), "Haunt-hehe")
    add(94, "Gengar", f, "Bola Sombria", "ghost", "#9b55f0", (), "Gengaaar")

    f = "Linha Dragonite (Dratini → Dragonite)"
    add(147, "Dratini", f, "Fúria do Dragão", "bubble", "#69a5f5", (148,), "Dratini~")
    add(148, "Dragonair", f, "Pulso do Dragão", "star", "#5faffa", (149,), "Dragonair")
    add(149, "Dragonite", f, "Hiper Raio", "flame", "#f5a546", (), "Dragonite")

    f = "Linha Gyarados (Magikarp → Gyarados)"
    add(129, "Magikarp", f, "Splash Épico", "bubble", "#f56941", (130,), "Karp! Karp")
    add(130, "Gyarados", f, "Hidro Bomba", "bubble", "#3796f5", (), "GYARADOS")

    f = "Iniciais de Hoenn"
    add(258, "Mudkip", f, "Jato d'Água", "bubble", "#41aaf5", (259,), "Mud! Kip")
    add(259, "Marshtomp", f, "Tiro de Lama", "bubble", "#50a0e1", (260,), "Marsh!")
    add(260, "Swampert", f, "Hidro Canhão", "bubble", "#3c8ce1", (), "Swampert")
    add(255, "Torchic", f, "Brasa", "flame", "#ff9132", (256,), "Chic! Chic")
    add(256, "Combusken", f, "Chute Duplo", "flame", "#f5692d", (257,), "Combusken")
    add(257, "Blaziken", f, "Chute Flamejante", "flame", "#eb412d", (), "Blaziken")
    add(252, "Treecko", f, "Absorver", "leaf", "#5fcd5f", (253,), "Treecko")
    add(253, "Grovyle", f, "Lâmina de Folha", "leaf", "#4bc35a", (254,), "Grovyle")
    add(254, "Sceptile", f, "Tempestade de Folhas", "leaf", "#37b455", (), "Sceptile")

    f = "Linha Cyndaquil (→ Typhlosion)"
    add(155, "Cyndaquil", f, "Brasa", "flame", "#ff8232", (156,), "Cynda~")
    add(156, "Quilava", f, "Roda de Fogo", "flame", "#f5692d", (157,), "Quilava")
    add(157, "Typhlosion", f, "Erupção", "flame", "#f55523", (), "Typhlosion")

    f = "Lucario & Gardevoir"
    add(447, "Riolu", f, "Palma de Força", "star", "#4b96eb", (448,), "Riolu!")
    add(448, "Lucario", f, "Esfera de Aura", "star", "#4187eb", (), "Lucario")
    add(280, "Ralts", f, "Confusão", "star", "#7dd796", (281,), "Ralts~")
    add(281, "Kirlia", f, "Feixe Psíquico", "star", "#73d29b", (282,), "Kirlia~")
    add(282, "Gardevoir", f, "Brilho Lunar", "star", "#6ed7a5", (), "Gardevoir")

    f = "Clássicos de Kanto"
    add(143, "Snorlax", f, "Descanso Épico", "zzz", "#5fa0c3", (), "Snooor")
    add(39, "Jigglypuff", f, "Canção", "note", "#ff91c3", (40,), "Jiggly~")
    add(40, "Wigglytuff", f, "Voz Hiper", "note", "#ff82b9", (), "Wiggly~")
    add(54, "Psyduck", f, "Confusão", "bubble", "#facd46", (55,), "Psy-ay-ay")
    add(55, "Golduck", f, "Hidro Bomba", "bubble", "#419beb", (), "Golduck")
    add(52, "Meowth", f, "Dia de Pagamento", "star", "#f0d796", (53,), "Meowth!")
    add(53, "Persian", f, "Corte Rápido", "star", "#ebcd91", (), "Persian")
    add(58, "Growlithe", f, "Roda de Fogo", "flame", "#f5782d", (59,), "Au! Growl")
    add(59, "Arcanine", f, "Velocidade Extrema", "flame", "#fa6e23", (), "Arcanine")

    f = "Lendários"
    add(151, "Mew", f, "Psíquico", "star", "#ffa0d7", (), "Mew! Mew")
    add(150, "Mewtwo", f, "Golpe Psíquico", "ghost", "#af78eb", (), "Mewtwo")
    add(249, "Lugia", f, "Aero Explosão", "bubble", "#91bef5", (), "Lugiaaa")
    add(384, "Rayquaza", f, "Ascensão do Dragão", "leaf", "#41cd73", (), "RAYQUAZA")
    return sp


SPECIES_CATALOG: list[PokemonSpecies] = _build_species_catalog()
SPECIES_BY_ID: dict[int, PokemonSpecies] = {s.id: s for s in SPECIES_CATALOG}


def find_species(query: int | str) -> Optional[PokemonSpecies]:
    """Resolve a Pokémon by numeric Dex ID or name (accent/case insensitive)."""
    if isinstance(query, int):
        return SPECIES_BY_ID.get(query)
    raw = str(query or "").strip()
    if raw.isdigit():
        return SPECIES_BY_ID.get(int(raw))
    needle = _fold(raw)
    if not needle:
        return None
    for s in SPECIES_CATALOG:
        if _fold(s.name) == needle:
            return s
    for s in SPECIES_CATALOG:
        if needle in _fold(s.name) or _fold(s.name) in needle:
            return s
    return None


# ── Sprite Decoding (Pillow -> QPixmap with crisp pixel art) ─────────────────
@dataclass
class SpriteFrame:
    normal: QPixmap
    flipped: QPixmap
    delay_ms: int


def _pil_to_qpixmap(im: Image.Image) -> QPixmap:
    rgba = im.convert("RGBA")
    data = rgba.tobytes("raw", "RGBA")
    qimg = QImage(data, rgba.width, rgba.height, rgba.width * 4, QImage.Format.Format_RGBA8888).copy()
    return QPixmap.fromImage(qimg)


def _trim_transparent(im: Image.Image) -> Image.Image:
    rgba = im.convert("RGBA")
    bbox = rgba.getbbox()
    if not bbox:
        return rgba
    return rgba.crop(bbox)


def load_sprite_frames(pokemon_id: int, style: str = "bw", shiny: bool = False) -> list[SpriteFrame]:
    """Load normal + horizontally-flipped QPixmap frames for a Pokémon."""
    style = style if style in STYLE_LABELS else "bw"
    suffix = "_shiny" if shiny else ""
    ext = "gif" if style == "bw" else "png"

    candidates = [
        SPRITES_ROOT / style / f"{pokemon_id}{suffix}.{ext}",
        SPRITES_ROOT / style / f"{pokemon_id}.{ext}",
        SPRITES_ROOT / "bw" / f"{pokemon_id}{suffix}.gif",
        SPRITES_ROOT / "hgss" / f"{pokemon_id}{suffix}.png",
        SPRITES_ROOT / "bw" / "25.gif",
    ]
    path = next((p for p in candidates if p.is_file() and p.stat().st_size > 40), None)
    if path is None:
        return []

    frames: list[SpriteFrame] = []
    try:
        with Image.open(path) as img:
            is_gif = path.suffix.lower() == ".gif" and getattr(img, "n_frames", 1) > 1
            if is_gif:
                for raw_frame in ImageSequence.Iterator(img):
                    rgba = raw_frame.convert("RGBA")
                    delay = int(raw_frame.info.get("duration", 80) or 80)
                    if delay < 35:
                        delay = 65
                    pm_norm = _pil_to_qpixmap(rgba)
                    pm_flip = _pil_to_qpixmap(rgba.transpose(Image.Transpose.FLIP_LEFT_RIGHT))
                    frames.append(SpriteFrame(pm_norm, pm_flip, delay))
            else:
                trimmed = _trim_transparent(img)
                pm_norm = _pil_to_qpixmap(trimmed)
                pm_flip = _pil_to_qpixmap(trimmed.transpose(Image.Transpose.FLIP_LEFT_RIGHT))
                frames.append(SpriteFrame(pm_norm, pm_flip, 100))
    except Exception as exc:
        print(f"[PokePet] Failed to load sprite {path}: {exc}")
    return frames


# ── Windows Z-Order Guard: On Top of Everything EXCEPT Microsoft Teams ───────
_TEAMS_EXE_NAMES = {"ms-teams.exe", "teams.exe", "msteams.exe"}
_PID_IS_TEAMS_CACHE: dict[int, tuple[bool, float]] = {}


def _is_teams_window(hwnd: int, title: str, pid: int) -> bool:
    """True when a window belongs to Microsoft Teams (desktop app, new Teams, or Teams PWA/tab)."""
    low_title = (title or "").lower()
    if "microsoft teams" in low_title or low_title == "teams":
        return True
    if pid <= 0 or platform.system() != "Windows":
        return False

    now = time.monotonic()
    cached = _PID_IS_TEAMS_CACHE.get(pid)
    if cached and (now - cached[1]) < 30.0:
        return cached[0]

    is_teams = False
    try:
        import ctypes
        from ctypes import wintypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        kernel32 = ctypes.windll.kernel32
        hproc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if hproc:
            try:
                buf = ctypes.create_unicode_buffer(512)
                size = wintypes.DWORD(512)
                if kernel32.QueryFullProcessImageNameW(hproc, 0, buf, ctypes.byref(size)):
                    exe_name = Path(buf.value).name.lower()
                    is_teams = exe_name in _TEAMS_EXE_NAMES
            finally:
                kernel32.CloseHandle(hproc)
    except Exception:
        is_teams = False

    if len(_PID_IS_TEAMS_CACHE) > 256:
        _PID_IS_TEAMS_CACHE.clear()
    _PID_IS_TEAMS_CACHE[pid] = (is_teams, now)
    return is_teams


def _rects_intersect(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> bool:
    return not (a[2] <= b[0] or a[0] >= b[2] or a[3] <= b[1] or a[1] >= b[3])


def compute_zorder_action_windows(pet_hwnd: int, pet_rect: tuple[int, int, int, int]) -> tuple[str, int]:
    """
    Inspect live Win32 Z-order (topmost -> bottommost) and decide:
      - ('behind', teams_hwnd): Microsoft Teams is above/covering the Pokémon rect ->
        slip strictly behind `teams_hwnd` so Teams stays ON TOP of the Pokémon.
      - ('topmost', 0): Any other app (or desktop) is underneath -> stay HWND_TOPMOST
        so the Pokémon stays ON TOP of every non-Teams application.
    """
    if platform.system() != "Windows" or not pet_hwnd:
        return ("topmost", 0)

    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        fg_hwnd = int(user32.GetForegroundWindow() or 0)

        WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        GWL_EXSTYLE = -20
        WS_EX_TOOLWINDOW = 0x00000080

        top_overlapping_is_teams: Optional[int] = None
        first_normal_overlap_seen = False
        fg_teams_overlap: Optional[int] = None

        def _cb(hwnd, _lparam):
            nonlocal top_overlapping_is_teams, first_normal_overlap_seen, fg_teams_overlap
            ihwnd = int(hwnd)
            if ihwnd == pet_hwnd:
                return True
            if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
                return True

            rect = wintypes.RECT()
            if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                return True
            w = int(rect.right - rect.left)
            h = int(rect.bottom - rect.top)
            if w < 80 or h < 60:
                return True

            wrect = (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))
            if not _rects_intersect(pet_rect, wrect):
                return True

            length = user32.GetWindowTextLengthW(hwnd)
            title = ""
            if length > 0:
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                title = (buf.value or "").strip()

            pid_dw = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid_dw))
            pid = int(pid_dw.value)

            is_teams = _is_teams_window(ihwnd, title, pid)
            if is_teams:
                if ihwnd == fg_hwnd:
                    fg_teams_overlap = ihwnd
                if not first_normal_overlap_seen and top_overlapping_is_teams is None:
                    top_overlapping_is_teams = ihwnd
                    return False  # Found topmost overlapping window is Teams!
                return True

            # Ignore desktop shell / tool overlays when deciding if a real app covers Teams
            if title in ("", "Program Manager", "Windows Input Experience"):
                return True
            exstyle = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            if exstyle & WS_EX_TOOLWINDOW:
                return True

            if not first_normal_overlap_seen:
                first_normal_overlap_seen = True
            return True

        user32.EnumWindows(WNDENUMPROC(_cb), 0)

        target_teams = fg_teams_overlap or top_overlapping_is_teams
        if target_teams:
            return ("behind", target_teams)
        return ("topmost", 0)
    except Exception:
        return ("topmost", 0)


def apply_zorder_windows(pet_hwnd: int, mode: str, anchor_hwnd: int = 0) -> None:
    """Apply flicker-free Win32 SetWindowPos without activating or stealing focus."""
    if platform.system() != "Windows" or not pet_hwnd:
        return
    try:
        import ctypes
        user32 = ctypes.windll.user32
        SWP_NOMOVE = 0x0002
        SWP_NOSIZE = 0x0001
        SWP_NOACTIVATE = 0x0010
        flags = SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE
        HWND_TOPMOST = ctypes.c_void_p(-1)
        HWND_NOTOPMOST = ctypes.c_void_p(-2)

        if mode == "behind" and anchor_hwnd:
            # First drop TOPMOST, then place strictly behind the Teams window
            user32.SetWindowPos(ctypes.c_void_p(pet_hwnd), HWND_NOTOPMOST, 0, 0, 0, 0, flags)
            user32.SetWindowPos(ctypes.c_void_p(pet_hwnd), ctypes.c_void_p(anchor_hwnd), 0, 0, 0, 0, flags)
        else:
            user32.SetWindowPos(ctypes.c_void_p(pet_hwnd), HWND_TOPMOST, 0, 0, 0, 0, flags)
    except Exception:
        pass


# ── Particle System ──────────────────────────────────────────────────────────
@dataclass
class Particle:
    x: float
    y: float
    vx: float
    vy: float
    life: float
    max_life: float
    size: float
    color: QColor
    kind: str
    phase: float = 0.0


# ── Main Translucent Pokémon Companion Overlay ───────────────────────────────
class PokePetOverlay(QWidget):
    """
    Frameless transparent desktop Pokémon avatar for FRIDAY.
    Walks across all screens, speaks FRIDAY's replies in a floating bubble,
    and automatically yields Z-order ONLY to Microsoft Teams.
    """

    toggle_main_window_requested = pyqtSignal()

    CANVAS_W = 380
    CANVAS_H = 330
    GROUND_PAD = 14

    def __init__(
        self,
        parent=None,
        on_toggle_main: Optional[Callable[[], None]] = None,
    ):
        # No parent so it has its own independent top-level HWND for Win32 Z-order!
        super().__init__(None)
        self._on_toggle_main = on_toggle_main

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setMouseTracking(True)
        self.setFixedSize(self.CANVAS_W, self.CANVAS_H)

        # Load persisted settings
        from memory.config_manager import get_pokepet_config
        cfg = get_pokepet_config()
        self._pokemon_id: int = int(cfg.get("pokemon_id", 25))
        self._style: str = str(cfg.get("style", "bw"))
        self._shiny: bool = bool(cfg.get("shiny", False))
        self._scale: float = float(cfg.get("scale", 2.0))
        self._behavior: str = str(cfg.get("behavior", "roam_all"))
        self._enabled: bool = bool(cfg.get("enabled", True))
        self._free_flight: bool = bool(cfg.get("free_flight", False))

        self._species: PokemonSpecies = SPECIES_BY_ID.get(self._pokemon_id, SPECIES_BY_ID[25])
        self._frames: list[SpriteFrame] = []
        self._frame_idx: int = 0
        self._frame_timer_ms: float = 0.0

        # Physics, walking & 2D free flight
        self._rng = random.Random()
        self._pos_x: float = 100.0
        self._pos_y: float = 100.0
        self._vel_x: float = 0.0
        self._vel_y: float = 0.0
        self._facing_right: bool = True
        self._hop_y: float = 0.0
        self._hop_vy: float = 0.0
        self._squash: float = 1.0
        self._anim_clock: float = 0.0
        self._walk_dir: int = 1
        self._walk_timer: float = 3.0
        self._walk_sprint: bool = False
        self._idle_timer: float = 0.0
        self._corner_anchor_x: float = 100.0
        self._evolve_flash: float = 0.0
        self._zzz_cd: float = 0.0
        self._think_spark_cd: float = 0.0

        # Flight state (2D soaring across entire screen(s) + banking tilt + wind trails)
        self._is_flying: bool = False
        self._force_landed: bool = False
        self._flight_target_x: float = 200.0
        self._flight_target_y: float = 200.0
        self._flight_hover_timer: float = 0.0
        self._flight_rest_timer: float = 0.0
        self._flight_angle: float = 0.0
        self._flight_trail_cd: float = 0.0
        self._perch_y: Optional[float] = None
        self._perch_min_x: float = 0.0
        self._perch_max_x: float = 0.0
        self._perch_timer: float = 0.0

        # Drag & interaction
        self._dragging: bool = False
        self._drag_moved: bool = False
        self._drag_start_mouse = QPoint()
        self._drag_start_pos = QPoint()
        self._last_click_ts: float = 0.0
        self._hovering: bool = False

        # FRIDAY live state & speech
        self._assistant_state: str = "LISTENING"
        self._audio_level: float = 0.0
        self._speech_text: str = ""
        self._speech_timer: float = 0.0
        self._particles: list[Particle] = []

        # Z-order state tracking
        self._last_z_mode: str = ""
        self._last_z_anchor: int = 0
        self._last_tick_ts: float = time.monotonic()

        self._reload_sprites()
        self._init_position()
        if self._can_fly_now() and self._behavior in ("roam_all", "roam"):
            self._start_flight(announce=False)

        # 30 FPS animation & physics loop
        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(33)
        self._tick_timer.timeout.connect(self._on_tick)
        self._tick_timer.start()

        # ~150 ms Win32 Z-order guard (on top of all apps EXCEPT Microsoft Teams)
        self._z_timer = QTimer(self)
        self._z_timer.setInterval(150)
        self._z_timer.timeout.connect(self._enforce_teams_zorder)
        self._z_timer.start()

        self.show_speech(f"FRIDAY online! {self._species.name} pronto às suas ordens, Senhor.", 5.0)
        self._spawn_particles(self._species.particle, 8, QColor(self._species.accent))

    # ── Persistence ──────────────────────────────────────────────────────────
    def _save_config(self) -> None:
        try:
            from memory.config_manager import save_pokepet_config
            save_pokepet_config({
                "pokemon_id": self._pokemon_id,
                "style": self._style,
                "shiny": self._shiny,
                "scale": self._scale,
                "behavior": self._behavior,
                "enabled": self._enabled,
                "free_flight": self._free_flight,
            })
        except Exception as exc:
            print(f"[PokePet] Could not save config: {exc}")

    def _can_fly_now(self) -> bool:
        return bool(self._species.can_fly or self._free_flight)

    def _active_flight_style(self) -> str:
        if self._species.flight_mode != "none":
            return self._species.flight_mode
        return "float" if self._free_flight else "none"

    def _pick_flight_target(self) -> None:
        rects = self._all_work_rects()
        if self._behavior == "roam":
            target_rect = self._screen_rect_for_point(
                self._pos_x + self.CANVAS_W / 2.0,
                self._pos_y + self.CANVAS_H / 2.0,
            )
        else:
            target_rect = self._rng.choice(rects)

        min_x = float(target_rect.left() + 65 - self.CANVAS_W // 2)
        max_x = float(target_rect.right() - 65 - self.CANVAS_W // 2)
        # Allow soaring across the FULL vertical span of the monitor (top -> bottom!)
        min_y = float(target_rect.top() - 75)
        max_y = float(target_rect.bottom() - self.CANVAS_H - 20)
        if max_x < min_x:
            max_x = min_x
        if max_y < min_y:
            max_y = min_y
        self._flight_target_x = self._rng.uniform(min_x, max_x)
        self._flight_target_y = self._rng.uniform(min_y, max_y)

    def _start_flight(self, announce: bool = False) -> None:
        self._is_flying = True
        self._force_landed = False
        self._perch_y = None
        self._walk_dir = 0
        self._flight_hover_timer = 0.0
        self._flight_rest_timer = 0.0
        self._vel_y = -95.0  # graceful liftoff impulse
        self._pick_flight_target()
        self._spawn_particles("wind", 6, QColor(self._species.accent))
        if announce:
            self.show_speech(f"{self._species.name} decolou! Voando livre pela tela, Senhor!", 3.8)

    def _land_flight(self, announce: bool = False, manual: bool = False) -> None:
        self._is_flying = False
        self._force_landed = manual
        self._flight_angle = 0.0
        self._vel_x = 0.0
        self._flight_rest_timer = self._rng.uniform(6.0, 12.0) if not manual else 0.0
        if announce:
            self.show_speech(f"{self._species.name} pousando suavemente.", 3.0)

    def set_free_flight(self, enabled: bool) -> None:
        self._free_flight = bool(enabled)
        self._save_config()
        if self._free_flight and self._behavior in ("roam_all", "roam"):
            self._start_flight(announce=True)
        elif not self._can_fly_now() and self._is_flying:
            self._land_flight(announce=True, manual=False)

    def takeoff(self) -> tuple[bool, str]:
        if not self._can_fly_now():
            # Automatically enable free flight when the user explicitly asks the Pokémon to fly!
            self._free_flight = True
            self._save_config()
        if self._behavior in ("corner", "pinned"):
            self._behavior = "roam_all"
            self._save_config()
        self._start_flight(announce=True)
        return True, f"{self._species.name} decolou e está voando livremente por toda a tela!"

    def land(self) -> tuple[bool, str]:
        self._land_flight(announce=True, manual=True)
        return True, f"{self._species.name} pousou."

    # ── Screen Geometry Helpers (Multi-Monitor Aware) ────────────────────────
    def _all_work_rects(self) -> list[QRect]:
        screens = QGuiApplication.screens()
        if not screens:
            return [QRect(0, 0, 1600, 900)]
        rects = [s.availableGeometry() for s in screens]
        rects.sort(key=lambda r: (r.left(), r.top()))
        return rects

    def _screen_rect_for_point(self, px: float, py: float) -> QRect:
        rects = self._all_work_rects()
        ix, iy = int(round(px)), int(round(py))
        for r in rects:
            if r.contains(ix, iy):
                return r
        # Nearest screen by horizontal center
        return min(rects, key=lambda r: abs(px - r.center().x()))

    def _init_position(self) -> None:
        primary = QGuiApplication.primaryScreen()
        wa = primary.availableGeometry() if primary else QRect(0, 0, 1600, 900)
        self._corner_anchor_x = float(wa.right() - self.CANVAS_W // 2 - 80)
        self._pos_x = self._corner_anchor_x
        self._pos_y = float(wa.bottom() - self.CANVAS_H + self.GROUND_PAD)
        self.move(int(round(self._pos_x)), int(round(self._pos_y)))

    # ── Public API (called from UI / FRIDAY / voice action) ──────────────────
    def set_assistant_state(self, state: str) -> None:
        st = str(state or "LISTENING").upper()
        prev = self._assistant_state
        self._assistant_state = st
        if st == "SPEAKING" and prev != "SPEAKING":
            self._hop_vy = -4.2
        elif st == "THINKING" and prev != "THINKING":
            self._spawn_particles("star", 4, QColor("#b975ff"))

    def set_audio_level(self, level: float) -> None:
        self._audio_level = max(0.0, min(1.0, float(level or 0.0)))

    def show_speech(self, text: str, duration: Optional[float] = None) -> None:
        clean = " ".join(str(text or "").strip().split())
        if not clean:
            return
        if len(clean) > 220:
            clean = clean[:217].rstrip() + "..."
        self._speech_text = clean
        if duration is None:
            duration = max(4.5, min(14.0, len(clean) * 0.065 + 2.5))
        self._speech_timer = float(duration)
        self._hop_vy = min(self._hop_vy, -3.5)

    def select_pokemon(self, query: int | str, announce: bool = True) -> Optional[PokemonSpecies]:
        sp = find_species(query)
        if not sp:
            return None
        self._species = sp
        self._pokemon_id = sp.id
        self._perch_y = None
        self._reload_sprites()
        if self._can_fly_now() and self._behavior in ("roam_all", "roam") and not self._force_landed:
            self._start_flight(announce=False)
        elif not self._can_fly_now():
            self._is_flying = False
            self._flight_angle = 0.0
        self._save_config()
        if announce:
            self._hop_vy = -6.5
            shiny_tag = " (Shiny ✨)" if self._shiny else ""
            fly_tag = " · Voador 🪽" if sp.can_fly else ""
            self.show_speech(f"{sp.name} assumiu o posto{shiny_tag}{fly_tag}, Senhor!", 4.0)
            self._spawn_particles(sp.particle, 10, QColor(sp.accent))
        return sp

    def evolve_pokemon(self, target_query: Optional[int | str] = None) -> tuple[bool, str]:
        if not self._species.evolves_to:
            return False, f"{self._species.name} já está em sua forma máxima."
        chosen_id = self._species.evolves_to[0]
        if target_query:
            cand = find_species(target_query)
            if cand and cand.id in self._species.evolves_to:
                chosen_id = cand.id
        old_name = self._species.name
        new_sp = SPECIES_BY_ID.get(chosen_id)
        if not new_sp:
            return False, "Evolução indisponível."
        self._species = new_sp
        self._pokemon_id = new_sp.id
        self._evolve_flash = 1.3
        self._hop_vy = -8.0
        self._reload_sprites()
        if self._can_fly_now() and self._behavior in ("roam_all", "roam"):
            self._start_flight(announce=False)
        self._save_config()
        self._spawn_particles("star", 16, QColor("#ffdc50"))
        self._spawn_particles(new_sp.particle, 10, QColor(new_sp.accent))
        self.show_speech(f"{old_name} evoluiu para {new_sp.name}!", 5.0)
        return True, f"{old_name} evoluiu para {new_sp.name}!"

    def set_shiny(self, enabled: bool) -> None:
        self._shiny = bool(enabled)
        self._reload_sprites()
        self._save_config()
        self._spawn_particles("star", 10, QColor("#ffe15a"))
        self.show_speech(
            f"{self._species.name} Shiny ativado ✨" if self._shiny else f"{self._species.name} forma clássica.",
            3.5,
        )

    def set_style(self, style: str) -> bool:
        s = str(style or "").strip().lower()
        if s not in STYLE_LABELS:
            return False
        self._style = s
        self._reload_sprites()
        self._save_config()
        self.show_speech(f"Estilo: {STYLE_LABELS[s]}", 3.5)
        return True

    def set_scale(self, scale: float) -> None:
        self._scale = max(1.0, min(3.5, float(scale)))
        self._save_config()

    def set_behavior(self, behavior: str) -> bool:
        b = str(behavior or "").strip().lower()
        if b not in BEHAVIOR_LABELS:
            return False
        self._behavior = b
        self._perch_y = None
        if b in ("corner", "pinned") and self._is_flying:
            self._land_flight(announce=False, manual=False)
        elif b in ("roam_all", "roam") and self._can_fly_now() and not self._force_landed:
            self._start_flight(announce=False)
        self._save_config()
        self.show_speech(f"Modo: {BEHAVIOR_LABELS[b]}", 3.5)
        return True

    def set_pet_visible(self, visible: bool) -> None:
        self._enabled = bool(visible)
        self._save_config()
        if visible:
            self.show()
            self._enforce_teams_zorder(force=True)
        else:
            self.hide()

    def do_pet(self) -> None:
        self._hop_vy = -6.0
        self._squash = 0.84
        self._spawn_particles("heart", 6, QColor("#ff5588"))
        lines = [
            f"{self._species.cry}! ♥",
            f"{self._species.name} adorou o carinho, Senhor!",
            "Às suas ordens, Senhor! ♥",
        ]
        self.show_speech(self._rng.choice(lines), 3.5)

    def do_special_move(self) -> None:
        self._hop_vy = -7.2
        self._squash = 0.80
        self._spawn_particles(self._species.particle, 14, QColor(self._species.accent))
        self.show_speech(f"{self._species.name.upper()}! {self._species.move_name}!", 4.0)

    def status_dict(self) -> dict:
        return {
            "visible": self.isVisible(),
            "pokemon_id": self._pokemon_id,
            "pokemon_name": self._species.name,
            "shiny": self._shiny,
            "style": self._style,
            "style_label": STYLE_LABELS.get(self._style, self._style),
            "scale": self._scale,
            "behavior": self._behavior,
            "behavior_label": BEHAVIOR_LABELS.get(self._behavior, self._behavior),
            "can_fly": self._species.can_fly,
            "flight_mode": self._active_flight_style(),
            "is_flying": self._is_flying,
            "free_flight": self._free_flight,
            "can_evolve": bool(self._species.evolves_to),
            "evolutions": [SPECIES_BY_ID[eid].name for eid in self._species.evolves_to if eid in SPECIES_BY_ID],
        }

    # ── Sprite Loading ───────────────────────────────────────────────────────
    def _reload_sprites(self) -> None:
        self._frames = load_sprite_frames(self._pokemon_id, style=self._style, shiny=self._shiny)
        self._frame_idx = 0
        self._frame_timer_ms = 0.0

    def _sprite_display_size(self) -> tuple[float, float]:
        if not self._frames:
            return (96.0, 96.0)
        pm = self._frames[self._frame_idx].normal
        return (pm.width() * self._scale, pm.height() * self._scale)

    # ── Win32 Teams-Exclusion Z-Order Enforcement ────────────────────────────
    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._last_z_mode = ""
        QTimer.singleShot(40, lambda: self._enforce_teams_zorder(force=True))

    def _enforce_teams_zorder(self, force: bool = False) -> None:
        if not self.isVisible() or platform.system() != "Windows":
            return
        try:
            pet_hwnd = int(self.winId())
        except Exception:
            return

        # Use the sprite + speech region for overlap detection so invisible outer margins
        # don't falsely trigger Teams occlusion when walking beside a Teams window.
        g = self.geometry()
        dpr = self.devicePixelRatioF() or 1.0
        sx = int(round((g.left() + self.CANVAS_W * 0.25) * dpr))
        sy = int(round((g.top() + self.CANVAS_H * 0.35) * dpr))
        ex = int(round((g.left() + self.CANVAS_W * 0.75) * dpr))
        ey = int(round((g.bottom()) * dpr))
        mode, anchor = compute_zorder_action_windows(pet_hwnd, (sx, sy, ex, ey))

        if force or mode != self._last_z_mode or anchor != self._last_z_anchor or mode == "behind":
            apply_zorder_windows(pet_hwnd, mode, anchor)
            self._last_z_mode = mode
            self._last_z_anchor = anchor

    # ── Particles ────────────────────────────────────────────────────────────
    def _spawn_particles(self, kind: str, count: int, color: QColor) -> None:
        _, disp_h = self._sprite_display_size()
        base_x = self.CANVAS_W / 2.0
        base_y = self.CANVAS_H - self.GROUND_PAD - disp_h * 0.55
        for _ in range(count):
            angle = self._rng.uniform(-math.pi, 0.0)
            speed = self._rng.uniform(28.0, 82.0)
            life = self._rng.uniform(0.75, 1.45)
            self._particles.append(Particle(
                x=base_x + self._rng.uniform(-28.0, 28.0),
                y=base_y + self._rng.uniform(-16.0, 16.0),
                vx=math.cos(angle) * speed,
                vy=math.sin(angle) * speed - 18.0,
                life=life,
                max_life=life,
                size=self._rng.uniform(8.0, 14.0),
                color=QColor(color),
                kind=kind,
                phase=self._rng.uniform(0.0, math.tau),
            ))

    # ── Animation & Multi-Monitor Walking Loop ───────────────────────────────
    def _on_tick(self) -> None:
        if not self.isVisible():
            return

        now = time.monotonic()
        dt = now - self._last_tick_ts
        self._last_tick_ts = now
        if dt <= 0.0 or dt > 0.25:
            dt = 0.033
        self._anim_clock += dt

        sleeping = self._assistant_state in ("SLEEPING", "MUTED")
        speaking = self._assistant_state == "SPEAKING"
        thinking = self._assistant_state == "THINKING"

        # Advance GIF frame (slightly faster wingbeats while soaring!)
        if len(self._frames) > 1:
            speed = 0.35 if sleeping else (1.35 if (self._dragging or speaking or self._is_flying) else 1.0)
            self._frame_timer_ms += dt * 1000.0 * speed
            cur_delay = self._frames[self._frame_idx].delay_ms
            if self._frame_timer_ms >= cur_delay:
                self._frame_timer_ms -= cur_delay
                self._frame_idx = (self._frame_idx + 1) % len(self._frames)

        # Squash recovery
        self._squash += (1.0 - self._squash) * min(1.0, dt * 10.0)

        # Hop physics
        if self._hop_y < 0.0 or self._hop_vy < 0.0:
            self._hop_vy += 26.0 * dt
            self._hop_y += self._hop_vy * dt * 9.6
            if self._hop_y >= 0.0:
                self._hop_y = 0.0
                self._hop_vy = 0.0
                self._squash = 0.86

        if self._evolve_flash > 0.0:
            self._evolve_flash = max(0.0, self._evolve_flash - dt)

        if self._speech_timer > 0.0:
            self._speech_timer -= dt
            if self._speech_timer <= 0.0:
                self._speech_text = ""

        # Periodic Zzz when sleeping/muted
        if sleeping:
            self._zzz_cd -= dt
            if self._zzz_cd <= 0.0:
                self._zzz_cd = 1.45
                _, disp_h = self._sprite_display_size()
                self._particles.append(Particle(
                    x=self.CANVAS_W / 2.0 + 18.0,
                    y=self.CANVAS_H - self.GROUND_PAD - disp_h - 4.0,
                    vx=10.0, vy=-22.0, life=1.8, max_life=1.8, size=11.0,
                    color=QColor(165, 195, 255), kind="zzz",
                ))

        # Subtle purple thinking sparks
        if thinking:
            self._think_spark_cd -= dt
            if self._think_spark_cd <= 0.0:
                self._think_spark_cd = 0.55
                self._spawn_particles("star", 1, QColor("#b975ff"))

        # Gravity, 2D free flight, and autonomous roaming across 1 or all 3 screens
        if not self._dragging:
            rects = self._all_work_rects()
            cur_rect = self._screen_rect_for_point(
                self._pos_x + self.CANVAS_W / 2.0,
                self._pos_y + self.CANVAS_H / 2.0,
            )
            ground_y = float(cur_rect.bottom() - self.CANVAS_H + self.GROUND_PAD)

            if self._behavior == "pinned":
                self._is_flying = False
                self._flight_angle = 0.0
                min_x = float(cur_rect.left() + 50 - self.CANVAS_W // 2)
                max_x = float(cur_rect.right() - 50 - self.CANVAS_W // 2)
                self._pos_x = max(min_x, min(max_x, self._pos_x))
                self._pos_y = max(float(cur_rect.top() - 80), min(ground_y, self._pos_y))
            elif self._is_flying and self._can_fly_now() and self._behavior in ("roam_all", "roam"):
                if sleeping:
                    # Gently descend to nap when muted/sleeping
                    self._land_flight(announce=False, manual=False)
                else:
                    self._update_flying(dt, cur_rect, rects)
            else:
                self._flight_angle += (0.0 - self._flight_angle) * min(1.0, dt * 8.0)
                active_floor_y = self._perch_y if self._perch_y is not None else ground_y

                if self._pos_y < active_floor_y - 1.5:
                    self._vel_y += 1100.0 * dt
                    self._pos_y += self._vel_y * dt
                    if self._pos_y >= active_floor_y:
                        self._pos_y = active_floor_y
                        self._vel_y = 0.0
                        self._squash = 0.80
                else:
                    if abs(self._pos_y - active_floor_y) > 2.0:
                        self._pos_y += (active_floor_y - self._pos_y) * min(1.0, dt * 12.0)
                    else:
                        self._pos_y = active_floor_y
                    self._vel_y = 0.0
                    self._update_walking(dt, cur_rect, rects, sleeping, ground_y)

                    # Flying Pokémon periodically take off again after resting on the ground!
                    if (not sleeping and self._can_fly_now() and not self._force_landed
                            and self._behavior in ("roam_all", "roam")):
                        self._flight_rest_timer -= dt
                        if self._flight_rest_timer <= 0.0:
                            self._start_flight(announce=False)

            self.move(int(round(self._pos_x)), int(round(self._pos_y)))

        # Update particles
        alive: list[Particle] = []
        for p in self._particles:
            p.life -= dt
            if p.life <= 0.0:
                continue
            p.x += p.vx * dt
            p.y += p.vy * dt
            if p.kind in ("bubble", "leaf", "zzz"):
                p.x += math.sin((p.max_life - p.life) * 5.0 + p.phase) * 14.0 * dt
            elif p.kind == "wind":
                p.vx *= max(0.85, 1.0 - 1.4 * dt)
            alive.append(p)
        self._particles = alive

        self.update()

    def _update_flying(self, dt: float, cur_rect: QRect, all_rects: list[QRect]) -> None:
        """Smooth 2D aerial roaming across the entire height and width of the screen(s)."""
        # Slow down smoothly while speaking so the speech bubble stays comfortable to read
        speed_mult = 0.42 if self._speech_text else 1.0

        if self._flight_hover_timer > 0.0:
            self._flight_hover_timer -= dt
            # Gentle aerodynamic hover drift & level wings
            self._vel_x *= max(0.0, 1.0 - 4.5 * dt)
            self._vel_y *= max(0.0, 1.0 - 4.5 * dt)
            self._pos_x += self._vel_x * dt
            self._pos_y += (self._vel_y + math.sin(self._anim_clock * 4.2) * 14.0) * dt
            self._flight_angle += (0.0 - self._flight_angle) * min(1.0, dt * 6.0)
            if self._flight_hover_timer <= 0.0:
                # 12% chance to land briefly on the ground for variety; 88% pick a new sky point!
                if self._rng.randint(0, 99) < 12 and not self._speech_text:
                    self._land_flight(announce=False, manual=False)
                    return
                self._pick_flight_target()
        else:
            dx = self._flight_target_x - self._pos_x
            dy = self._flight_target_y - self._pos_y
            dist = math.hypot(dx, dy)

            if dist < 24.0:
                self._flight_hover_timer = self._rng.uniform(1.4, 3.8)
            else:
                cruise = (128.0 if self._active_flight_style() == "wing" else 102.0) * speed_mult
                desired_vx = (dx / dist) * cruise
                desired_vy = (dy / dist) * cruise + math.sin(self._anim_clock * 6.8) * 26.0
                steer = min(1.0, dt * 3.4)
                self._vel_x += (desired_vx - self._vel_x) * steer
                self._vel_y += (desired_vy - self._vel_y) * steer
                self._pos_x += self._vel_x * dt
                self._pos_y += self._vel_y * dt

                if abs(self._vel_x) > 10.0:
                    self._facing_right = self._vel_x > 0.0

                # Natural flight banking / pitch tilt (-16° to +16°)
                pitch = math.degrees(math.atan2(self._vel_y, max(45.0, abs(self._vel_x))))
                bank = max(-16.0, min(16.0, pitch * 0.45))
                target_angle = bank if self._facing_right else -bank
                self._flight_angle += (target_angle - self._flight_angle) * min(1.0, dt * 6.5)

        # Keep comfortably inside desktop sky bounds
        if self._behavior == "roam":
            min_x = float(cur_rect.left() + 45 - self.CANVAS_W // 2)
            max_x = float(cur_rect.right() - 45 - self.CANVAS_W // 2)
        else:
            min_x = float(all_rects[0].left() + 45 - self.CANVAS_W // 2)
            max_x = float(all_rects[-1].right() - 45 - self.CANVAS_W // 2)
        new_rect = self._screen_rect_for_point(
            self._pos_x + self.CANVAS_W / 2.0,
            self._pos_y + self.CANVAS_H / 2.0,
        )
        min_y = float(new_rect.top() - 80)
        max_y = float(new_rect.bottom() - self.CANVAS_H + self.GROUND_PAD)
        self._pos_x = max(min_x, min(max_x, self._pos_x))
        self._pos_y = max(min_y, min(max_y, self._pos_y))

        # Emit aerodynamic wind-stream / levitation trail particles while moving
        self._flight_trail_cd -= dt
        spd = math.hypot(self._vel_x, self._vel_y)
        if self._flight_trail_cd <= 0.0 and spd > 22.0:
            self._flight_trail_cd = 0.14 if self._active_flight_style() == "wing" else 0.20
            _, disp_h = self._sprite_display_size()
            cx = self.CANVAS_W / 2.0 + (-26.0 if self._facing_right else 26.0)
            cy = self.CANVAS_H - self.GROUND_PAD - disp_h * 0.50 + self._rng.uniform(-16.0, 16.0)
            tail_vx = (-58.0 if self._facing_right else 58.0) + self._rng.uniform(-14.0, 14.0)
            if self._active_flight_style() == "wing":
                self._particles.append(Particle(
                    x=cx, y=cy, vx=tail_vx, vy=self._rng.uniform(-10.0, 10.0),
                    life=0.48, max_life=0.48, size=self._rng.uniform(14.0, 24.0),
                    color=QColor(225, 242, 255), kind="wind",
                ))
                if self._rng.randint(0, 2) == 0:
                    self._particles.append(Particle(
                        x=cx, y=cy, vx=tail_vx * 0.6, vy=self._rng.uniform(-12.0, 12.0),
                        life=0.55, max_life=0.55, size=self._rng.uniform(6.0, 9.0),
                        color=QColor(self._species.accent), kind=self._species.particle,
                    ))
            else:
                self._particles.append(Particle(
                    x=cx, y=cy + 10.0, vx=tail_vx * 0.45, vy=self._rng.uniform(-16.0, 8.0),
                    life=0.62, max_life=0.62, size=self._rng.uniform(6.0, 10.0),
                    color=QColor(self._species.accent), kind="star" if self._species.particle != "ghost" else "ghost",
                ))

    def _try_jump_to_window_ledge(self, cur_rect: QRect) -> bool:
        """Let ground Pokémon playfully hop onto the top edge of a visible non-Teams window."""
        if platform.system() != "Windows":
            return False
        try:
            from actions.screen_processor import list_visible_windows
            pet_hwnd = int(self.winId())
            wins = list_visible_windows()
            candidates = []
            for w in wins:
                if w["hwnd"] == pet_hwnd:
                    continue
                if "microsoft teams" in (w["title"] or "").lower():
                    continue
                # Must have enough top space for the Pokémon + speech bubble and wide enough to walk on
                if w["width"] < 340 or w["top"] < cur_rect.top() + 90 or w["top"] > cur_rect.bottom() - 140:
                    continue
                # Check window is on the current screen (or any screen in roam_all)
                if self._behavior == "roam":
                    if not cur_rect.contains(w["left"] + w["width"] // 2, w["top"] + 10):
                        continue
                candidates.append(w)
            if not candidates:
                return False
            chosen = self._rng.choice(candidates)
            ledge_y = float(chosen["top"] - self.CANVAS_H + self.GROUND_PAD + 4)
            min_x = float(chosen["left"] + 55 - self.CANVAS_W // 2)
            max_x = float(chosen["left"] + chosen["width"] - 55 - self.CANVAS_W // 2)
            if max_x <= min_x:
                return False
            self._perch_y = ledge_y
            self._perch_min_x = min_x
            self._perch_max_x = max_x
            self._perch_timer = self._rng.uniform(7.0, 15.0)
            self._pos_x = self._rng.uniform(min_x, max_x)
            self._pos_y = ledge_y - 36.0  # cute drop-in hop onto the window bar!
            self._vel_y = -60.0
            self._hop_vy = -5.0
            self._spawn_particles("star", 4, QColor(self._species.accent))
            return True
        except Exception:
            return False

    def _update_walking(self, dt: float, cur_rect: QRect, all_rects: list[QRect], sleeping: bool, ground_y: float) -> None:
        if sleeping:
            self._walk_dir = 0
            return

        if self._perch_y is not None:
            self._perch_timer -= dt
            min_x, max_x = self._perch_min_x, self._perch_max_x
            speed = 58.0
            if self._perch_timer <= 0.0:
                # Hop back down to the taskbar floor
                self._perch_y = None
                self._vel_y = -180.0
                self._hop_vy = -5.5
                return
        elif self._behavior == "roam_all":
            min_x = float(all_rects[0].left() + 55 - self.CANVAS_W // 2)
            max_x = float(all_rects[-1].right() - 55 - self.CANVAS_W // 2)
            speed = 115.0 if self._walk_sprint else 72.0
        elif self._behavior == "roam":
            min_x = float(cur_rect.left() + 55 - self.CANVAS_W // 2)
            max_x = float(cur_rect.right() - 55 - self.CANVAS_W // 2)
            speed = 98.0 if self._walk_sprint else 58.0
        else:  # corner
            s_min = float(cur_rect.left() + 55 - self.CANVAS_W // 2)
            s_max = float(cur_rect.right() - 55 - self.CANVAS_W // 2)
            min_x = max(s_min, self._corner_anchor_x - 50.0)
            max_x = min(s_max, self._corner_anchor_x + 30.0)
            speed = 32.0

        # Slow down gently when talking so speech bubble stays easy to read!
        if self._speech_text:
            speed *= 0.45

        if self._walk_timer > 0.0:
            self._walk_timer -= dt
            self._pos_x += self._walk_dir * speed * dt
            if self._pos_x <= min_x:
                self._pos_x = min_x
                self._walk_dir = 1
                self._facing_right = True
            elif self._pos_x >= max_x:
                self._pos_x = max_x
                self._walk_dir = -1
                self._facing_right = False
            if self._walk_timer <= 0.0:
                self._walk_dir = 0
                self._walk_sprint = False
                self._idle_timer = self._rng.uniform(1.8, 4.8)
        else:
            self._idle_timer -= dt
            if self._idle_timer <= 0.0:
                roll = self._rng.randint(0, 99)
                if roll < 58:
                    self._walk_dir = -1 if self._rng.randint(0, 1) == 0 else 1
                    self._facing_right = self._walk_dir > 0
                    self._walk_sprint = (self._behavior in ("roam_all", "roam") and self._rng.randint(0, 3) == 0)
                    self._walk_timer = (
                        self._rng.uniform(1.2, 2.2)
                        if self._behavior == "corner"
                        else self._rng.uniform(2.8, 7.2)
                    )
                elif roll < 72 and self._perch_y is None and self._behavior in ("roam_all", "roam") and not self._speech_text:
                    # Playfully hop onto an open non-Teams window titlebar!
                    if not self._try_jump_to_window_ledge(cur_rect):
                        self._hop_vy = -5.0
                    self._idle_timer = self._rng.uniform(1.5, 3.0)
                elif roll < 86:
                    self._facing_right = not self._facing_right
                    self._idle_timer = self._rng.uniform(1.8, 3.6)
                else:
                    self._hop_vy = -5.2
                    self._idle_timer = self._rng.uniform(2.0, 4.0)

    # ── Mouse Events & Context Menu ──────────────────────────────────────────
    def enterEvent(self, event) -> None:
        self._hovering = True
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovering = False
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.RightButton:
            self._show_context_menu(QCursor.pos())
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._drag_moved = False
            self._drag_start_mouse = QCursor.pos()
            self._drag_start_pos = self.pos()
            self._vel_y = 0.0
            self._walk_dir = 0

    def mouseMoveEvent(self, event) -> None:
        if not self._dragging:
            return
        cur = QCursor.pos()
        dx = cur.x() - self._drag_start_mouse.x()
        dy = cur.y() - self._drag_start_mouse.y()
        if abs(dx) > 5 or abs(dy) > 5:
            if not self._drag_moved:
                self._drag_moved = True
                self.show_speech("Opa! Me levando pra passear, Senhor?", 2.2)
            self._pos_x = float(self._drag_start_pos.x() + dx)
            self._pos_y = float(self._drag_start_pos.y() + dy)
            if dx > 2:
                self._facing_right = True
            elif dx < -2:
                self._facing_right = False
            self.move(int(round(self._pos_x)), int(round(self._pos_y)))

    def mouseReleaseEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton or not self._dragging:
            return
        self._dragging = False
        if not self._drag_moved:
            now = time.monotonic()
            if (now - self._last_click_ts) <= 0.34:
                self._last_click_ts = 0.0
                self.do_special_move()
            else:
                self._last_click_ts = now
                self.do_pet()
        else:
            self._perch_y = None
            if self._can_fly_now() and self._behavior in ("roam_all", "roam"):
                # Keep flying right from where the user released it in mid-air!
                self._is_flying = True
                self._force_landed = False
                self._vel_x = 0.0
                self._vel_y = 0.0
                self._flight_hover_timer = 1.2
            elif self._behavior == "corner":
                cur_r = self._screen_rect_for_point(
                    self._pos_x + self.CANVAS_W / 2.0,
                    self._pos_y + self.CANVAS_H / 2.0,
                )
                min_x = float(cur_r.left() + 55 - self.CANVAS_W // 2)
                max_x = float(cur_r.right() - 55 - self.CANVAS_W // 2)
                self._corner_anchor_x = max(min_x, min(max_x, self._pos_x))

    def _show_context_menu(self, global_pos: QPoint) -> None:
        menu = QMenu(self)
        menu.setStyleSheet(
            "QMenu { background: #140f24; color: #f0e6ff; border: 1px solid #8a2be2; padding: 6px; }"
            "QMenu::item { padding: 5px 18px; border-radius: 4px; }"
            "QMenu::item:selected { background: #8a2be2; color: #ffffff; }"
            "QMenu::separator { height: 1px; background: #362259; margin: 4px 8px; }"
        )

        hdr = QAction(f"FRIDAY · {self._species.name}" + (" ✨" if self._shiny else ""), menu)
        hdr.setEnabled(False)
        menu.addAction(hdr)
        menu.addSeparator()

        act_hud = menu.addAction("🪟  Abrir / Focar painel da FRIDAY")
        act_hud.triggered.connect(self._trigger_toggle_main)

        act_pet = menu.addAction("♥  Fazer carinho")
        act_pet.triggered.connect(self.do_pet)

        act_sp = menu.addAction(f"⚡  Golpe especial ({self._species.move_name})")
        act_sp.triggered.connect(self.do_special_move)

        if self._is_flying:
            act_fly = menu.addAction("⬇️  Pousar no chão")
            act_fly.triggered.connect(lambda: self.land())
        else:
            act_fly = menu.addAction("🪽  Decolar e voar pela tela toda")
            act_fly.triggered.connect(lambda: self.takeoff())

        if self._species.evolves_to:
            if len(self._species.evolves_to) == 1:
                target_sp = SPECIES_BY_ID[self._species.evolves_to[0]]
                act_ev = menu.addAction(f"✨  Evoluir para {target_sp.name}")
                act_ev.triggered.connect(lambda _=False, eid=target_sp.id: self.evolve_pokemon(eid))
            else:
                evo_menu = menu.addMenu("✨  Evoluir para...")
                for eid in self._species.evolves_to:
                    tsp = SPECIES_BY_ID[eid]
                    a = evo_menu.addAction(tsp.name)
                    a.triggered.connect(lambda _=False, target_id=eid: self.evolve_pokemon(target_id))

        menu.addSeparator()

        # Trocar Pokémon (agrupado por família, com 🪽 para voadores naturais)
        poke_menu = menu.addMenu("🎮  Trocar Pokémon (56)")
        families: dict[str, list[PokemonSpecies]] = {}
        for sp in SPECIES_CATALOG:
            families.setdefault(sp.family, []).append(sp)
        for fam, members in families.items():
            sub = poke_menu.addMenu(fam)
            for sp in members:
                label = f"{sp.name} 🪽" if sp.can_fly else sp.name
                a = sub.addAction(label)
                a.setCheckable(True)
                a.setChecked(sp.id == self._pokemon_id)
                a.triggered.connect(lambda _=False, sid=sp.id: self.select_pokemon(sid, announce=True))

        # Voo livre para qualquer Pokémon
        act_free_fly = menu.addAction("☁️  Voo livre (qualquer Pokémon voar)")
        act_free_fly.setCheckable(True)
        act_free_fly.setChecked(self._free_flight)
        act_free_fly.triggered.connect(lambda checked: self.set_free_flight(checked))

        # Shiny
        act_shiny = menu.addAction("✨  Modo Shiny")
        act_shiny.setCheckable(True)
        act_shiny.setChecked(self._shiny)
        act_shiny.triggered.connect(lambda checked: self.set_shiny(checked))

        # Estilos de Sprite
        style_menu = menu.addMenu("🎨  Estilo do Sprite")
        for key, lbl in STYLE_LABELS.items():
            a = style_menu.addAction(lbl)
            a.setCheckable(True)
            a.setChecked(key == self._style)
            a.triggered.connect(lambda _=False, sk=key: self.set_style(sk))

        # Comportamento
        beh_menu = menu.addMenu("🐾  Movimento na Tela")
        for key, lbl in BEHAVIOR_LABELS.items():
            a = beh_menu.addAction(lbl)
            a.setCheckable(True)
            a.setChecked(key == self._behavior)
            a.triggered.connect(lambda _=False, bk=key: self.set_behavior(bk))

        # Tamanho
        size_menu = menu.addMenu("🔍  Tamanho")
        for val, lbl in ((1.5, "Pequeno (1.5x)"), (2.0, "Médio (2.0x)"), (2.5, "Grande (2.5x)"), (3.0, "Gigante (3.0x)")):
            a = size_menu.addAction(lbl)
            a.setCheckable(True)
            a.setChecked(abs(self._scale - val) < 0.1)
            a.triggered.connect(lambda _=False, sv=val: self.set_scale(sv))

        menu.addSeparator()
        act_hide = menu.addAction("👁  Ocultar Pokémon")
        act_hide.triggered.connect(lambda: self.set_pet_visible(False))

        menu.exec(global_pos)

    def _trigger_toggle_main(self) -> None:
        if self._on_toggle_main:
            self._on_toggle_main()
        self.toggle_main_window_requested.emit()

    # ── Custom Translucent Painting ──────────────────────────────────────────
    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        if not self._frames:
            return

        sf = self._frames[self._frame_idx]
        pm = sf.flipped if self._facing_right else sf.normal
        draw_w = pm.width() * self._scale
        draw_h = pm.height() * self._scale

        sleeping = self._assistant_state in ("SLEEPING", "MUTED")
        speaking = self._assistant_state == "SPEAKING"
        thinking = self._assistant_state == "THINKING"

        live_squash = self._squash
        live_bob = 0.0
        flying = self._is_flying and not sleeping and not self._dragging
        fstyle = self._active_flight_style()

        if flying:
            # Aerodynamic wingbeat / levitation wave animation!
            beat_freq = 9.2 if fstyle == "wing" else 4.8
            beat = math.sin(self._anim_clock * beat_freq)
            live_bob = beat * (10.5 if fstyle == "wing" else 8.0) - 8.0
            live_squash *= 1.0 + beat * (0.065 if fstyle == "wing" else 0.032)
        elif len(self._frames) == 1:
            if sleeping:
                live_squash *= 0.94 + math.sin(self._anim_clock * 2.0) * 0.025
            elif self._walk_dir != 0:
                live_bob = -abs(math.sin(self._anim_clock * (12.0 if self._walk_sprint else 9.5))) * (9.0 if self._walk_sprint else 7.0)
                live_squash *= 1.0 + math.sin(self._anim_clock * 9.5) * 0.035
            elif not self._dragging:
                live_squash *= 1.0 + math.sin(self._anim_clock * 3.0) * 0.022
        elif self._walk_dir != 0:
            live_bob = -abs(math.sin(self._anim_clock * (11.5 if self._walk_sprint else 8.5))) * (6.0 if self._walk_sprint else 4.0)

        if speaking:
            live_bob -= min(6.0, self._audio_level * 10.0)

        scaled_h = draw_h * live_squash
        scaled_w = draw_w * (2.0 - live_squash)
        sprite_x = (self.CANVAS_W - scaled_w) / 2.0
        ground_y = self.CANVAS_H - self.GROUND_PAD
        sprite_y = ground_y - scaled_h + self._hop_y + live_bob
        sprite_cx = sprite_x + scaled_w / 2.0
        sprite_cy = sprite_y + scaled_h / 2.0

        # Altitude-aware ground shadow & FRIDAY royal-purple voice aura
        if not self._dragging:
            cur_rect = self._screen_rect_for_point(
                self._pos_x + self.CANVAS_W / 2.0,
                self._pos_y + self.CANVAS_H / 2.0,
            )
            floor_y = float(cur_rect.bottom() - self.CANVAS_H + self.GROUND_PAD)
            altitude = max(0.0, floor_y - self._pos_y) if flying else 0.0
            alt_fade = max(0.10, 1.0 - altitude / 240.0)

            shadow_f = max(0.35, min(1.0, (1.0 + self._hop_y / 60.0) * alt_fade))
            sh_w = max(24.0, draw_w * 0.65 * shadow_f)
            sh_h = max(6.0, 11.0 * shadow_f)
            sh_x = (self.CANVAS_W - sh_w) / 2.0
            sh_y = ground_y - sh_h * 0.55

            if speaking or thinking:
                pulse = 1.0 + (0.28 * self._audio_level if speaking else 0.12 * math.sin(self._anim_clock * 6.0))
                aura_w = max(46.0, draw_w * 0.95) * pulse
                aura_h = (max(46.0, draw_h * 0.55) if flying else sh_h * 1.9) * pulse
                aura_alpha = int(115 + 85 * self._audio_level) if speaking else 100
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(138, 43, 226, aura_alpha))
                ay = (sprite_cy + scaled_h * 0.20 - aura_h * 0.5) if flying else (ground_y - aura_h * 0.55)
                p.drawEllipse(QRectF((self.CANVAS_W - aura_w) / 2.0, ay, aura_w, aura_h))

            if not flying or alt_fade > 0.18:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(15, 18, 32, int(80 * shadow_f * alt_fade)))
                p.drawEllipse(QRectF(sh_x, sh_y, sh_w, sh_h))

        # Flying visual animation layer (behind sprite): wind-beat arcs or levitation rings!
        if flying:
            acc = QColor(self._species.accent)
            if fstyle == "wing":
                # Animated aerodynamic wingbeat gust arcs flapping on each side
                flap = math.sin(self._anim_clock * 9.2)
                wing_span = max(30.0, scaled_w * 0.56)
                wing_h = max(14.0, scaled_h * 0.30)
                gust_alpha = int(75 + 65 * abs(flap))
                pen_outer = QPen(QColor(220, 242, 255, gust_alpha), 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
                pen_inner = QPen(QColor(acc.red(), acc.green(), acc.blue(), int(gust_alpha * 0.85)), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
                p.setBrush(Qt.BrushStyle.NoBrush)
                for side in (-1.0, 1.0):
                    wx = sprite_cx + side * (scaled_w * 0.44)
                    wy = sprite_cy - scaled_h * 0.04 + flap * 10.0
                    arc_rect = QRectF(wx - wing_span * 0.5, wy - wing_h * 0.5, wing_span, wing_h)
                    p.setPen(pen_outer)
                    p.drawArc(arc_rect, int((20 if side > 0 else 110) * 16), int(55 * 16))
                    p.setPen(pen_inner)
                    inner_rect = arc_rect.adjusted(6, 4, -6, -4)
                    p.drawArc(inner_rect, int((25 if side > 0 else 115) * 16), int(45 * 16))
            else:
                # Glowing concentric psychic / levitation rings beneath floating Pokémon
                ring_y = sprite_y + scaled_h + 4.0
                for idx_r in range(2):
                    phase = (self._anim_clock * 1.4 + idx_r * 0.5) % 1.0
                    rw = scaled_w * (0.45 + 0.55 * phase)
                    rh = max(7.0, 14.0 * (0.5 + 0.5 * phase))
                    ra = int((1.0 - phase) * 145)
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.setPen(QPen(QColor(acc.red(), acc.green(), acc.blue(), ra), 2.0))
                    p.drawEllipse(QRectF(sprite_cx - rw / 2.0, ring_y - rh / 2.0 + phase * 10.0, rw, rh))

        # Evolution golden aura
        if self._evolve_flash > 0.0:
            frac = min(1.0, self._evolve_flash / 1.3)
            pulse = 1.0 + math.sin(self._anim_clock * 22.0) * 0.14
            r = max(scaled_w, scaled_h) * 0.7 * pulse
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 220, 80, int(150 * frac)))
            p.drawEllipse(QPointF(sprite_cx, sprite_cy), r, r)
            p.setBrush(QColor(255, 255, 235, int(190 * frac)))
            p.drawEllipse(QPointF(sprite_cx, sprite_cy), r * 0.6, r * 0.6)

        # Crisp pixel-art sprite draw with smooth flight banking tilt!
        p.save()
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, abs(self._flight_angle) > 1.5)
        if sleeping:
            p.setOpacity(0.84)
        if abs(self._flight_angle) > 0.3:
            p.translate(sprite_cx, sprite_cy)
            p.rotate(self._flight_angle)
            target_rect = QRect(int(round(-scaled_w / 2.0)), int(round(-scaled_h / 2.0)), int(round(scaled_w)), int(round(scaled_h)))
        else:
            target_rect = QRect(int(round(sprite_x)), int(round(sprite_y)), int(round(scaled_w)), int(round(scaled_h)))
        p.drawPixmap(target_rect, pm)
        p.restore()

        # Particles
        self._paint_particles(p)

        # Speech bubble / Thinking bubble / Hover pill
        top_anchor = min(sprite_y - 10.0, ground_y - draw_h - 10.0)
        if self._speech_text:
            self._paint_speech_bubble(p, self._speech_text, self.CANVAS_W / 2.0, top_anchor)
        elif thinking:
            dots = "." * (1 + int(self._anim_clock * 3.0) % 3)
            self._paint_mini_tag(p, f"FRIDAY pensando{dots}", self.CANVAS_W / 2.0, top_anchor, accent=True)
        elif self._hovering and not self._dragging:
            passive = self._assistant_state == "PASSIVE"
            st_tag = (
                " (Zzz)" if sleeping
                else (" · Voando 🪽" if flying
                      else (" · Falando" if speaking
                            else (" · Ouvindo (diga 'Friday')" if passive else " · Conversa ativa")))
            )
            self._paint_mini_tag(p, f"FRIDAY · {self._species.name}{st_tag}", self.CANVAS_W / 2.0, top_anchor)

    def _paint_particles(self, p: QPainter) -> None:
        for pt in self._particles:
            frac = max(0.0, min(1.0, pt.life / pt.max_life))
            alpha = int(frac * 240)
            if alpha <= 5:
                continue
            col = QColor(pt.color)
            col.setAlpha(alpha)
            s = pt.size

            if pt.kind == "heart":
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(col)
                r = s * 0.28
                path = QPainterPath()
                path.moveTo(pt.x, pt.y + 2.0 * r)
                path.cubicTo(pt.x - 2.6 * r, pt.y + 0.4 * r, pt.x - 2.2 * r, pt.y - 1.6 * r, pt.x, pt.y - 0.3 * r)
                path.cubicTo(pt.x + 2.2 * r, pt.y - 1.6 * r, pt.x + 2.6 * r, pt.y + 0.4 * r, pt.x, pt.y + 2.0 * r)
                p.drawPath(path)
            elif pt.kind == "spark":
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(col)
                poly = QPolygonF([
                    QPointF(pt.x + s * 0.1, pt.y - s * 0.6),
                    QPointF(pt.x - s * 0.35, pt.y + s * 0.05),
                    QPointF(pt.x + s * 0.02, pt.y + s * 0.05),
                    QPointF(pt.x - s * 0.15, pt.y + s * 0.65),
                    QPointF(pt.x + s * 0.38, pt.y - s * 0.08),
                    QPointF(pt.x + s * 0.02, pt.y - s * 0.08),
                ])
                p.drawPolygon(poly)
            elif pt.kind == "star":
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(col)
                pts = []
                ang = -math.pi / 2.0
                for i in range(10):
                    rad = s * 0.65 if i % 2 == 0 else s * 0.28
                    pts.append(QPointF(pt.x + math.cos(ang) * rad, pt.y + math.sin(ang) * rad))
                    ang += math.pi / 5.0
                p.drawPolygon(QPolygonF(pts))
            elif pt.kind == "bubble":
                fill = QColor(120, 215, 255, alpha // 3)
                p.setBrush(fill)
                p.setPen(QPen(QColor(160, 235, 255, alpha), 1.5))
                p.drawEllipse(QPointF(pt.x, pt.y), s * 0.5, s * 0.5)
            elif pt.kind == "flame":
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(255, 110, 30, alpha))
                p.drawEllipse(QRectF(pt.x - s * 0.5, pt.y - s * 0.6, s, s * 1.2))
                p.setBrush(QColor(255, 225, 80, alpha))
                p.drawEllipse(QRectF(pt.x - s * 0.25, pt.y - s * 0.2, s * 0.5, s * 0.6))
            elif pt.kind == "leaf":
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(85, 205, 95, alpha))
                p.drawEllipse(QRectF(pt.x - s * 0.6, pt.y - s * 0.35, s * 1.2, s * 0.7))
            elif pt.kind == "note":
                p.setPen(col)
                p.setFont(QFont("Segoe UI Symbol", int(s + 2), QFont.Weight.Bold))
                p.drawText(QPointF(pt.x - s * 0.4, pt.y + s * 0.4), "♪")
            elif pt.kind == "wind":
                p.setPen(QPen(col, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.drawLine(QPointF(pt.x - s * 0.55, pt.y), QPointF(pt.x + s * 0.55, pt.y))
            elif pt.kind == "zzz":
                p.setPen(col)
                p.setFont(QFont("Segoe UI", int(s), QFont.Weight.Bold))
                p.drawText(QPointF(pt.x, pt.y), "Z")
            else:  # ghost / default orb
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(155, 85, 235, alpha))
                p.drawEllipse(QPointF(pt.x, pt.y), s * 0.5, s * 0.5)
                p.setBrush(QColor(235, 190, 255, alpha))
                p.drawEllipse(QPointF(pt.x, pt.y), s * 0.22, s * 0.22)

    def _paint_speech_bubble(self, p: QPainter, text: str, cx: float, bottom_y: float) -> None:
        font = QFont("Segoe UI", 9, QFont.Weight.DemiBold)
        p.setFont(font)
        fm = QFontMetrics(font)
        max_text_w = self.CANVAS_W - 44
        bound = fm.boundingRect(QRect(0, 0, max_text_w, 170), Qt.TextFlag.TextWordWrap, text)
        pad_x, pad_y = 14.0, 9.0
        w = min(float(self.CANVAS_W - 16), float(bound.width()) + pad_x * 2.0)
        h = min(175.0, float(bound.height()) + pad_y * 2.0)
        x = max(8.0, min(self.CANVAS_W - w - 8.0, cx - w / 2.0))
        y = max(6.0, bottom_y - h - 10.0)

        # Shadow
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(10, 8, 22, 110))
        p.drawRoundedRect(QRectF(x + 2, y + 3, w, h), 12.0, 12.0)

        # Bubble body (sleek FRIDAY translucent dark violet with bright royal-purple rim)
        p.setBrush(QColor(18, 12, 34, 238))
        p.setPen(QPen(QColor(162, 86, 255, 235), 1.8))
        p.drawRoundedRect(QRectF(x, y, w, h), 12.0, 12.0)

        # Pointer triangle
        tip_x = max(x + 16.0, min(x + w - 16.0, cx))
        tri = QPolygonF([
            QPointF(tip_x - 6.0, y + h - 1.0),
            QPointF(tip_x + 6.0, y + h - 1.0),
            QPointF(tip_x, y + h + 7.0),
        ])
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(18, 12, 34, 238))
        p.drawPolygon(tri)
        p.setPen(QPen(QColor(162, 86, 255, 235), 1.6))
        p.drawLine(tri[0], tri[2])
        p.drawLine(tri[1], tri[2])

        # Text
        p.setPen(QColor(246, 240, 255))
        p.drawText(
            QRectF(x + pad_x * 0.7, y + pad_y * 0.6, w - pad_x * 1.4, h - pad_y * 1.2),
            Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
            text,
        )

    def _paint_mini_tag(self, p: QPainter, text: str, cx: float, bottom_y: float, accent: bool = False) -> None:
        font = QFont("Segoe UI", 8, QFont.Weight.Bold)
        p.setFont(font)
        fm = QFontMetrics(font)
        w = float(fm.horizontalAdvance(text)) + 20.0
        h = float(fm.height()) + 10.0
        x = max(8.0, min(self.CANVAS_W - w - 8.0, cx - w / 2.0))
        y = max(6.0, bottom_y - h - 4.0)

        p.setBrush(QColor(22, 14, 42, 225))
        p.setPen(QPen(QColor("#a855f7" if accent else "#6d28d9"), 1.3))
        p.drawRoundedRect(QRectF(x, y, w, h), h / 2.0, h / 2.0)
        p.setPen(QColor("#f5ebff"))
        p.drawText(QRectF(x, y, w, h), Qt.AlignmentFlag.AlignCenter, text)
