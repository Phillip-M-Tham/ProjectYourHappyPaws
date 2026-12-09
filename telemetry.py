"""Engineering outputs from one game run."""
import csv
from dataclasses import dataclass, fields
from datetime import datetime, timezone
import json
from math import fsum, sqrt
from uuid import uuid4


@dataclass(frozen=True)
class Reading:
    elapsed_s: float
    model_time_s: float
    song_time_s: float
    song_loop: int
    clock_source: str
    pitch_hz: float | None
    pitch_voiced: int
    tempo_estimated_bpm: float
    tempo_control_bpm: float
    artist_nominal_bpm: int | None
    tempo_peak_corr: float
    tempo_fallback_weight: float
    angle_ref_deg: float
    angle_deg: float
    angle_error_deg: float
    angular_velocity_deg_s: float | None
    motor_duty_pct: float | None
    temp_ref_c: float
    temp_c: float
    temp_error_c: float
    heater_command_pct: float | None
    heater_delayed_duty_pct: float | None
    scroll_px_s: float
    distance_px: float
    progress_pct: float
    player_y_px: float
    manual_input: float
    motor_drift_px_s: float
    treats: int
    state: str
    temp2_c: float | None = None
    motor_encoder_counts: float | None = None
    motor_y_source: str | None = None


def rms(values):
    return sqrt(fsum(v*v for v in values)/len(values)) if values else None


def summary(readings):
    motor_commands = [abs(r.motor_duty_pct) for r in readings if r.motor_duty_pct is not None]
    heater_commands = [r.heater_command_pct for r in readings if r.heater_command_pct is not None]
    report = {
        'samples':len(readings),
        'angle_tracking_rmse_deg':rms([r.angle_error_deg for r in readings]),
        'temp_tracking_rmse_c':rms([r.temp_error_c for r in readings]),
        'peak_abs_angle_error_deg':max(abs(r.angle_error_deg) for r in readings),
        'peak_abs_temp_error_c':max(abs(r.temp_error_c) for r in readings),
        'peak_abs_motor_duty_pct':max(motor_commands,default=None),
        'peak_heater_command_pct':max(heater_commands,default=None),
        'min_temp_c':min(r.temp_c for r in readings),
        'max_temp_c':max(r.temp_c for r in readings),
        'min_scroll_px_s':min(r.scroll_px_s for r in readings),
        'max_scroll_px_s':max(r.scroll_px_s for r in readings),
        'finish_progress_pct':readings[-1].progress_pct,
        'treats':readings[-1].treats,
    }
    if any(r.motor_y_source is not None for r in readings):
        counts = [r.motor_encoder_counts for r in readings if r.motor_encoder_counts is not None]
        report.update(
            min_motor_encoder_counts=min(counts, default=None),
            max_motor_encoder_counts=max(counts, default=None),
            motor_encoder_y_samples=sum(r.motor_y_source == 'encoder' for r in readings),
        )
    return report


def save_run(folder, readings, metadata):
    folder.mkdir(parents=True,exist_ok=True)
    now = datetime.now(timezone.utc)
    name = now.strftime('run-%Y%m%d-%H%M%S-%fZ')+'-'+uuid4().hex[:6]
    csv_path,json_path = (folder/f'{name}.{suffix}' for suffix in ('csv','json'))
    pending_csv = csv_path.with_suffix('.csv.tmp')
    pending_json = json_path.with_suffix('.json.tmp')
    mixed = metadata.get('heater_source') == 'arduino_tclab'
    motor_trace = any(r.motor_y_source is not None for r in readings)
    optional = {'temp2_c': mixed, 'motor_encoder_counts': motor_trace, 'motor_y_source': motor_trace}
    headings = [field.name for field in fields(Reading) if optional.get(field.name, True)]
    try:
        with pending_csv.open('x',newline='',encoding='utf-8') as file:
            writer = csv.writer(file)
            writer.writerow(headings)
            for item in readings:
                row = [getattr(item,h) for h in headings]
                writer.writerow([f'{v:.6f}' if isinstance(v,float) else v for v in row])
        version = 4 if motor_trace else (3 if mixed else 2)
        report = {'schema_version':version,'recorded_utc':now.isoformat(),'simulated':True,
                  **metadata,'summary':summary(readings)}
        pending_json.write_text(json.dumps(report,indent=2,allow_nan=False)+'\n',encoding='utf-8')
        pending_json.replace(json_path)
        pending_csv.replace(csv_path)
    except (OSError,ValueError):
        pending_csv.unlink(missing_ok=True)
        pending_json.unlink(missing_ok=True)
        if not csv_path.exists():
            json_path.unlink(missing_ok=True)
        raise
    return csv_path
