"""Analyze local PCM WAVs with a shared playback time base."""
from dataclasses import dataclass
import gzip
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import wave

import numpy as np


def find_wave(path):
    path = Path(path)
    if path.suffix.lower() == '.wav' and not path.is_file():
        return path.with_name(path.name + '.gz')
    return path


def wave_name(path):
    return Path(path).name.removesuffix('.gz')


def read_wave_bytes(path):
    path = find_wave(path)
    if path.suffix == '.gz':
        with gzip.open(path, 'rb') as file:
            return file.read()
    return path.read_bytes()


@dataclass(frozen=True)
class Track:
    name: str
    path: Path
    digest: str
    duration: float
    times: np.ndarray
    pitch: np.ndarray
    tempo: np.ndarray
    tempo_evidence: np.ndarray
    tempo_fallback_weight: np.ndarray
    nominal_bpm: int | None = None

    def frame(self, seconds):
        return max(0, min(len(self.times) - 1, int(np.searchsorted(self.times, seconds, side='right') - 1)))

    def at(self, seconds):
        frame = self.frame(seconds)
        return float(self.pitch[frame]), float(self.tempo[frame])

    def diagnostics(self, seconds):
        frame = self.frame(seconds)
        return float(self.tempo_evidence[frame]), float(self.tempo_fallback_weight[frame])

    def controller_input(self, seconds):
        pitch,estimate = self.at(seconds)
        return pitch, self.nominal_bpm if self.nominal_bpm is not None else estimate


def analyzeSong(path, name=None, nominal_bpm=None):
    path = find_wave(path)
    payload = read_wave_bytes(path)
    with wave.open(BytesIO(payload), 'rb') as audio:
        rate, channels, width = audio.getframerate(), audio.getnchannels(), audio.getsampwidth()
        count = audio.getnframes()
        if width not in (1, 2, 3, 4) or count < 4 * rate:
            raise ValueError('Choose a PCM WAV at least four seconds long.')
        frames = audio.readframes(count)
    if width == 1:
        signal = np.frombuffer(frames, dtype=np.uint8).astype(np.float32) - 128
    elif width == 3:
        bytes_ = np.frombuffer(frames, dtype=np.uint8).reshape(-1, 3).astype(np.int32)
        signal = (((bytes_[:, 0] | bytes_[:, 1] << 8 | bytes_[:, 2] << 16) ^ 0x800000) - 0x800000)
    else:
        signal = np.frombuffer(frames, dtype='<i2' if width == 2 else '<i4')
    mono = signal.reshape(-1, channels).mean(axis=1).astype(np.float32)
    mono /= max(float(np.max(np.abs(mono))), 1)
    hop = max(1, round(rate * .04))
    length = round(rate * .085)
    if length < 32:
        raise ValueError('The WAV sample rate is too low.')
    padded = np.pad(mono, (length // 2, length))
    times = np.arange(0, len(mono), hop) / rate
    pitch = np.zeros(len(times))
    rms = np.zeros(len(times))
    frequencies = np.fft.rfftfreq(length, 1 / rate)
    voice_band = np.flatnonzero((frequencies >= 165) & (frequencies <= 820))
    window = np.hanning(length)
    for start in range(0, len(times), 128):
        stop = min(start + 128, len(times))
        indices = np.arange(start, stop)[:, None] * hop + np.arange(length)
        chunks = padded[indices]
        rms[start:stop] = np.sqrt(np.mean(chunks**2, axis=1))
        bins = abs(np.fft.rfft(chunks * window, axis=1))
        peaks = voice_band[np.argmax(bins[:, voice_band], axis=1)]
        rows = np.arange(len(peaks))
        a, b, c = (np.log(np.maximum(bins[rows, peaks + offset], 1e-9)) for offset in (-1, 0, 1))
        with np.errstate(divide='ignore', invalid='ignore'):
            fine = np.nan_to_num(.5 * (a - c) / (a - 2*b + c), nan=0.0)
        estimates = frequencies[peaks] + np.clip(fine, -.5, .5) * rate / length
        voiced = (rms[start:stop] > .025) & (bins[rows, peaks] > .04 * bins.max(axis=1))
        pitch[start:stop] = np.where(voiced, estimates, 0)

    # Compare autocorrelation peaks of the attack envelope in overlapping sections.
    onset = np.maximum(0, np.diff(np.log(.025 + rms), prepend=np.log(.025 + rms[0])))
    frame_dt = hop / rate
    lags = range(round(60 / 180 / frame_dt), round(60 / 75 / frame_dt) + 1)
    tempo_centers, tempos, evidence, fallback = [], [], [], []
    for center in range(0, len(times), max(1, round(4 / frame_dt))):
        half = round(6 / frame_dt)
        part = onset[max(0, center - half):min(len(onset), center + half)]
        part = part - part.mean()
        scores = []
        for lag in lags:
            left, right = part[:-lag], part[lag:]
            norm = np.linalg.norm(left) * np.linalg.norm(right)
            scores.append(float(left @ right / norm) if norm else 0)
        best = int(np.argmax(scores))
        confident = scores[best] > .10
        tempo_centers.append(times[center])
        tempos.append(60 / (lags[best] * frame_dt) if confident else 120)
        evidence.append(max(0, scores[best]))
        fallback.append(not confident)
    tempo = np.interp(times, tempo_centers, tempos)
    return Track(name or Path(wave_name(path)).stem, path, sha256(payload).hexdigest(), count / rate, times, pitch, tempo,
                 np.interp(times, tempo_centers, evidence), np.interp(times, tempo_centers, fallback), nominal_bpm)
