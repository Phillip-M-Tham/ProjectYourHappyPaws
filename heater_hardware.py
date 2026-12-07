"""Start the MATLAB temperature controller and exchange local session data."""
from dataclasses import dataclass
from math import isfinite
import os
from pathlib import Path
from shutil import which
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic


TEMP_LIMIT_C = 38.0


@dataclass(frozen=True)
class HeaterReading:
    sequence: int
    temp_c: float
    temp2_c: float
    duty_pct: float
    fault: bool


def matlab_executable():
    configured = os.environ.get('MATLAB_EXE')
    if configured:
        return configured
    installed = which('matlab')
    if installed:
        return installed
    releases = Path(os.environ.get('ProgramFiles', 'C:/Program Files')) / 'MATLAB'
    for release in sorted(releases.glob('R*'), reverse=True):
        candidate = release / 'bin' / 'matlab.exe'
        if candidate.is_file():
            return str(candidate)
    raise FileNotFoundError('MATLAB was not found. Set MATLAB_EXE to its executable.')


class HardwareHeater:
    def __init__(self, root, port, armed=False):
        self.directory = TemporaryDirectory(prefix='paws-tclab-', ignore_cleanup_errors=True)
        self.folder = Path(self.directory.name)
        self.armed = armed
        self.start_time = monotonic()
        self.next_read = self.next_write = 0
        self.command_sequence = 0
        self.last_enabled = False
        self.received = 0
        self.latest = None
        self.status = 'Starting MATLAB'
        self.log_path = self.folder / 'matlab.log'
        self.process = None
        try:
            self.write_command(False, 25)
            env = dict(os.environ, PAWS_HEATER_SESSION=str(self.folder), PAWS_HEATER_PORT=port,
                       PAWS_MODELS=str(root / 'Models'))
            flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
            startup = ['-wait'] if os.name == 'nt' else []
            with self.log_path.open('wb') as log:
                self.process = subprocess.Popen(
                    [matlab_executable(), *startup, '-batch', "addpath(getenv('PAWS_MODELS')); heaterBridge"],
                    stdout=log, stderr=subprocess.STDOUT, env=env, creationflags=flags)
        except BaseException:
            self.directory.cleanup()
            raise

    def write_command(self, mode, target):
        self.command_sequence += 1
        pending = self.folder / 'command.pending'
        pending.write_text(f'{self.command_sequence} {mode:d} {target:.3f}\n', encoding='ascii')
        pending.replace(self.folder / 'command.txt')

    def reading(self):
        if self.latest and monotonic() - self.received < 1.6 and self.process.poll() is None:
            return self.latest
        return None

    def update(self, playing, target):
        now = monotonic()
        if self.process.poll() is not None:
            self.armed = False
            self.status = 'MATLAB connection stopped. See Logs.'
            return
        if now >= self.next_read:
            self.next_read = now + .10
            try:
                raw = (self.folder / 'sample.txt').read_text(encoding='ascii').split()
                sequence, t1, t2, duty, fault = map(float, raw)
                if not all(map(isfinite, (sequence, t1, t2, duty, fault))) or not 0 <= duty <= 80 or fault not in (0, 1):
                    raise ValueError('Invalid sample')
                if self.latest is None or sequence > self.latest.sequence:
                    self.latest = HeaterReading(int(sequence), t1, t2, duty, bool(fault))
                    self.received = now
            except (OSError, ValueError):
                pass
        reading = self.reading()
        if reading and reading.fault:
            self.armed = False
            self.status = 'Sensor or temperature limit. Q1 off.'
        elif reading is None and self.latest is not None:
            self.armed = False
            self.status = 'Temperature data stale. Q1 disabled.'
        elif reading:
            self.status = 'Q1 enabled' if playing and self.armed else 'Q1 off'
        elif now - self.start_time > 15:
            self.status = 'Still starting MATLAB and connecting to Uno'
        enabled = bool(playing and self.armed and reading and not reading.fault)
        if now >= self.next_write or enabled != self.last_enabled:
            self.next_write = now + .20
            try:
                self.write_command(enabled, target)
                self.last_enabled = enabled
            except OSError:
                # MATLAB stops authorizing heat once the heartbeat stops arriving.
                self.status = 'MATLAB heartbeat unavailable'

    def close(self, log_folder):
        # A final disable request gives MATLAB a chance to send STOP. If MATLAB
        # has already stopped responding, the firmware times out independently.
        try:
            self.write_command(-1, 25)
        except OSError:
            pass
        try:
            self.process.wait(timeout=3.5)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        log_folder.mkdir(parents=True, exist_ok=True)
        if self.log_path.exists():
            (log_folder / 'heater-matlab.log').write_bytes(self.log_path.read_bytes())
        self.directory.cleanup()
