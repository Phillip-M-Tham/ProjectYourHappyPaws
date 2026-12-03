"""Motor and heater boundaries shared by the game and Simulink profiles."""
from collections import deque
import csv
from dataclasses import dataclass
import json
from math import exp, isfinite, log2

import numpy as np

DT = 0.02
AMBIENT = 24.78
# Step-response fit to act700.mat, with duty expressed as a fraction.
THERMAL_GAIN, THERMAL_TAU, THERMAL_DELAY = 79.5836, 144.8239, 16.76
MODEL_VERSION = 2
PROFILE_FIELDS = ('angle_deg', 'temp_c', 'angular_velocity_deg_s', 'motor_duty_pct',
                  'heater_command_pct', 'heater_delayed_duty_pct')


def clip(value, low, high):
    return min(high, max(low, value))


def references(pitch_hz, bpm):
    angle = clip(24 * log2(pitch_hz / 440), -24, 24) if pitch_hz > 0 else 0
    temp = 30 + 13 * clip((bpm - 80) / 100, 0, 1)
    return angle, temp


def scroll_speed(base_speed, temp_c):
    rise = clip((temp_c - AMBIENT) / 18, 0, 1)
    return base_speed * (.92 + .48 * rise)


@dataclass(frozen=True)
class Sample:
    angle: float
    temp: float
    angular_velocity: float | None = None
    motor_duty: float | None = None
    heater_command: float | None = None
    heater_delayed: float | None = None


class LiveTwin:
    label = "LIVE SIMULATION"

    def __init__(self):
        self.angle = self.omega = self.integral = 0.0
        self.temp = AMBIENT
        self.delay = deque([0.0] * round(THERMAL_DELAY / DT))
        self.elapsed = 0.0

    def command(self, angle_ref, temp_ref):
        duty = clip((angle_ref - self.angle) * .085 - self.omega * .019, -.65, .65)
        error = temp_ref - self.temp
        return duty, error, .085 * error + self.integral

    def snapshot(self, angle_ref, temp_ref):
        duty, _, raw = self.command(angle_ref, temp_ref)
        return Sample(self.angle, self.temp, self.omega, 100*duty, 100*clip(raw, 0, .8), 100*self.delay[0])

    def step(self, angle_ref, temp_ref):
        duty, error, raw = self.command(angle_ref, temp_ref)
        self.omega += DT * (870 * duty - 5.0 * self.omega)
        self.angle += DT * self.omega
        if (raw < .8 and error > 0) or (raw > 0 and error < 0):
            self.integral = clip(self.integral + .0035 * error * DT, 0, .8)
        self.delay.append(clip(raw, 0, .8))
        delayed_duty = self.delay.popleft()
        equilibrium = AMBIENT + THERMAL_GAIN * delayed_duty
        self.temp += (equilibrium - self.temp) * (1 - exp(-DT / THERMAL_TAU))

    def update(self, time, track):
        # A fixed-rate model keeps response independent of render FPS.
        while self.elapsed + DT <= time + 1e-8:
            self.step(*references(*track.controller_input(self.elapsed % track.duration)))
            self.elapsed = round(self.elapsed + DT, 8)
        return self.snapshot(*references(*track.controller_input(time % track.duration)))


class ProfileTwin:
    label = "SIMULINK PLAYBACK"

    def __init__(self, path, track, duration=None):
        metadata = json.loads(path.with_suffix('.json').read_text(encoding='utf-8-sig'))
        version = metadata.get('version')
        if metadata.get('track_sha256') != track.digest or version not in (1, MODEL_VERSION):
            raise ValueError('the profile does not match this audio and interface version')
        if metadata.get('nominal_bpm') != track.nominal_bpm:
            raise ValueError('the profile uses a different tempo source')
        self.version = version
        self.label = {'simulink':'SIMULINK PLAYBACK','matlab':'MATLAB PLAYBACK'}.get(
            metadata.get('backend'),'MODEL PROFILE PLAYBACK')
        with path.open(newline='', encoding='utf-8-sig') as file:
            reader = csv.DictReader(file)
            fields = PROFILE_FIELDS if version == MODEL_VERSION else PROFILE_FIELDS[:2]
            columns = ('time_s', *fields)
            if not set(columns).issubset(reader.fieldnames or []):
                raise ValueError(f'the profile needs {", ".join(columns)}')
            rows = [tuple(float(r[key]) for key in columns) for r in reader]
        if len(rows) < 2 or any(not all(map(isfinite, row)) for row in rows):
            raise ValueError('the profile must contain finite samples')
        self.time, *self.series = np.asarray(rows).T
        coverage = duration if duration is not None else track.duration
        if self.time[0] != 0 or np.any(np.diff(self.time) <= 0) or self.time[-1] < coverage - DT:
            raise ValueError(f'the profile must cover the level from zero to {coverage:.1f} s with increasing times')

    def update(self, time, track):
        if self.version == 1:
            time %= track.duration
        sample_index = min(len(self.time)-1, max(0, int(np.searchsorted(self.time,time,side='right')-1)))
        continuous = [float(np.interp(time,self.time,values)) for values in self.series[:3]]
        duties = [float(values[sample_index]) for values in self.series[3:]]
        return Sample(*continuous,*duties)


def export_inputs(track, path, duration=None):
    duration = track.duration if duration is None else duration
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', newline='', encoding='utf-8') as file:
        writer = csv.writer(file)
        writer.writerow(('time_s','pitch_hz','bpm','angle_ref_deg','temp_ref_c','bpm_estimated','tempo_peak_corr'))
        for index in range(int(np.ceil(duration / DT)) + 1):
            time = round(index * DT, 8)
            position = time % track.duration
            pitch,bpm = track.controller_input(position)
            _,estimated_bpm = track.at(position)
            evidence,_ = track.diagnostics(position)
            angle, temp = references(pitch, bpm)
            writer.writerow([f'{value:.6f}' for value in (time,pitch,bpm,angle,temp,estimated_bpm,evidence)])
    path.with_suffix('.json').write_text(json.dumps({
        'track_sha256':track.digest,'version':MODEL_VERSION,'sample_time_s':DT,'duration_s':duration,
        'nominal_bpm':track.nominal_bpm,'tempo_input_source':'artist_nominal' if track.nominal_bpm is not None else 'estimated',
    }, indent=2), encoding='utf-8')
