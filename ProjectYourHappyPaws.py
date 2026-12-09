"""Run the RAS 550 Project Your Happy Paws game."""
import argparse
from collections import deque
from dataclasses import replace
from io import BytesIO
from math import ceil
import os
from pathlib import Path
from time import monotonic
import wave
from UnoMotor import Motor

os.environ.setdefault('PYGAME_HIDE_SUPPORT_PROMPT', '1')
import pygame as pg

from audio import analyzeSong, find_wave, read_wave_bytes, wave_name
from heater_hardware import HardwareHeater, TEMP_LIMIT_C
from levels import HEIGHT, ROOT, TILE, WIDTH, load_levels
from telemetry import Reading, rms, save_run
from twins import AMBIENT, DT, LiveTwin, ProfileTwin, clip, export_inputs, references, scroll_speed

SONGS = ROOT / 'Levels' / 'Songs'
WHITE = '#f5f1e9'
MUTED = '#bcb2c8'
INK = '#171323'
PANEL = '#211932'
PURPLE = '#c9a8ff'
GOLD = '#f6bf75'
START_X = 180
LOG_INTERVAL_S = .10
MOTOR_TRAVEL_PX = 180
MOTOR_Y_RATE_PX_S = 300
WARMUP_MARGIN_C = 1.0
WARMUP_TIMEOUT_S = 240.0
CUSTOM_PAGE_SIZE = 10


def last_christmas_path():
    return next((p for p in SONGS.glob('*.wav') if p.stem.lower().replace('_',' ').replace('-',' ') in
                 ('last christmas','wham  last christmas','wham!  last christmas')), None)


def use_catalog_tempo(track,level):
    if level and track.digest==level.song_sha256:
        return replace(track,nominal_bpm=level.bpm)
    return track


