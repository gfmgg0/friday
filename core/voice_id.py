"""
Neural Speaker Verification & Voice Lock Gate for ULTRON / FRIDAY (`core/voice_id.py`).

Architecture:
  1. Pure-NumPy Kaldi 80-bin log-Mel Fbank (25 ms window, 10 ms shift, Povey window,
     0.97 pre-emphasis, utterance CMN) paired with WeSpeaker ResNet34-LM ONNX
     (`models/voice-id/voxceleb_resnet34_LM.onnx`, 256-dim L2-normalized d-vectors,
     0.72% EER on VoxCeleb2). Zero PyTorch/torchaudio/scipy runtime dependency.
  2. Persistent multi-sample VoiceProfileStore (`config/voice_profiles.json`, mode 0600)
     storing per-speaker sample embeddings + L2-normalized centroid.
  3. Real-time non-blocking `VoiceLockGate` on the 16 kHz microphone stream:
     - When `voice_lock_enabled` is True and >= 1 profile is enrolled, unverified
       audio NEVER leaves the machine to Gemini Live.
     - Pre-roll buffering holds the start of an utterance while the background worker
       verifies the voiceprint (~45-60 ms). On match, all buffered syllables flush
       immediately so Gemini hears the complete sentence from word one; on mismatch,
       the buffer is discarded silently.
     - Built-in sample capture multiplexer (`record_sample`) taps directly into the
       active microphone stream (pausing Gemini input during enrollment/testing) or
       falls back to a temporary `sounddevice.InputStream` when offline/muted.
"""
from __future__ import annotations

import collections
import datetime as _dt
import json
import os
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

import numpy as np

SAMPLE_RATE = 16000
HF_REPO_ID = "Wespeaker/wespeaker-voxceleb-resnet34-LM"
HF_ONNX_FILENAME = "voxceleb_resnet34_LM.onnx"

DEFAULT_THRESHOLD = 0.35       # Raw cosine threshold (~68% WeSpeaker similarity; strangers ~ -0.05..0.15)
MIN_THRESHOLD = 0.25
MAX_THRESHOLD = 0.68

UNLOCK_LEASE_SEC = 10.0        # Sliding window while verified user keeps speaking
RECHECK_VOICED_SEC = 3.0       # Continuous background re-verification interval
SPEECH_RMS_FLOOR = 200.0       # int16 RMS speech activity floor

ENROLLMENT_PROMPTS = [
    "Ultron, autorizar meu acesso biométrico como operador principal do sistema.",
    "Verifique o status de todos os sensores, conexões de rede e dispositivos ativos.",
    "Ativar reconhecimento contínuo de timbre vocal em português do Brasil.",
]


def _get_base_dir() -> Path:
    import sys
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


BASE_DIR = _get_base_dir()
MODEL_DIR = BASE_DIR / "models" / "voice-id"
MODEL_PATH = MODEL_DIR / HF_ONNX_FILENAME
PROFILES_PATH = BASE_DIR / "config" / "voice_profiles.json"


def _secure_chmod(path: Path) -> None:
    try:
        if path.exists():
            os.chmod(path, 0o600)
    except Exception:
        pass


def _slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", (name or "").strip().lower()).strip("_")
    return s or f"user_{int(time.time())}"


def cosine_to_pct(cos_val: float) -> float:
    """Convert raw cosine similarity [-1, 1] to intuitive 0-100% WeSpeaker score."""
    return round(max(0.0, min(100.0, ((float(cos_val) + 1.0) / 2.0) * 100.0)), 1)


@dataclass
class VerifyResult:
    matched: bool
    speaker_id: str = ""
    speaker_name: str = ""
    cosine_score: float = 0.0
    similarity_pct: float = 0.0
    threshold: float = DEFAULT_THRESHOLD
    voiced_sec: float = 0.0
    all_scores: dict[str, float] = field(default_factory=dict)
    error: str = ""


# ── Signal Processing & Pure-NumPy Kaldi Fbank80 ────────────────────────────

_MEL_CACHE: dict[tuple[int, int, int], np.ndarray] = {}
_POVEY_CACHE: dict[int, np.ndarray] = {}


