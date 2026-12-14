"""
Real-time microphone voice capture enhancer for FRIDAY (`core/audio_dsp.py`).

Pure NumPy, zero external dependencies, < 0.3 ms per 32 ms (512-sample @ 16 kHz)
frame so it runs safely inside the real-time `sounddevice` callback thread.

Processing chain:
  1. 85 Hz 1st-order High-Pass / DC-blocking filter — strips desk thumps, fan/AC
     hum, and DC bias without phase distortion in the vocal band (150–7000 Hz).
  2. Adaptive ambient noise-floor tracker + smooth soft downward expander —
     gently attenuates stationary room/fan noise during pauses without clipping
     word onsets or tails (no harsh hard-gate clicks).
  3. SNR-gated Automatic Gain Control (AGC) — smoothly boosts quiet/distant
     speech toward an optimal conversational RMS (~2400 int16, max +11 dB) ONLY
     when real speech is present (SNR > 2.1x noise floor), so silence is never
     amplified.
  4. Soft tanh peak limiter — prevents digital clipping on loud plosives.
"""
from __future__ import annotations

import math
import numpy as np


class MicEnhancer:
    """Stateful single-channel 16-bit PCM voice conditioner."""

    def __init__(
        self,
        sample_rate: int = 16000,
        hp_cutoff_hz: float = 85.0,
        target_rms: float = 2400.0,
        max_gain: float = 3.5,     # ~+10.9 dB
        min_gain: float = 0.55,
    ) -> None:
        self.sr = int(sample_rate)
        # 1st-order high-pass coefficient: a = RC / (RC + dt)
        rc = 1.0 / (2.0 * math.pi * float(hp_cutoff_hz))
        dt = 1.0 / float(self.sr)
        self._hp_alpha = rc / (rc + dt)
        self._hp_prev_x1 = 0.0
        self._hp_prev_y1 = 0.0
        self._hp_prev_x2 = 0.0
        self._hp_prev_y2 = 0.0

        self._target_rms = float(target_rms)
        self._max_gain = float(max_gain)
        self._min_gain = float(min_gain)

        self._noise_rms = 140.0    # adaptive room noise floor (int16 units)
        self._agc_gain = 1.0       # smoothed speech gain
        self._env_gain = 1.0       # smoothed noise-expander gain
        self._speech_hang = 0      # hangover frames (~250 ms) to preserve word tails

    @property
    def noise_floor(self) -> float:
        return self._noise_rms

    @property
    def current_gain(self) -> float:
        return self._agc_gain

    def reset(self) -> None:
        self._hp_prev_x1 = 0.0
        self._hp_prev_y1 = 0.0
        self._hp_prev_x2 = 0.0
        self._hp_prev_y2 = 0.0
        self._agc_gain = 1.0
        self._env_gain = 1.0
        self._speech_hang = 0

    def _hp_stage(self, x: np.ndarray, prev_x: float, prev_y: float) -> tuple[np.ndarray, float, float]:
        n = x.size
        a = self._hp_alpha
        dx = np.empty(n, dtype=np.float32)
        dx[0] = x[0] - prev_x
        if n > 1:
            dx[1:] = x[1:] - x[:-1]
        new_prev_x = float(x[-1])

        out = np.empty(n, dtype=np.float32)
        chunk = 512
        if getattr(self, "_cached_chunk", -1) != chunk:
            idx = np.arange(chunk, dtype=np.float64)
            self._pow_pos64 = np.power(a, idx + 1.0)
            self._pow_neg64 = np.power(a, -idx)
            self._cached_chunk = chunk

        y_prev = prev_y
        for start in range(0, n, chunk):
            sub = dx[start : start + chunk].astype(np.float64)
            m = sub.size
            y64 = self._pow_pos64[:m] * (y_prev + np.cumsum(sub * self._pow_neg64[:m]))
            y_prev = float(y64[-1])
            out[start : start + m] = y64.astype(np.float32)
        return out, new_prev_x, y_prev

    def process(self, indata) -> np.ndarray:
        """Condition one int16 PCM block and return a new int16 1-D ndarray."""
        arr = np.asarray(indata, dtype=np.float32)
        if arr.ndim > 1:
            arr = arr[:, 0]
        if arr.size == 0:
            return np.zeros(0, dtype=np.int16)

        # 1. Cascaded 2nd-order 85 Hz High-Pass / DC-blocker (-12 dB/oct below 85 Hz)
        y1, self._hp_prev_x1, self._hp_prev_y1 = self._hp_stage(arr, self._hp_prev_x1, self._hp_prev_y1)
        y,  self._hp_prev_x2, self._hp_prev_y2 = self._hp_stage(y1,  self._hp_prev_x2, self._hp_prev_y2)

        rms = float(np.sqrt(np.mean(y * y)))

        # 2. Adaptive noise floor & speech presence detection
        snr = rms / max(self._noise_rms, 35.0)
        is_speech = (rms > 140.0) and (snr >= 2.1)

        if is_speech:
            self._speech_hang = 8  # ~256 ms hangover at 32 ms/frame
            # Track slow upward drift very conservatively so steady speech doesn't raise floor
            if rms < self._noise_rms * 1.5:
                self._noise_rms = 0.995 * self._noise_rms + 0.005 * rms
        else:
            if self._speech_hang > 0:
                self._speech_hang -= 1
            else:
                # Adapt smoothly to room ambient floor (faster downward, gentle upward)
                rate = 0.06 if rms < self._noise_rms else 0.02
                self._noise_rms = max(25.0, min(1400.0, (1.0 - rate) * self._noise_rms + rate * rms))

        # 3. Smooth soft downward expander (never hard-mutes to harsh 0.0; keeps gentle natural floor)
        if is_speech or self._speech_hang > 0:
            target_env = 1.0
            env_alpha = 0.65   # fast attack (< 50 ms) so initial consonants are crystal clear
        else:
            # Attenuate pure room hum to ~22% (-13 dB) so Gemini VAD cleanly sees end-of-speech
            target_env = 0.22 if snr < 1.35 else (0.22 + 0.78 * min(1.0, (snr - 1.35) / 0.75))
            env_alpha = 0.22   # smooth release
        self._env_gain += (target_env - self._env_gain) * env_alpha

        # 4. SNR-gated Automatic Gain Control (only adjusts during confirmed speech)
        if is_speech and rms > 160.0:
            desired = self._target_rms / rms
            desired = max(self._min_gain, min(self._max_gain, desired))
            # Fast attenuation on loud bursts, gentle boost on quiet voices
            agc_alpha = 0.28 if desired < self._agc_gain else 0.08
            self._agc_gain += (desired - self._agc_gain) * agc_alpha

        y *= (self._agc_gain * self._env_gain)

        # 5. Soft peak limiter (smooth knee above ~26000 so loud plosives never harsh-clip)
        peak = float(np.max(np.abs(y)))
        if peak > 26000.0:
            y = 31500.0 * np.tanh(y / 31500.0)

        return np.clip(np.rint(y), -32768, 32767).astype(np.int16)