class Game:
    def __init__(self, smoke=False, heater=None, simulate_motor=False):
        self.screen = pg.display.set_mode((WIDTH, HEIGHT))
        caption = 'TCLab Hardware' if heater else 'RAS 550 Final'
        pg.display.set_caption(f'Project Your Happy Paws | {caption}')
        self.smoke = smoke
        self.heater = heater
        self.temp_ref = 25.0
        self.clock = pg.time.Clock()
        #load levels default uses the packaged catalog, gauntlet mode runs a guantlet catalog
        self.levels = load_levels()
        self.gauntlet_levels = load_levels('gauntlet_catalog.json')
        self.font_path = ROOT/'Fonts'/'PressStart2P-Regular.ttf'
        self.fonts = {}
        self.background = self.image('MainMenu/BackgroundPic.png', (WIDTH, HEIGHT))
        self.brick = self.image('Level/Bricks.png', (TILE, TILE))
        self.hazard = self.make_hazard()
        self.hazard_down = pg.transform.flip(self.hazard,False,True)
        self.coin = self.make_coin()
        self.finish_tile = self.make_finish()
        self.footer = pg.Surface((WIDTH,34),pg.SRCALPHA)
        self.footer.fill((20,14,30,220))
        raw_cat = self.image('Chars/char1.png')
        self.cat = pg.transform.smoothscale(raw_cat.subsurface(raw_cat.get_bounding_rect()), (100, 70))
        self.controller = None
        self.axis_previous = 0
        self.bind_controller()
        self.scene = 'main'
        self.running = True
        self.selected = self.level_index = 0
        self.mode = 'gauntlet'
        self.live_data = False
        self.audio_ok = pg.mixer.get_init() is not None
        self.music_buffer = None
        self.volume = .55
        self.song_choice = 'demo'
        self.prefer_profile = True
        self.tracks = {}
        self.notice = ''
        self.status = ''
        self.track = None
        self.history = deque(maxlen=100)
        self.log = []
        self.pause_button = pg.Rect(WIDTH-243, 14, 93, 32)
        self.live_button = pg.Rect(WIDTH-138, 14, 121, 32)
        self.encoder_origin = None
        self.encoder_has_moved = False
        self.motor_feedback = False
        self.motor = None
        self.hardware_motor = False
        if simulate_motor:
            print('Motor simulation selected.')
        else:
            try:
                self.motor = Motor()
                self.hardware_motor = True
                print('Real Uno motor connected.')
            except Exception as err:
                print(f'Uno motor unavailable; using digital twin: {err}')

    def image(self, path, size=None):
        surface = pg.image.load(str(ROOT/'Pics'/path)).convert_alpha()
        return pg.transform.scale(surface,size) if size else surface

    def make_hazard(self):
        tile = self.brick.copy()
        art = ROOT/'Pics'/'Level'/'Hazard.png'
        if art.exists():
            pg.draw.rect(tile, '#eeb27a', (0,0,TILE,TILE), 2)
            tile.blit(self.image('Level/Hazard.png', (TILE, TILE)), (0,0))
        else:
            pg.draw.rect(tile, '#f8bc78', (0,0,TILE,TILE), 3)
            for x in (6,18,30):
                pg.draw.polygon(tile, '#421c28', [(x-4,22),(x,11),(x+4,22)])
                pg.draw.rect(tile, '#ffdc96', (x-1, 14, 2, 6))
        return tile

    def make_coin(self):
        tile = pg.Surface((TILE,TILE), pg.SRCALPHA)
        art = ROOT/'Pics'/'Level'/'Treat.png'
        if art.exists():
            tile.blit(self.image('Level/Treat.png', (27,27)), (5,5))
        else:
            for box,color in [((9,13,18,10),'#a65742'),((12,9,12,18),GOLD),((15,12,6,12),'#fff1bc')]:
                pg.draw.rect(tile,color,box)
        return tile

    @staticmethod
    def make_finish():
        tile = pg.Surface((24, TILE),pg.SRCALPHA)
        for x in range(4):
            for y in range(6):
                pg.draw.rect(tile,'#88e8ce' if (x+y)%2 else '#2d5860',(x*6,y*6,6,6))
        return tile

    def bind_controller(self):
        if not self.controller and pg.joystick.get_count():
            self.controller = pg.joystick.Joystick(0)
            self.controller.init()

    def font(self, size, pixel=True):
        key = size,pixel
        if key not in self.fonts:
            self.fonts[key] = pg.font.Font(str(self.font_path) if pixel else None, size)
        return self.fonts[key]

    def text(self, value, size, x, y, color=WHITE, center=False, pixel=True, max_width=None):
        font = self.font(size,pixel)
        value = str(value)
        if max_width is not None and font.size(value)[0] > max_width:
            while value and font.size(value+'...')[0] > max_width:
                value = value[:-1]
            value += '...'
        surface = font.render(value, True, color)
        rect = surface.get_rect(center=(x,y) if center else (0,0))
        if not center:
            rect.topleft = x,y
        self.screen.blit(surface,rect)

    def go(self, scene):
        self.scene = scene
        self.selected = 0

    def level_select(self):
        self.mode = 'single'
        self.go('levels')

    def custom_select(self):
        self.mode = 'custom'
        folder = SONGS/'Custom'
        course = next((level for level in self.levels if level.number == 4), self.levels[0])
        paths = sorted((path for path in folder.glob('*')
                        if path.suffix.lower() == '.wav' and path.is_file()),
                       key=lambda path: path.name.casefold())
        self.custom_levels = [
            replace(course, number=index, name=path.stem, bpm=None, seconds=None,
                    song=path.relative_to(SONGS).as_posix(), song_sha256=None)
            for index,path in enumerate(paths,1)
        ]
        self.custom_page = 0
        self.notice = '' if paths else 'Add WAV files to Levels/Songs/Custom'
        self.go('custom')

    def custom_page_move(self, direction):
        self.custom_page += direction
        self.go('custom')

    def selected_level(self):
        if self.mode == 'gauntlet':
            return self.gauntlet_levels[self.level_index]
        if self.mode == 'custom':
            return self.custom_levels[self.level_index]
        return self.levels[self.level_index]

    def choose_character(self, index=None):
        if index is None:
            self.mode, self.level_index = 'gauntlet', 0
        else:
            self.level_index = index
        self.go('character')

    def songs_option(self):
        if self.song_choice == 'last_christmas':
            self.song_choice = 'demo'
            self.notice = 'Level soundtrack selected.'
        elif last_christmas_path():
            self.song_choice = 'last_christmas'
            self.notice = 'Last Christmas selected.'
        else:
            self.notice = 'Add Last Christmas.wav to Levels/Songs. See README.'

    def change_volume(self):
        self.volume = {0:.30, .30:.55, .55:.80, .80:0}[self.volume]
        if self.audio_ok:
            pg.mixer.music.set_volume(self.volume)

    def change_model(self):
        self.prefer_profile = not self.prefer_profile

    def entries(self):
        if self.scene == 'main':
            return [('Start Game', lambda:self.go('mode')), ('Options',lambda:self.go('options')), ('Quit',self.quit)]
        if self.scene == 'mode':
            return [('Gauntlet',self.choose_character), ('Level Select',self.level_select),
                    ('Custom Songs',self.custom_select), ('Back',self.back)]
        if self.scene == 'character':
            return [('Elsa',self.start_level), ('Back',self.back)]
        if self.scene == 'levels':
            return [(f'{l.number:02d} {l.name}',lambda i=i:self.choose_character(i)) for i,l in enumerate(self.levels)] + [('Back',self.back)]
        if self.scene == 'custom':
            start = self.custom_page * CUSTOM_PAGE_SIZE
            end = start + CUSTOM_PAGE_SIZE
            entries = [(level.name,lambda i=i:self.choose_character(i))
                       for i,level in enumerate(self.custom_levels[start:end],start)]
            if start:
                entries.append(('Previous Page',lambda:self.custom_page_move(-1)))
            if end < len(self.custom_levels):
                entries.append(('Next Page',lambda:self.custom_page_move(1)))
            return entries + [('Back',self.back)]
        if self.scene == 'options':
            return [(f'Music volume  {int(self.volume*100)}%',self.change_volume),
                    ('Use '+('Level soundtrack' if self.song_choice!='demo' else 'Last Christmas'),self.songs_option),
                    ('Twin  '+('Auto' if self.prefer_profile else 'Live simulation'),self.change_model), ('Back',self.back)]
        if self.scene == 'warmup':
            return [('Start Now',self.begin_play), ('Cancel',self.leave_level)]
        if self.scene == 'paused':
            return [('Resume',self.pause), ('Restart',self.start_level), ('Main Menu',self.leave_level)]
        if self.scene == 'crashed':
            return [('Retry',self.start_level), ('Main Menu',self.leave_level)]
        if self.scene == 'complete' and self.mode=='gauntlet' and self.level_index+1 < len(self.gauntlet_levels):
            return [('Next Level',self.next_level), ('Replay',self.start_level), ('Main Menu',self.leave_level)]
        if self.scene == 'complete':
            return [('Replay',self.start_level), ('Main Menu',self.leave_level)]
        return []

    def next_level(self):
        self.level_index += 1
        self.start_level()

    def back(self):
        if self.scene == 'play':
            self.pause()
        elif self.scene == 'paused':
            self.pause()
        elif self.scene in ('warmup','crashed','complete'):
            self.leave_level()
        else:
            self.notice = ''
            if self.scene == 'character':
                self.go({'single':'levels','custom':'custom','gauntlet':'mode'}[self.mode])
            else:
                self.go('mode' if self.scene in ('levels','custom') else 'main')

    def quit(self):
        self.running = False

    def leave_level(self):
        self.stop_music()
        self.notice = ''
        self.go('main')

    def stop_music(self):
        if self.audio_ok:
            pg.mixer.music.stop()
            pg.mixer.music.unload()
        self.music_buffer = None

    def pause(self):
        resume = self.scene == 'paused'
        self.go('play' if resume else 'paused')
        if self.audio_ok:
            pg.mixer.music.unpause() if resume else pg.mixer.music.pause()

    def start_level(self):
        self.level = self.selected_level()
        first_choice = last_christmas_path() if self.mode!='custom' and self.song_choice=='last_christmas' else None
        song_path = find_wave(first_choice or SONGS/self.level.song)
        try:
            key = song_path, song_path.stat().st_mtime_ns
            if key not in self.tracks:
                name = 'Last Christmas' if first_choice else self.level.name
                self.tracks[key] = analyzeSong(song_path,name)
            self.track = use_catalog_tempo(self.tracks[key],None if first_choice else self.level)
        except (OSError,EOFError,ValueError,wave.Error) as err:
            self.notice = str(err) or f'{song_path.name} is not a complete PCM WAV.'
            return
        self.twin = LiveTwin()
        self.status = ''
        self.artist_bpm = self.track.nominal_bpm
        self.planned_seconds = self.track.duration if self.mode == 'custom' else self.level.seconds
        candidate = ROOT/'Profiles'/f'{Path(wave_name(song_path)).stem}.csv'
        if self.prefer_profile and candidate.exists():
            try:
                self.twin = ProfileTwin(candidate,self.track,self.planned_seconds)
            except (OSError,ValueError,KeyError,TypeError) as err:
                self.status = f'Profile skipped: {err}'
        if self.heater and self.heater.armed:
            _, song_target = references(*self.track.controller_input(0))
            self.temp_ref = min(TEMP_LIMIT_C, song_target)
            measured = self.heater.reading()
            if measured is None or measured.temp_c < self.temp_ref - WARMUP_MARGIN_C:
                self.stop_music()
                self.notice = ''
                self.warmup_started = monotonic()
                self.go('warmup')
                return
        self.begin_play()

    def update_heater(self):
        self.heater.update(self.running and self.scene in ('warmup','play'), self.temp_ref)
        if not self.running or self.scene != 'warmup':
            return
        measured = self.heater.reading()
        if not self.heater.armed:
            self.leave_level()
        elif measured and not measured.fault and measured.temp_c >= self.temp_ref - WARMUP_MARGIN_C:
            self.begin_play()
        elif monotonic() - self.warmup_started >= WARMUP_TIMEOUT_S:
            self.heater.armed = False
            self.heater.update(False,self.temp_ref)
            self.leave_level()
            self.notice = 'Warmup timed out. Check heater power and restart Temperature Control.'

    def begin_play(self):
        self.play_x,self.player_y = self.level.spawn
        self.player_x = self.play_x
        self.manual_y = self.player_y
        self.motor_y_offset = self.motor_drift = 0.0
        self.elapsed = self.model_time = 0.0
        self.next_log = LOG_INTERVAL_S
        self.collected = set()
        self.history.clear()
        self.log.clear()
        self.last_heater_sequence = None
        self.live_data = self.heater is not None
        self.notice = ''
        if self.audio_ok:
            try:
                self.stop_music()
                song_path = self.track.path
                if song_path.suffix == '.gz':
                    self.music_buffer = BytesIO(read_wave_bytes(song_path))
                    pg.mixer.music.load(self.music_buffer, 'wav')
                else:
                    pg.mixer.music.load(str(song_path))
                pg.mixer.music.set_volume(self.volume)
                loops = max(0,ceil((self.planned_seconds or self.track.duration)/self.track.duration)-1)
                pg.mixer.music.play(loops)
            except (pg.error,OSError,EOFError) as err:
                self.audio_ok = False
                self.music_buffer = None
                self.status = f'Audio unavailable: {err}'
        elif not self.status:
            self.status = 'Audio device unavailable. Running with the song analysis clock.'
        self.read_signals(0)
        self.go('play')
        self.capture('game_clock',0)

    def read_signals(self, time):
        # A finish line may be rounded up by one tile. Hold the final in-song sample
        # while the player reaches it instead of reporting an extra audio loop.
        self.signal_time = min(time,self.planned_seconds-DT) if self.planned_seconds else time
        self.song_loop,self.song_time = divmod(self.signal_time,self.track.duration)
        self.pitch,self.bpm = self.track.at(self.song_time)
        _,self.control_bpm = self.track.controller_input(self.song_time)
        self.tempo_evidence,self.tempo_fallback = self.track.diagnostics(self.song_time)
        self.angle_ref,self.temp_ref = references(self.pitch,self.control_bpm)
        self.sample = self.twin.update(self.signal_time,self.track)
        temperature = self.sample.temp
        if self.heater is not None:
            self.temp_ref = min(TEMP_LIMIT_C, self.temp_ref)
            measured = self.heater.reading()
            temperature = measured.temp_c if measured else None
            self.sample = replace(self.sample, temp=temperature,
                                  heater_command=measured.duty_pct if measured else None,
                                  heater_delayed=None)
        self.scroll_speed = scroll_speed(self.level.speed, AMBIENT if temperature is None else temperature)
        if self.hardware_motor:
            self.motor_actual = self.motor.update(self.angle_ref)
            if self.motor_actual is not None:
                if self.encoder_origin is None:
                    self.encoder_origin = self.motor.encoder
                elif abs(self.motor.encoder - self.encoder_origin) >= 2:
                    self.encoder_has_moved = True
            self.motor_feedback = self.encoder_has_moved and self.motor_actual is not None
        else:
            self.motor_drift = -76 * clip(self.sample.angle / 24, -1, 1)

    def capture(self, clock_source, manual):
        measured = self.heater.reading() if self.heater is not None else None
        if self.heater is not None:
            if measured is None or measured.sequence == self.last_heater_sequence or self.sample.temp is None:
                return
            self.last_heater_sequence = measured.sequence
        encoder = motor_y_source = None
        if self.hardware_motor:
            if self.motor_actual is not None:
                encoder = self.motor.encoder
            motor_y_source = 'encoder' if self.motor_feedback else 'simulation'
        distance = self.player_x-self.play_x
        point = Reading(
            self.elapsed,self.signal_time,self.song_time,int(self.song_loop),clock_source,
            self.pitch or None,int(self.pitch>0),self.bpm,self.control_bpm,self.artist_bpm,
            self.tempo_evidence,self.tempo_fallback,
            self.angle_ref,self.sample.angle,self.angle_ref-self.sample.angle,self.sample.angular_velocity,
            self.sample.motor_duty,self.temp_ref,self.sample.temp,self.temp_ref-self.sample.temp,
            self.sample.heater_command,self.sample.heater_delayed,self.scroll_speed,distance,
            100*distance/(self.level.finish-self.play_x),self.player_y,manual,self.motor_drift,
            len(self.collected),self.scene,measured.temp2_c if measured else None,
            motor_encoder_counts=encoder, motor_y_source=motor_y_source)
        self.history.append(point)
        self.log.append(point)

    def tick(self, dt, manual=0.0):
        if self.scene != 'play':
            return
        self.elapsed += dt
        song_timed = self.mode in ('gauntlet','custom')
        song_end = self.planned_seconds or self.track.duration
        use_custom_playback = self.mode == 'custom' and self.audio_ok and not self.smoke
        audio_finished = use_custom_playback and not pg.mixer.music.get_busy()
        mixer_ms = pg.mixer.music.get_pos() if self.audio_ok and not self.smoke else -1
        # Reject clock discontinuities while SDL is starting or resuming.
        use_audio_clock = mixer_ms>=0 and abs(mixer_ms/1000-self.elapsed)<.25
        time = mixer_ms/1000 if use_audio_clock else self.elapsed
        clock_source = 'audio_transport' if use_audio_clock else 'game_clock'
        if audio_finished:
            time = song_end
            clock_source = 'audio_end'
        if time<self.model_time:
            clock_source = 'monotone_hold'
        self.model_time = max(self.model_time,time)
        self.read_signals(self.model_time)
        song_finished = audio_finished if use_custom_playback else self.model_time >= song_end
        self.player_x = min(self.level.finish, self.player_x + self.scroll_speed*dt)
        reached_finish = self.player_x >= self.level.finish
        if song_timed and reached_finish and not song_finished:
            self.player_x = self.play_x
        top, bottom = TILE+25, HEIGHT-TILE-25
        if self.hardware_motor:
            previous_offset = self.motor_y_offset
            offset_angle = self.motor_actual if self.motor_feedback else clip(self.sample.angle / 24, -1, 1)
            offset_step = MOTOR_Y_RATE_PX_S * dt
            self.motor_y_offset += clip(-MOTOR_TRAVEL_PX*offset_angle - previous_offset, -offset_step, offset_step)
            if manual:
                self.manual_y = clip(self.player_y + manual*312*dt, top, bottom) - previous_offset
            self.motor_drift = (self.motor_y_offset - previous_offset) / dt if dt else 0.0
            self.player_y = clip(self.manual_y + self.motor_y_offset, top, bottom)
        else:
            self.player_y = clip(self.player_y+(manual*312+self.motor_drift)*dt, top, bottom)
        p = pg.Rect(round(self.player_x)-36,round(self.player_y)-23,72,46)
        for tile,x,y in self.level.view(p.left,p.right,p.top,p.bottom):
            box = pg.Rect(x*TILE,y*TILE,TILE,TILE)
            if tile=='*':
                if p.colliderect(box.inflate(-12,-12)):
                    self.collected.add((x,y))
            elif p.colliderect(box):
                self.stop_music()
                self.go('crashed')
                break
        finished = song_finished if song_timed else reached_finish
        if self.scene == 'play' and finished:
            self.stop_music()
            self.go('complete')
        if self.elapsed+1e-8>=self.next_log or self.scene!='play':
            self.capture(clock_source,manual)
            self.next_log += LOG_INTERVAL_S

    def menu_rects(self):
        items = self.entries()
        if self.scene in ('levels','custom'):
            return [(pg.Rect(174+(i%2)*471,205+(i//2)*61,450,50),label,action)
                    for i,(label,action) in enumerate(items)]
        ys = {'main':(360,450,540),'mode':(330,405,480,555),'character':(390,465)}
        centers = ys.get(self.scene,tuple(310+66*i for i in range(len(items))))
        return [(pg.Rect(WIDTH//2-250,y-28,500,56),label,action) for y,(label,action) in zip(centers,items)]

    def activate(self,index=None):
        entries = self.entries()
        if entries:
            index = self.selected if index is None else index
            entries[index][1]()

    def navigate(self,delta):
        count = len(self.entries())
        if count:
            self.selected = (self.selected+delta)%count

    def save_log(self):
        if not self.log:
            return
        meta = {'model_source':self.twin.label,'profile_version':getattr(self.twin,'version',None),
                'level':self.level.number,'level_name':self.level.name,'run_state':self.scene,
                'song_file':wave_name(self.track.path),'track_sha256':self.track.digest,
                'wav_duration_s':self.track.duration,'planned_course_duration_s':self.planned_seconds,
                'nominal_log_sample_s':LOG_INTERVAL_S,'model_sample_s':DT,
                'artist_nominal_bpm':self.artist_bpm,
                'tempo_input_source':'artist_nominal' if self.artist_bpm is not None else 'estimated'}
        if self.motor_feedback:
            meta.update(simulated=False, motor_source='arduino_uno')
        if self.heater is not None:
            meta.update(simulated=False, heater_source='arduino_tclab',
                        nominal_log_sample_s=.5)
            meta.setdefault('motor_source', 'simulation')
        try:
            path = save_run(ROOT/'Logs',self.log,meta)
            self.status = f'Saved CSV + JSON in Logs/{path.stem}'
        except (OSError,ValueError) as err:
            self.status = f'Save failed: {err}'
        self.notice = self.status

    def events(self, events):
        for e in events:
            if e.type==pg.QUIT:
                self.quit()
            elif e.type==pg.JOYDEVICEADDED:
                self.bind_controller()
            elif e.type==pg.JOYDEVICEREMOVED and self.controller and e.instance_id==self.controller.get_instance_id():
                self.controller,self.axis_previous = None,0
                self.bind_controller()
            elif e.type==pg.KEYDOWN:
                if e.key==pg.K_ESCAPE:
                    self.back()
                elif self.scene=='play' and e.key in (pg.K_TAB,pg.K_F1):
                    self.live_data = not self.live_data
                elif e.key==pg.K_l and self.scene in ('play','paused','crashed','complete'):
                    self.save_log()
                elif e.key==pg.K_p and self.scene in ('play','paused'):
                    self.pause()
                elif e.key in (pg.K_RETURN,pg.K_KP_ENTER,pg.K_SPACE):
                    self.activate()
                elif e.key in (pg.K_UP,pg.K_w,pg.K_DOWN,pg.K_s):
                    row = -1 if e.key in (pg.K_UP,pg.K_w) else 1
                    self.navigate(row*(2 if self.scene in ('levels','custom') else 1))
                elif e.key in (pg.K_LEFT,pg.K_RIGHT):
                    self.navigate(-1 if e.key==pg.K_LEFT else 1)
            elif e.type in (pg.MOUSEMOTION,pg.MOUSEBUTTONDOWN):
                clicked = e.type==pg.MOUSEBUTTONDOWN and e.button==1
                for i,(rect,_,_) in enumerate(self.menu_rects()):
                    if rect.collidepoint(e.pos):
                        self.selected=i
                        if clicked:
                            self.activate(i)
                        break
                if clicked and self.scene=='play':
                    if self.live_button.collidepoint(e.pos):
                        self.live_data=not self.live_data
                    elif self.pause_button.collidepoint(e.pos):
                        self.pause()
            elif e.type==pg.JOYHATMOTION and self.scene!='play':
                x,y = e.value
                if x or y:
                    self.navigate(x or -y*(2 if self.scene in ('levels','custom') else 1))
            elif e.type==pg.JOYBUTTONDOWN:
                if e.button==0:
                    self.activate()
                elif e.button in (1,7):
                    self.back()
                elif e.button==3 and self.scene=='play':
                    self.live_data=not self.live_data

    def update_controller(self):
        y = self.controller.get_axis(1) if self.controller and self.controller.get_numaxes()>1 else 0
        zone = -1 if y<-.38 else 1 if y>.38 else 0
        if zone and not self.axis_previous:
            self.navigate(zone*(2 if self.scene in ('levels','custom') else 1))
        self.axis_previous = zone
        keys = pg.key.get_pressed()
        manual = int(keys[pg.K_DOWN] or keys[pg.K_s])-int(keys[pg.K_UP] or keys[pg.K_w])
        return manual or (y if abs(y)>.16 else 0)

    def menu(self):
        dark = self.scene in ('paused','crashed','complete')
        if dark:
            shade=pg.Surface((WIDTH,HEIGHT),pg.SRCALPHA)
            shade.fill((12,8,21,225))
            self.screen.blit(shade,(0,0))
        else:
            self.screen.blit(self.background,(0,0))
            shade=pg.Surface((WIDTH,HEIGHT),pg.SRCALPHA)
            shade.fill((20,12,24,90))
            self.screen.blit(shade,(0,0))
        header = {'main':'YOUR HAPPY PAWS','mode':'GAME MODE','options':'OPTIONS','levels':'LEVEL SELECT',
                  'custom':'CUSTOM SONGS',
                  'character':'CHOOSE CHARACTER','warmup':'HEATER WARMUP',
                  'paused':'PAUSED','crashed':'TRY AGAIN','complete':'LEVEL CLEAR'}
        self.text(header[self.scene],54 if self.scene=='main' else 38,WIDTH//2,103,center=True)
        if self.scene=='character':
            self.screen.blit(self.cat,self.cat.get_rect(center=(WIDTH/2,236)))
            self.text(self.selected_level().name,20,WIDTH//2,312,center=True,pixel=self.mode!='custom',max_width=WIDTH-80)
        elif self.scene in ('crashed','complete'):
            self.text(f'{len(self.collected)} treats   /   {self.elapsed:.1f} seconds',20,WIDTH//2,205,center=True)
        if self.scene=='warmup':
            self.text(f'{self.level.name}   |   Setpoint {self.temp_ref:.1f} °C',26,WIDTH//2,200,
                      center=True,pixel=False,max_width=WIDTH-80)
            self.text(f'Level starts at {self.temp_ref-WARMUP_MARGIN_C:.1f} °C',22,WIDTH//2,235,center=True,pixel=False)
        for i,(rect,label,_) in enumerate(self.menu_rects()):
            active=i==self.selected
            pg.draw.rect(self.screen,'#4a2f60' if active else INK,rect)
            pg.draw.rect(self.screen,PURPLE if active else '#62516e',rect,3 if active else 1)
            self.text(label,20 if self.scene in ('options','levels','custom') else 24,
                      *rect.center,center=True,pixel=self.scene!='custom',max_width=rect.width-30)
        footer=self.notice or 'Arrows + Enter / Click / Xbox A + B'
        if self.heater and not self.notice:
            measured = self.heater.reading()
            if measured:
                footer = (f'T1 {measured.temp_c:.2f} °C   |   T2 {measured.temp2_c:.2f} °C   |   '
                          f'Q1 {measured.duty_pct:.0f}%   |   {self.heater.status}')
            else:
                footer = self.heater.status
        pg.draw.rect(self.screen,INK,(0,665,WIDTH,55))
        self.text(footer,24,WIDTH//2,692,center=True,pixel=False)

    def draw_world(self):
        self.screen.fill('#100e18')
        view=self.player_x-START_X
        pg.draw.rect(self.screen,'#1a1325',(0,HEIGHT//2,WIDTH,HEIGHT//2))
        for tile,x,y in self.level.view(view,view+WIDTH):
            if tile=='*' and (x,y) in self.collected:
                continue
            image = {'1':self.brick,'X':self.hazard,'*':self.coin}[tile]
            if tile=='X' and y+1<len(self.level.tiles) and self.level.tiles[y+1][x] in '0*SF':
                image = self.hazard_down
            self.screen.blit(image,(round(x*TILE-view),y*TILE))
        if self.mode != 'custom' or self.scene == 'complete':
            goal = START_X if self.mode == 'custom' else round(self.level.finish-view)
            if -24<=goal<=WIDTH:
                for y in range(TILE,HEIGHT-TILE,TILE):
                    self.screen.blit(self.finish_tile,(goal,y))
        self.screen.blit(self.cat,self.cat.get_rect(center=(START_X,round(self.player_y))))
        pg.draw.rect(self.screen,INK,(0,0,WIDTH,67))
        self.text(f'{self.level.number:02d}  {self.level.name.upper()}',16,17,16,
                  pixel=self.mode!='custom',max_width=self.pause_button.left-35)
        self.text(f'TREATS {len(self.collected):02d}',13,18,42,GOLD)
        ratio=clip((self.player_x-self.play_x)/(self.level.finish-self.play_x),0,1)
        pg.draw.rect(self.screen,'#42354f',(236,47,270,6))
        pg.draw.rect(self.screen,PURPLE,(236,47,round(270*ratio),6))
        self.overlay_button(self.pause_button,'Pause')
        self.overlay_button(self.live_button,'Live Data',self.live_data)
        self.screen.blit(self.footer,(0,HEIGHT-34))
        self.text('UP DOWN / W S',13,17,HEIGHT-27)
        self.text(self.status or self.track.name,20,260,HEIGHT-26,color=MUTED,pixel=False,max_width=WIDTH-280)
        if self.live_data:
            self.panel()

    def overlay_button(self,rect,label,active=False):
        pg.draw.rect(self.screen,'#4a2f60' if active else PANEL,rect,border_radius=4)
        pg.draw.rect(self.screen,PURPLE if active else '#56416b',rect,1,border_radius=4)
        self.text(label,20,*rect.center,center=True,pixel=False)

    def chart(self,rect,cols,minimum,maximum):
        pg.draw.rect(self.screen,'#171020',rect,border_radius=4)
        plot = pg.Rect(rect.x,rect.y+4,rect.width-35,rect.height-8)
        for fraction in (0,.5,1):
            y=plot.y+round(fraction*(plot.height-1))
            pg.draw.line(self.screen,'#34283d',(plot.x,y),(plot.right,y))
            label=maximum-(maximum-minimum)*fraction
            self.text(f'{label:g}',14,plot.right+5,y-6,MUTED,pixel=False)
        if len(self.history)<2:
            return
        start=self.history[-1].elapsed_s-10
        rows=[row for row in self.history if row.elapsed_s>=start]
        if len(rows)<2:
            return
        for index,color in zip(cols,(MUTED,PURPLE)):
            points=[(plot.x+round(clip((r.elapsed_s-start)/10,0,1)*(plot.width-1)),
                     plot.bottom-1-round(clip((getattr(r,index)-minimum)/(maximum-minimum),0,1)*(plot.height-1)))
                    for r in rows]
            if index==cols[0]:
                for i in range(1,len(points),2):
                    pg.draw.line(self.screen,color,points[i-1],points[i],1)
            else:
                pg.draw.lines(self.screen,color,False,points,2)

    def panel_row(self, metrics, x, y):
        for i,(label,value) in enumerate(metrics):
            left=x+17+i*140
            self.text(label,17,left,y,MUTED,pixel=False)
            self.text(value,24,left,y+16,pixel=False)

    def panel(self):
        x=WIDTH-462
        bounds=pg.Rect(x,76,445,575)
        pg.draw.rect(self.screen,PANEL,bounds,border_radius=8)
        pg.draw.rect(self.screen,'#635176',bounds,1,border_radius=8)
        self.text('LIVE DATA',16,x+17,94,PURPLE)
        if self.motor_feedback:
            label = 'MOTOR ENCODER  /  TCLAB' if self.heater else 'MOTOR ENCODER'
        else:
            label = 'MOTOR SIM  /  TCLAB' if self.heater else self.twin.label
        self.text(label,18,x+236,96,MUTED,pixel=False)
        pitch=f'{self.pitch:.1f} Hz' if self.pitch else 'Unvoiced'
        self.panel_row((('SONG TIME',f'{self.song_time:.2f} s'),('PITCH',pitch),('EST. TEMPO',f'{self.bpm:.1f} BPM')),x,127)
        reference='author' if self.artist_bpm is not None else 'estimate'
        evidence=f'Control {self.control_bpm:.0f} BPM ({reference})   |   Tempo correlation {self.tempo_evidence:.2f}'
        if self.tempo_fallback>.01:
            evidence+=f'   |   Fallback {100*self.tempo_fallback:.0f}%'
        self.text(evidence,17,x+17,172,MUTED,pixel=False)

        self.text('Motor model angle [deg]' if self.hardware_motor else 'Motor angle [deg]',
                  22,x+17,205,PURPLE,pixel=False)
        self.panel_row((('TARGET',f'{self.angle_ref:+.2f}°'),('RESPONSE',f'{self.sample.angle:+.2f}°'),
                        ('ERROR',f'{self.angle_ref-self.sample.angle:+.2f}°')),x,229)
        self.chart(pg.Rect(x+17,269,411,42),('angle_ref_deg','angle_deg'),-28,28)
        if self.hardware_motor:
            encoder = self.motor.encoder if self.motor_actual is not None else None
            counts = self.format_signal(encoder,'+.0f',' counts')
            self.text(f'Encoder {counts}   |   Y offset {self.motor_y_offset:+.1f} px',20,x+17,319,pixel=False)
        else:
            velocity=self.format_signal(self.sample.angular_velocity,'+.1f','°/s')
            duty=self.format_signal(self.sample.motor_duty,'+.1f','%')
            self.text(f'Angular velocity {velocity}   |   Signed duty {duty}',20,x+17,319,pixel=False)

        measured = self.heater.reading() if self.heater else None
        temperature = (measured.temp_c if measured else None) if self.heater else self.sample.temp
        error = self.temp_ref-temperature if temperature is not None else None
        self.text('TCLab T1 [°C]  /  REALTIME' if self.heater else 'Heater temperature [°C]  /  SIM',
                  22,x+17,356,PURPLE,pixel=False)
        self.panel_row((('SETPOINT',f'{self.temp_ref:.2f} °C'),
                        ('T1 MEASURED' if self.heater else 'SIM TEMP',self.format_signal(temperature,'.2f',' °C')),
                        ('ERROR',self.format_signal(error,'+.2f',' °C'))),x,380)
        self.chart(pg.Rect(x+17,420,411,42),('temp_ref_c','temp_c'),15 if self.heater else 22,46)
        if self.heater:
            t2 = self.format_signal(measured.temp2_c if measured else None,'.2f',' °C')
            duty = self.format_signal(measured.duty_pct if measured else None,'.0f','%')
            self.text(f'T2 {t2}   |   Q1 PWM {duty}   |   Q2 off',20,x+17,470,pixel=False)
        else:
            command=self.format_signal(self.sample.heater_command,'.1f','%')
            delayed=self.format_signal(self.sample.heater_delayed,'.1f','%')
            self.text(f'Duty command {command}   |   Delayed input {delayed}',20,x+17,470,pixel=False)

        angle_error=self.format_signal(rms([point.angle_error_deg for point in self.history]),'.2f','°')
        temp_error=self.format_signal(rms([point.temp_error_c for point in self.history]),'.2f',' °C')
        self.text(f'Tracking RMS   {angle_error} motor   /   {temp_error} heater',20,x+17,513,pixel=False)
        self.text(f'Scroll {self.scroll_speed:.1f} px/s   |   Run {self.elapsed:.2f} s   |   Loop {int(self.song_loop)+1}',20,x+17,546,GOLD,pixel=False)
        footnote = self.heater.status if self.heater else 'Past 10 s   /   Dotted target   /   Solid model'
        self.text(footnote,18,x+17,585,MUTED,pixel=False)
        self.text('L  Export CSV + JSON',18,x+17,616,PURPLE,pixel=False)

    @staticmethod
    def format_signal(value, spec, unit):
        return f'{value:{spec}}{unit}' if value is not None else '--'

    def render(self):
        if self.scene in ('play','paused','crashed','complete'):
            self.draw_world()
        if self.scene!='play':
            self.menu()
        pg.display.flip()

    def run(self):
        while self.running:
            dt=min(.04,self.clock.tick(60)/1000)
            self.events(pg.event.get())
            if self.heater:
                self.update_heater()
            self.tick(dt,self.update_controller())
            self.render()


def main():
    parser = argparse.ArgumentParser(description='Project Your Happy Paws')
    parser.add_argument('--export-inputs', type=Path)
    parser.add_argument('--temperature-hardware', metavar='COM_PORT',
                        help='Read temperature from an Arduino TCLab via MATLAB')
    parser.add_argument('--enable-heat', action='store_true')
    parser.add_argument('--simulate-motor', action='store_true',
                        help='Use the motor model without opening the motor Uno')
    args = parser.parse_args()
    if args.enable_heat and not args.temperature_hardware:
        parser.error('--enable-heat requires --temperature-hardware')
    if args.export_inputs:
        track=analyzeSong(args.export_inputs)
        name=wave_name(track.path)
        path=ROOT/'Inputs'/f'{Path(name).stem}.csv'
        level=next((level for level in load_levels() if level.song==name),None)
        export_inputs(use_catalog_tempo(track,level),path,level.seconds if level else None)
        print(path)
        return
    pg.mixer.pre_init(44100,-16,2,512)
    pg.init()
    heater = None
    game=None
    try:
        if args.temperature_hardware:
            heater = HardwareHeater(ROOT, args.temperature_hardware, args.enable_heat)
        game=Game(heater=heater, simulate_motor=args.simulate_motor)
        game.run()
    finally:
        try:
            if game and game.motor:
                game.motor.close()
            if heater:
                heater.close(ROOT/'Logs')
        finally:
            pg.quit()


if __name__=='__main__':
    main()