def _get_mel_filterbank(sr: int = 16000, n_fft: int = 512, num_bins: int = 80) -> np.ndarray:
    key = (sr, n_fft, num_bins)
    fb = _MEL_CACHE.get(key)
    if fb is not None:
        return fb
    low_mel = 1127.0 * np.log(1.0 + 20.0 / 700.0)
    high_mel = 1127.0 * np.log(1.0 + (sr / 2.0) / 700.0)
    mel_pts = np.linspace(low_mel, high_mel, num_bins + 2, dtype=np.float32)
    freqs = np.linspace(0.0, sr / 2.0, n_fft // 2 + 1, dtype=np.float32)
    fft_mels = 1127.0 * np.log(1.0 + freqs / 700.0)
    fb = np.zeros((num_bins, n_fft // 2 + 1), dtype=np.float32)
    for m in range(num_bins):
        left, center, right = mel_pts[m], mel_pts[m + 1], mel_pts[m + 2]
        up = (fft_mels - left) / max(center - left, 1e-6)
        down = (right - fft_mels) / max(right - center, 1e-6)
        fb[m] = np.maximum(0.0, np.minimum(up, down))
    _MEL_CACHE[key] = fb
    return fb


def _get_povey_window(frame_len: int) -> np.ndarray:
    win = _POVEY_CACHE.get(frame_len)
    if win is None:
        n = np.arange(frame_len, dtype=np.float32)
        win = ((0.5 - 0.5 * np.cos(2.0 * np.pi * n / max(frame_len - 1, 1))) ** 0.85).astype(np.float32)
        _POVEY_CACHE[frame_len] = win
    return win


def resample_to_16k(pcm_int16: np.ndarray, sr: int) -> np.ndarray:
    wav = np.asarray(pcm_int16)
    if wav.ndim > 1:
        wav = wav[:, 0]
    wav = wav.reshape(-1)
    if sr == SAMPLE_RATE or len(wav) == 0:
        return wav.astype(np.int16, copy=False)
    new_len = max(1, int(round(len(wav) * SAMPLE_RATE / float(sr))))
    x_old = np.linspace(0.0, 1.0, len(wav), endpoint=False)
    x_new = np.linspace(0.0, 1.0, new_len, endpoint=False)
    return np.interp(x_new, x_old, wav.astype(np.float32)).astype(np.int16)


def extract_voiced_pcm(pcm_int16: np.ndarray, sr: int = SAMPLE_RATE) -> np.ndarray:
    """Strip leading/trailing and long internal silences using 20 ms energy VAD."""
    wav = resample_to_16k(pcm_int16, sr)
    win = int(0.020 * SAMPLE_RATE)  # 320 samples (20 ms)
    if len(wav) < win * 3:
        return wav
    n_frames = len(wav) // win
    trimmed = wav[: n_frames * win].reshape(n_frames, win).astype(np.float32)
    rms = np.sqrt(np.mean(trimmed * trimmed, axis=1) + 1e-6)
    noise_floor = float(np.percentile(rms, 20))
    thr = max(SPEECH_RMS_FLOOR, min(650.0, noise_floor * 2.0))
    active = rms >= thr
    if not np.any(active):
        return np.empty(0, dtype=np.int16)
    # 2-frame (40 ms) hangover padding on both sides of active speech frames
    padded = active.copy()
    for shift in (-2, -1, 1, 2):
        if shift < 0:
            padded[:shift] |= active[-shift:]
        else:
            padded[shift:] |= active[:-shift]
    return trimmed[padded].reshape(-1).astype(np.int16)


def kaldi_fbank80(pcm_int16: np.ndarray, sr: int = SAMPLE_RATE) -> np.ndarray:
    """Compute Kaldi-compatible 80-bin log-Mel filterbank features with CMN."""
    wav = resample_to_16k(pcm_int16, sr).astype(np.float32)
    frame_len = int(0.025 * SAMPLE_RATE)    # 400 samples
    frame_shift = int(0.010 * SAMPLE_RATE)  # 160 samples
    n_fft = 512
    if len(wav) < frame_len:
        wav = np.pad(wav, (0, frame_len - len(wav)))
    num_frames = 1 + (len(wav) - frame_len) // frame_shift
    strides = (wav.strides[0] * frame_shift, wav.strides[0])
    frames = np.lib.stride_tricks.as_strided(
        wav, shape=(num_frames, frame_len), strides=strides
    ).copy()
    frames -= frames.mean(axis=1, keepdims=True)
    frames[:, 1:] = frames[:, 1:] - 0.97 * frames[:, :-1]
    frames[:, 0] *= (1.0 - 0.97)
    frames *= _get_povey_window(frame_len)
    spec = np.abs(np.fft.rfft(frames, n=n_fft)) ** 2
    fb = _get_mel_filterbank(SAMPLE_RATE, n_fft, 80)
    mel_e = np.maximum(spec @ fb.T, np.finfo(np.float32).eps)
    log_mel = np.log(mel_e)
    log_mel -= log_mel.mean(axis=0, keepdims=True)
    return log_mel.astype(np.float32)


# ── ONNX Speaker Embedding Model Singleton ───────────────────────────────────

_ORT_LOCK = threading.Lock()
_ORT_SESSION = None


def is_model_ready() -> bool:
    return MODEL_PATH.is_file() and MODEL_PATH.stat().st_size > 1_000_000


def ensure_model(notify: Optional[Callable[[str], None]] = None) -> Path:
    """Return local path to ResNet34-LM ONNX model, downloading once if missing."""
    if is_model_ready():
        return MODEL_PATH
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    if notify:
        try:
            notify("SYS: Baixando modelo neural de biometria de voz (WeSpeaker ResNet34-LM, ~25 MB)…")
        except Exception:
            pass
    try:
        from core.network import prefer_api_ipv4
        prefer_api_ipv4()
    except Exception:
        pass
    from huggingface_hub import hf_hub_download
    downloaded = hf_hub_download(
        repo_id=HF_REPO_ID,
        filename=HF_ONNX_FILENAME,
        local_dir=str(MODEL_DIR),
    )
    return Path(downloaded)


def _get_ort_session(notify: Optional[Callable[[str], None]] = None):
    global _ORT_SESSION
    if _ORT_SESSION is not None:
        return _ORT_SESSION
    with _ORT_LOCK:
        if _ORT_SESSION is not None:
            return _ORT_SESSION
        import onnxruntime as ort
        model_file = ensure_model(notify=notify)
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 2
        opts.inter_op_num_threads = 1
        sess = ort.InferenceSession(
            str(model_file), sess_options=opts, providers=["CPUExecutionProvider"]
        )
        # Warm-up pass so first live verification takes ~45-60 ms
        dummy = np.zeros((1, 100, 80), dtype=np.float32)
        sess.run(None, {"feats": dummy})
        _ORT_SESSION = sess
        return _ORT_SESSION


def warmup_async(notify: Optional[Callable[[str], None]] = None) -> None:
    """Warm up ONNX speaker embedding session in a background daemon thread."""
    def _bg():
        try:
            if is_model_ready():
                _get_ort_session(notify=notify)
        except Exception as exc:
            print(f"[VoiceID] Warmup skipped: {exc}")
    threading.Thread(target=_bg, daemon=True, name="voice-id-warmup").start()


def compute_embedding(
    pcm_int16: np.ndarray,
    sr: int = SAMPLE_RATE,
    min_voiced_sec: float = 0.55,
    notify: Optional[Callable[[str], None]] = None,
) -> tuple[Optional[np.ndarray], float, str]:
    """
    Extract voiced speech and compute a 256-dim L2-normalized speaker embedding.
    Returns `(embedding_or_None, voiced_seconds, error_message)`.
    """
    voiced = extract_voiced_pcm(pcm_int16, sr=sr)
    voiced_sec = len(voiced) / float(SAMPLE_RATE)
    if voiced_sec < min_voiced_sec:
        return (
            None,
            voiced_sec,
            f"Fala insuficiente detectada ({voiced_sec:.1f}s de voz ativa; mínimo {min_voiced_sec:.1f}s). Fale naturalmente perto do microfone.",
        )
    try:
        sess = _get_ort_session(notify=notify)
        feats = kaldi_fbank80(voiced, sr=SAMPLE_RATE)[None, :, :]
        raw_emb = sess.run(None, {"feats": feats})[0][0].astype(np.float32)
        norm = float(np.linalg.norm(raw_emb))
        if norm < 1e-8 or not np.isfinite(norm):
            return None, voiced_sec, "Falha numérica ao normalizar vetor biométrico."
        return (raw_emb / norm), voiced_sec, ""
    except Exception as exc:
        return None, voiced_sec, f"Erro no motor biométrico ONNX: {exc}"


# ── Persistent Voice Profile Store (`config/voice_profiles.json`) ────────────

class VoiceProfileStore:
    """Thread-safe store of enrolled speaker voiceprints and Voice Lock configuration."""

    def __init__(self, path: Path = PROFILES_PATH):
        self._path = path
        self._lock = threading.RLock()
        self._data: dict = {
            "voice_lock_enabled": True,
            "threshold": DEFAULT_THRESHOLD,
            "profiles": {},
        }
        self.reload()

    def reload(self) -> None:
        with self._lock:
            if not self._path.is_file():
                return
            try:
                loaded = json.loads(self._path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    self._data["voice_lock_enabled"] = bool(loaded.get("voice_lock_enabled", True))
                    thr = float(loaded.get("threshold", DEFAULT_THRESHOLD))
                    self._data["threshold"] = max(MIN_THRESHOLD, min(MAX_THRESHOLD, thr))
                    profs = loaded.get("profiles")
                    if isinstance(profs, dict):
                        self._data["profiles"] = profs
            except Exception as exc:
                print(f"[VoiceID] Failed to load {self._path}: {exc}")

    def _save(self) -> None:
        with self._lock:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(
                json.dumps(self._data, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            _secure_chmod(self._path)

    @property
    def voice_lock_enabled(self) -> bool:
        with self._lock:
            return bool(self._data.get("voice_lock_enabled", True))

    def set_voice_lock(self, enabled: bool) -> bool:
        with self._lock:
            self._data["voice_lock_enabled"] = bool(enabled)
            self._save()
            return self._data["voice_lock_enabled"]

    @property
    def threshold(self) -> float:
        with self._lock:
            return float(self._data.get("threshold", DEFAULT_THRESHOLD))

    def set_threshold(self, value: float) -> float:
        with self._lock:
            clamped = round(max(MIN_THRESHOLD, min(MAX_THRESHOLD, float(value))), 3)
            self._data["threshold"] = clamped
            self._save()
            return clamped

    def has_profiles(self) -> bool:
        with self._lock:
            return bool(self._data.get("profiles"))

    def list_profiles(self) -> list[dict]:
        with self._lock:
            out = []
            for pid, p in (self._data.get("profiles") or {}).items():
                samples = p.get("samples") or []
                out.append({
                    "id": pid,
                    "name": p.get("name") or pid,
                    "role": p.get("role") or "authorized",
                    "samples_count": len(samples) if samples else int(p.get("samples_count", 1)),
                    "created_at": p.get("created_at") or "",
                    "updated_at": p.get("updated_at") or "",
                })
            return out

    def enroll_embeddings(
        self,
        name: str,
        embeddings: list[np.ndarray],
        role: str = "",
        append: bool = True,
    ) -> dict:
        """Create or update a speaker profile from one or more 256-dim embeddings."""
        clean_name = (name or "").strip()
        if not clean_name:
            raise ValueError("Informe um nome válido para o perfil de voz.")
        if not embeddings:
            raise ValueError("Nenhuma amostra biométrica fornecida.")

        pid = _slugify(clean_name)
        now_iso = _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        with self._lock:
            profiles = self._data.setdefault("profiles", {})
            existing = profiles.get(pid)
            prev_samples: list[list[float]] = []
            if existing and append:
                prev_samples = list(existing.get("samples") or [])

            for e in embeddings:
                vec = np.asarray(e, dtype=np.float32).reshape(-1)
                norm = float(np.linalg.norm(vec))
                if norm > 1e-8:
                    prev_samples.append((vec / norm).tolist())

            # Keep up to the 8 freshest voiceprints per profile
            kept_samples = prev_samples[-8:]
            mat = np.asarray(kept_samples, dtype=np.float32)
            centroid = mat.mean(axis=0)
            c_norm = float(np.linalg.norm(centroid))
            if c_norm > 1e-8:
                centroid = centroid / c_norm

            effective_role = role or (
                existing.get("role") if existing else ("owner" if not profiles else "authorized")
            )
            profile_obj = {
                "id": pid,
                "name": clean_name,
                "role": effective_role,
                "samples_count": len(kept_samples),
                "centroid": centroid.tolist(),
                "samples": kept_samples,
                "created_at": existing.get("created_at", now_iso) if existing else now_iso,
                "updated_at": now_iso,
            }
            profiles[pid] = profile_obj
            self._save()
            return {
                "id": pid,
                "name": clean_name,
                "role": effective_role,
                "samples_count": len(kept_samples),
            }

    def delete_profile(self, name_or_id: str) -> bool:
        target = (name_or_id or "").strip().lower()
        slug = _slugify(target)
        with self._lock:
            profiles = self._data.get("profiles") or {}
            for pid in list(profiles.keys()):
                pname = str(profiles[pid].get("name") or "").strip().lower()
                if pid == target or pid == slug or pname == target:
                    del profiles[pid]
                    self._save()
                    return True
            return False

    def verify_embedding(self, emb: np.ndarray, voiced_sec: float = 0.0) -> VerifyResult:
        """Compare a 256-dim L2-normalized embedding against all enrolled profiles."""
        vec = np.asarray(emb, dtype=np.float32).reshape(-1)
        norm = float(np.linalg.norm(vec))
        if norm > 1e-8:
            vec = vec / norm

        with self._lock:
            thr = float(self._data.get("threshold", DEFAULT_THRESHOLD))
            profiles = dict(self._data.get("profiles") or {})

        if not profiles:
            return VerifyResult(
                matched=True,
                speaker_name="",
                cosine_score=1.0,
                similarity_pct=100.0,
                threshold=thr,
                voiced_sec=voiced_sec,
            )

        best_id = ""
        best_name = ""
        best_score = -1.0
        all_scores: dict[str, float] = {}

        for pid, prof in profiles.items():
            pname = prof.get("name") or pid
            c_raw = prof.get("centroid")
            if not c_raw:
                continue
            centroid = np.asarray(c_raw, dtype=np.float32)
            cos_c = float(np.dot(vec, centroid))
            samples = prof.get("samples") or []
            if samples:
                s_mat = np.asarray(samples, dtype=np.float32)
                cos_max = float(np.max(s_mat @ vec))
                score = 0.65 * cos_c + 0.35 * cos_max
            else:
                score = cos_c
            all_scores[pname] = round(score, 4)
            if score > best_score:
                best_score = score
                best_id = pid
                best_name = pname

        matched = best_score >= thr
        return VerifyResult(
            matched=matched,
            speaker_id=best_id if matched else "",
            speaker_name=best_name if matched else "",
            cosine_score=round(best_score, 4),
            similarity_pct=cosine_to_pct(best_score),
            threshold=thr,
            voiced_sec=round(voiced_sec, 2),
            all_scores=all_scores,
        )

    def identify_pcm(
        self,
        pcm_int16: np.ndarray,
        sr: int = SAMPLE_RATE,
        min_voiced_sec: float = 0.55,
    ) -> VerifyResult:
        emb, voiced_sec, err = compute_embedding(pcm_int16, sr=sr, min_voiced_sec=min_voiced_sec)
        if emb is None:
            return VerifyResult(
                matched=False,
                threshold=self.threshold,
                voiced_sec=round(voiced_sec, 2),
                error=err,
            )
        return self.verify_embedding(emb, voiced_sec=voiced_sec)


# ── Real-Time Voice Lock Gate & Enrollment Sample Multiplexer ────────────────

class VoiceLockGate:
    """
    Real-time speaker verification gate sitting on `JarvisLive._listen_audio`.

    Guarantees:
      • Non-blocking on the PortAudio callback thread (only deque/list appends).
      • Zero clipped first syllables when an enrolled speaker starts talking:
        holds up to 4.5s of pre-roll audio while ResNet34-LM verifies the voice
        in a worker thread (~50 ms), then flushes all held frames on match.
      • Total Voice Lock when enabled: unverified voices are discarded locally
        and NEVER streamed to Gemini Live.
      • Seamless enrollment/test capture (`record_sample`) without ALSA/PipeWire
        device contention or Gemini talking over the user during enrollment.
    """

    def __init__(self, store: Optional[VoiceProfileStore] = None):
        self.store = store or VoiceProfileStore()
        self._lock = threading.Lock()

        # Callback `(event_type, VerifyResult)` — event_type in {"verified", "blocked", "state"}
        self.on_event: Optional[Callable[[str, VerifyResult], None]] = None

        # Active verified speaker state
        self._unlocked_speaker: str = ""
        self._unlocked_score_pct: float = 0.0
        self._unlocked_until: float = 0.0
        self._last_identified_speaker: str = ""
        self._last_identified_pct: float = 0.0

        # Pre-roll & verification buffers (16 kHz int16 mono bytes)
        self._pre_speech_ring: collections.deque[bytes] = collections.deque(maxlen=14)  # ~0.45s
        self._pending_chunks: list[bytes] = []
        self._pending_voiced_samples: int = 0
        self._last_speech_ts: float = 0.0
        self._flush_queue: collections.deque[bytes] = collections.deque()

        # Continuous re-check buffer while unlocked or when lock is off
        self._monitor_pcm: list[np.ndarray] = []
        self._monitor_voiced_samples: int = 0

        # Worker flags
        self._verifying: bool = False
        self._early_probed: bool = False
        self._reject_cooldown_until: float = 0.0
        self._last_mic_feed_ts: float = 0.0

        # Sample recorder (for HUD Enrollment / Live Test / Voice Command Enrollment)
        self._capturing: bool = False
        self._capture_chunks: list[np.ndarray] = []
        self._capture_target_samples: int = 0
        self._capture_collected: int = 0
        self._capture_done_ev = threading.Event()
        self._capture_level_cb: Optional[Callable[[float], None]] = None

    @property
    def active_speaker(self) -> str:
        with self._lock:
            if time.monotonic() <= self._unlocked_until and self._unlocked_speaker:
                return self._unlocked_speaker
            return self._last_identified_speaker

    @property
    def active_similarity_pct(self) -> float:
        with self._lock:
            return self._unlocked_score_pct or self._last_identified_pct

    @property
    def is_capturing_sample(self) -> bool:
        with self._lock:
            return self._capturing

    def reset_session(self) -> None:
        with self._lock:
            self._unlocked_speaker = ""
            self._unlocked_until = 0.0
            self._pending_chunks.clear()
            self._pending_voiced_samples = 0
            self._early_probed = False
            self._flush_queue.clear()
            self._monitor_pcm.clear()
            self._monitor_voiced_samples = 0

    def status_summary(self) -> dict:
        profiles = self.store.list_profiles()
        lock_on = self.store.voice_lock_enabled
        return {
            "voice_lock_enabled": lock_on,
            "threshold": self.store.threshold,
            "profiles_count": len(profiles),
            "profiles": profiles,
            "active_speaker": self.active_speaker,
            "active_similarity_pct": self.active_similarity_pct,
            "effective_lock_active": bool(lock_on and len(profiles) > 0),
        }

    def record_sample(
        self,
        duration_sec: float = 3.5,
        on_level: Optional[Callable[[float], None]] = None,
    ) -> np.ndarray:
        """
        Capture `duration_sec` of 16 kHz mono int16 audio for enrollment or testing.
        Uses the live `_listen_audio` stream if active (simultaneously muting Gemini
        so the assistant never interrupts enrollment), or opens a direct InputStream
        if the live stream is not currently running.
        """
        target_samples = max(int(SAMPLE_RATE * 1.0), int(SAMPLE_RATE * duration_sec))
        now = time.monotonic()
        mic_stream_alive = (now - self._last_mic_feed_ts) < 0.6

        if mic_stream_alive:
            with self._lock:
                self._capture_chunks = []
                self._capture_target_samples = target_samples
                self._capture_collected = 0
                self._capture_level_cb = on_level
                self._capture_done_ev.clear()
                self._capturing = True
                # Clear any half-uttered pre-roll so enrollment speech never leaks
                self._pending_chunks.clear()
                self._pending_voiced_samples = 0

            self._capture_done_ev.wait(timeout=duration_sec + 2.0)
            with self._lock:
                self._capturing = False
                self._capture_level_cb = None
                chunks = list(self._capture_chunks)
                self._capture_chunks = []
            if chunks:
                return np.concatenate(chunks, axis=0)
            # Fall through to standalone capture if stream stopped mid-recording

        # Standalone microphone capture fallback
        import sounddevice as sd
        from core import audio_devices
        from memory.config_manager import get_input_device

        dev = audio_devices.resolve(get_input_device(), "input")
        collected: list[np.ndarray] = []
        count = 0
        done = threading.Event()

        def _cb(indata, frames, _time_info, _status):
            nonlocal count
            arr = np.frombuffer(indata.tobytes(), dtype=np.int16).copy()
            collected.append(arr)
            count += len(arr)
            if on_level:
                rms = float(np.sqrt(np.mean(arr.astype(np.float32) ** 2)))
                try:
                    on_level(min(1.0, rms / 4500.0))
                except Exception:
                    pass
            if count >= target_samples:
                done.set()

        with sd.InputStream(
            samplerate=SAMPLE_RATE,
            channels=1,
            dtype="int16",
            blocksize=512,
            device=dev,
            callback=_cb,
        ):
            done.wait(timeout=duration_sec + 1.5)

        return np.concatenate(collected, axis=0)[:target_samples] if collected else np.empty(0, dtype=np.int16)

    def process_mic_frame(self, pcm_bytes: bytes, ui_level: float = 0.0) -> list[bytes]:
        """
        Called for every 16 kHz int16 mono mic block in `JarvisLive._listen_audio`.
        Returns a list of `bytes` chunks (0, 1, or N flushed pre-roll chunks) that
        are authorized to be sent to Gemini Live.
        """
        now = time.monotonic()
        self._last_mic_feed_ts = now

        arr = np.frombuffer(pcm_bytes, dtype=np.int16)
        if len(arr) == 0:
            return []

        rms = float(np.sqrt(np.mean(arr.astype(np.float32) ** 2)))
        is_speech = rms >= SPEECH_RMS_FLOOR

        # 0. Enrollment / Live-Test Sample Capture Mode (pause Gemini audio!)
        with self._lock:
            if self._capturing:
                self._capture_chunks.append(arr.copy())
                self._capture_collected += len(arr)
                cb = self._capture_level_cb
                if self._capture_collected >= self._capture_target_samples:
                    self._capturing = False
                    self._capture_done_ev.set()
                if cb:
                    try:
                        cb(min(1.0, rms / 4500.0))
                    except Exception:
                        pass
                return []

        has_profs = self.store.has_profiles()
        lock_enabled = self.store.voice_lock_enabled

        # 1. No enrolled profiles yet -> never lock the owner out before enrollment!
        if not has_profs:
            return [pcm_bytes]

        # 2. Voice Lock disabled -> allow all audio, but passively identify speaker
        if not lock_enabled:
            if is_speech:
                self._feed_passive_monitor(arr, enforce_lock=False)
            return [pcm_bytes]

        # 3. Full Voice Lock Active (`lock_enabled and has_profs`)
        out_frames: list[bytes] = []
        dispatch_pcm: Optional[np.ndarray] = None
        is_final_stage: bool = False

        with self._lock:
            # Drain any newly-verified pre-roll chunks first
            while self._flush_queue:
                out_frames.append(self._flush_queue.popleft())

            # 3a. Currently UNLOCKED within active speaker lease
            if now <= self._unlocked_until and self._unlocked_speaker:
                if is_speech:
                    self._unlocked_until = now + UNLOCK_LEASE_SEC
                out_frames.append(pcm_bytes)
                recheck_arr = arr.copy() if is_speech else None
            else:
                recheck_arr = None
                if self._unlocked_speaker:
                    # Lease expired after silence -> re-arm Voice Lock silently
                    self._unlocked_speaker = ""

                # 3b. LOCKED / VERIFYING
                if now < self._reject_cooldown_until:
                    return out_frames

                if is_speech:
                    if not self._pending_chunks and self._pre_speech_ring:
                        self._pending_chunks.extend(self._pre_speech_ring)
                        self._pre_speech_ring.clear()
                    self._pending_chunks.append(pcm_bytes)
                    self._pending_voiced_samples += len(arr)
                    self._last_speech_ts = now

                    # Cap pending buffer at ~4.8s
                    max_chunks = 150
                    if len(self._pending_chunks) > max_chunks:
                        self._pending_chunks = self._pending_chunks[-max_chunks:]

                    # Stage 1probe at ~0.95s voiced speech; Stage 2 full TSTP window at ~1.70s
                    if not self._verifying:
                        if (not self._early_probed and self._pending_voiced_samples >= int(0.95 * SAMPLE_RATE)):
                            self._verifying = True
                            self._early_probed = True
                            dispatch_pcm = np.frombuffer(b"".join(self._pending_chunks), dtype=np.int16).copy()
                        elif (self._early_probed and self._pending_voiced_samples >= int(1.70 * SAMPLE_RATE)):
                            self._verifying = True
                            self._early_probed = False
                            dispatch_pcm = np.frombuffer(b"".join(self._pending_chunks), dtype=np.int16).copy()
                            is_final_stage = True
                        else:
                            is_final_stage = False
                    else:
                        is_final_stage = False
                else:
                    is_final_stage = True
                    # Silence frame while locked
                    if self._pending_chunks:
                        gap = now - self._last_speech_ts
                        if gap <= 0.65:
                            # Brief inter-word pause: keep buffering
                            self._pending_chunks.append(pcm_bytes)
                        else:
                            # Utterance ended: if >= 0.55s voiced speech, run final verification; else discard noise burst
                            if (
                                not self._verifying
                                and self._pending_voiced_samples >= int(0.55 * SAMPLE_RATE)
                            ):
                                self._verifying = True
                                self._early_probed = False
                                dispatch_pcm = np.frombuffer(b"".join(self._pending_chunks), dtype=np.int16).copy()
                            elif not self._verifying:
                                self._pending_chunks.clear()
                                self._pending_voiced_samples = 0
                                self._early_probed = False
                    else:
                        self._pre_speech_ring.append(pcm_bytes)

        if recheck_arr is not None:
            self._feed_passive_monitor(recheck_arr, enforce_lock=True)

        if dispatch_pcm is not None:
            threading.Thread(
                target=self._verify_gate_worker,
                args=(dispatch_pcm, is_final_stage),
                daemon=True,
                name="voice-lock-verify",
            ).start()

        return out_frames

    def _verify_gate_worker(self, pcm_snapshot: np.ndarray, is_final_stage: bool = True) -> None:
        try:
            res = self.store.identify_pcm(pcm_snapshot, sr=SAMPLE_RATE, min_voiced_sec=0.50)
            now = time.monotonic()
            notify_type: Optional[str] = None
            with self._lock:
                self._verifying = False
                if res.error:
                    if now - self._last_speech_ts > 0.7:
                        self._pending_chunks.clear()
                        self._pending_voiced_samples = 0
                        self._early_probed = False
                    return

                if res.matched:
                    self._unlocked_speaker = res.speaker_name
                    self._unlocked_score_pct = res.similarity_pct
                    self._unlocked_until = now + UNLOCK_LEASE_SEC
                    self._last_identified_speaker = res.speaker_name
                    self._last_identified_pct = res.similarity_pct
                    for ch in self._pending_chunks:
                        self._flush_queue.append(ch)
                    self._pending_chunks.clear()
                    self._pending_voiced_samples = 0
                    self._early_probed = False
                    notify_type = "verified"
                elif (not is_final_stage) and res.cosine_score >= (res.threshold - 0.14):
                    # Grey zone on early 0.95s probe while user is still speaking:
                    # keep buffering up to 1.70s (ResNet34-TSTP's 200-frame sweet spot) before deciding!
                    return
                else:
                    # Stranger rejected: drop all buffered audio!
                    self._pending_chunks.clear()
                    self._pending_voiced_samples = 0
                    self._early_probed = False
                    self._pre_speech_ring.clear()
                    self._reject_cooldown_until = now + 0.85
                    notify_type = "blocked"

            if notify_type and self.on_event:
                try:
                    self.on_event(notify_type, res)
                except Exception:
                    pass
        except Exception as exc:
            print(f"[VoiceID] Verification worker error: {exc}")
            with self._lock:
                self._verifying = False

    def _feed_passive_monitor(self, arr: np.ndarray, enforce_lock: bool) -> None:
        dispatch: Optional[np.ndarray] = None
        with self._lock:
            self._monitor_pcm.append(arr)
            self._monitor_voiced_samples += len(arr)
            if self._monitor_voiced_samples >= int(RECHECK_VOICED_SEC * SAMPLE_RATE) and not self._verifying:
                self._verifying = True
                dispatch = np.concatenate(self._monitor_pcm, axis=0)
                self._monitor_pcm.clear()
                self._monitor_voiced_samples = 0
        if dispatch is not None:
            threading.Thread(
                target=self._passive_worker,
                args=(dispatch, enforce_lock),
                daemon=True,
                name="voice-id-monitor",
            ).start()

    def _passive_worker(self, pcm: np.ndarray, enforce_lock: bool) -> None:
        try:
            res = self.store.identify_pcm(pcm, sr=SAMPLE_RATE, min_voiced_sec=0.80)
            with self._lock:
                self._verifying = False
                if res.error:
                    return
                if res.matched:
                    self._last_identified_speaker = res.speaker_name
                    self._last_identified_pct = res.similarity_pct
                    if enforce_lock:
                        self._unlocked_speaker = res.speaker_name
                        self._unlocked_score_pct = res.similarity_pct
                        self._unlocked_until = time.monotonic() + UNLOCK_LEASE_SEC
                elif enforce_lock and res.cosine_score < (res.threshold - 0.06):
                    # Stranger took over mid-lease -> revoke lease immediately!
                    self._unlocked_speaker = ""
                    self._unlocked_until = 0.0
                    self._reject_cooldown_until = time.monotonic() + 0.85

            if self.on_event and not res.error:
                try:
                    if res.matched:
                        self.on_event("verified", res)
                    elif enforce_lock and res.cosine_score < (res.threshold - 0.06):
                        self.on_event("blocked", res)
                except Exception:
                    pass
        except Exception:
            with self._lock:
                self._verifying = False


_GLOBAL_GATE: Optional[VoiceLockGate] = None
_GLOBAL_GATE_LOCK = threading.Lock()


def get_voice_gate() -> VoiceLockGate:
    global _GLOBAL_GATE
    if _GLOBAL_GATE is None:
        with _GLOBAL_GATE_LOCK:
            if _GLOBAL_GATE is None:
                _GLOBAL_GATE = VoiceLockGate()
    return _GLOBAL_GATE
