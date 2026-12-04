"""Create the RPG soundtrack levels from the CC0 WAV archive."""
import gzip
import json
from math import ceil
from pathlib import Path, PurePosixPath
import re
import sys
from zipfile import ZipFile

from audio import analyzeSong
from levels import ROOT, TILE
from twins import DT, LiveTwin, export_inputs, references, scroll_speed

TITLES = ('Title', 'Homestead', 'Bad Thing', 'Adventure', 'Exploring I', 'On and Up',
          'Set Sail', 'A New Town', 'Encounter', 'Exploring II', 'Setback', 'Darkwood', 'Barren')
MINIMUM_SECONDS = 30


def make_course(number, finish):
    width = finish+12
    grid = [list('0'*width) for _ in range(20)]
    grid[0] = grid[-1] = list('1'*width)
    grid[9][5] = 'S'
    grid[9][finish] = 'F'
    centers = (9,7,8,11,12,10,7,9,12,10,8,11,9,7,10,12)
    opening = 10 if number < 4 else 9 if number < 8 else 8 if number < 11 else 7
    distance_between = max(13, finish//34)
    for index,x in enumerate(range(25, finish-13, distance_between)):
        center = centers[(index+number-1)%len(centers)]
        low = max(2, center-opening//2)
        high = min(18, low+opening)
        for column in range(x, x+2+(number>=9 and index%3==1)):
            for y in range(1,19):
                if not low <= y < high:
                    grid[y][column] = 'X' if y in (low-1,high) else '1'
        for column in (x-4,x-2,x+4):
            grid[center][column] = '*'
    return '\n'.join(''.join(row) for row in grid)+'\n'


def course_finish(track, seconds, base_speed):
    twin = LiveTwin()
    distance = 5*TILE
    for index in range(ceil(seconds/DT)):
        time = round(index*DT, 8)
        twin.step(*references(*track.controller_input(time%track.duration)))
        distance += scroll_speed(base_speed, twin.temp)*min(DT, seconds-time)
    return ceil(distance/TILE)


def import_pack(path):
    levels = ROOT/'Levels'
    songs = levels/'Songs'
    courses = levels/'Courses'
    songs.mkdir(parents=True, exist_ok=True)
    courses.mkdir(parents=True, exist_ok=True)
    catalog = []
    with ZipFile(path) as archive:
        entries = []
        for member in archive.infolist():
            name = PurePosixPath(member.filename).name
            match = re.fullmatch(r'(\d+)-[A-Z_]+\.wav', name)
            if match:
                entries.append((int(match[1]), name, member))
        entries.sort()
        if [item[0] for item in entries] != list(range(1,len(TITLES)+1)):
            raise ValueError('The archive must contain each original numbered WAV from 1 through 13.')
        for number,name,entry in entries:
            target = songs/(name+'.gz')
            target.write_bytes(gzip.compress(archive.read(entry),compresslevel=6,mtime=0))
            nominal = 80 if number==1 else 120
            track = analyzeSong(target,TITLES[number-1],nominal)
            seconds = track.duration*ceil(MINIMUM_SECONDS/track.duration)
            base = 224+7*(number-1)
            finish = course_finish(track, seconds, base)
            level_name = f'Level{number}.txt'
            (courses/level_name).write_text(make_course(number, finish), encoding='ascii')
            export_inputs(track, ROOT/'Inputs'/f'{Path(name).stem}.csv', seconds)
            catalog.append({'number':number,'name':track.name,'speed':base,'bpm':nominal,
                            'song':name,'seconds':seconds,'song_sha256':track.digest,'map':f'Courses/{level_name}'})
            print(f'{number:02}  {track.name:13} WAV {track.duration:5.1f} s  course {seconds:5.1f} s')
        lic = next(item for item in archive.infolist() if PurePosixPath(item.filename).name=='licence.txt')
        (songs/'LICENSE.txt').write_bytes(archive.read(lic))
    (levels/'catalog.json').write_text(json.dumps(catalog,indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    import_pack(Path(sys.argv[1]))
