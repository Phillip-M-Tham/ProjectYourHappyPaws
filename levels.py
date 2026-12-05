"""Text tilemaps use a common coordinate system for drawing and collisions."""
from dataclasses import dataclass
import json
from pathlib import Path

TILE, WIDTH, HEIGHT = 36, 1280, 720
ROOT = Path(__file__).resolve().parent


@dataclass(frozen=True)
class Level:
    number: int
    name: str
    tiles: tuple
    spawn: tuple
    finish: int
    speed: float
    bpm: int | None
    song: str
    seconds: float | None
    song_sha256: str | None

    @property
    def columns(self):
        return len(self.tiles[0])

    def view(self, left, right, top=0, bottom=HEIGHT-1):
        first = max(0, int(left) // TILE)
        stop = min(self.columns, int(right) // TILE + 1)
        for y in range(max(0, int(top) // TILE), min(len(self.tiles), int(bottom) // TILE + 1)):
            for x in range(first, stop):
                tile = self.tiles[y][x]
                if tile in '1X*':
                    yield tile, x, y


def load_levels(catalog_name='catalog.json'):
    catalog = json.loads((ROOT / 'Levels' / catalog_name).read_text(encoding='utf-8'))
    levels = []
    for item in catalog:
        number = item['number']
        map_path = Path(item.get('map', f'Level{number}.txt'))
        if map_path.is_absolute() or '..' in map_path.parts:
            raise ValueError(f'Level {number} map path must be relative to Levels')
        tiles = tuple((ROOT / 'Levels' / map_path).read_text(encoding='utf-8').splitlines())
        if len(tiles) * TILE != HEIGHT or len(set(map(len, tiles))) != 1:
            raise ValueError(f'Level {number} must be a rectangular {HEIGHT//TILE}-row tilemap')
        markers = [(c, x, y) for y, row in enumerate(tiles) for x, c in enumerate(row) if c in 'SF']
        if len(markers) != 2 or {m[0] for m in markers} != {'S', 'F'}:
            raise ValueError(f'Level {number} must have one spawn and one finish')
        _, sx, sy = next(m for m in markers if m[0] == 'S')
        _, fx, _ = next(m for m in markers if m[0] == 'F')
        levels.append(Level(number, item['name'], tiles, (sx*TILE, (sy+.5)*TILE), fx*TILE,
                            item['speed'], item.get('bpm'), item.get('song', f'Paws{number:02d}.wav'),
                            item.get('seconds'), item.get('song_sha256')))
    return tuple(levels)
