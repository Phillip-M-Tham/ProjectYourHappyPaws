### A. Dataflow
1. ![Description](/RAS550_ProjectYourHappyPaws.drawio.png)
2. Logic
    1. Player Input → Pygame reads keyboard, mouse, and Xbox controller inputs for menus and manual Y movement.
    2. Level Manager → Selects a level, character, and associated WAV from the 13-course catalog.
    3. Level Processing → Converts the level file into the tile map, player spawn location, and collision boundaries. 
    4. Song Analysis → The WAV analyzer estimates pitch and BPM. The supplied tracks use the artist's nominal BPM for the heater command and retain the audio estimate for diagnostics.
    5. Pitch → Motor Path → Pitch drives the motor angle target. In hardware mode, encoder position contributes to player Y movement alongside manual input. The motor model drives Y while live feedback is unavailable.
    6. Tempo → Temperature Path → BPM drives the heater target. The treadmill speed follows measured T1 when TCLab is connected in hardware mode and model temperature in simulation. The heater plant was fitted from the Lab 7 `act700.mat` data.
    7. Gameplay Processing → Combines player movement, treadmill movement, collision detection, and camera positioning into the current game state. 
    8. Game Renderer → Uses the game state, level map, and camera position to draw the level and player to the Pygame screen.
### B. Running the game

Python 3.11 is recommended. Run these commands from the repository root.

```sh
python -m pip install -r requirements.txt
python ProjectYourHappyPaws.py
```

- **Gauntlet** runs the courses in order. **Level Select** starts any of the 13 courses. Use the mouse or arrows and Enter in menus, **↑ / ↓** or **W / S** in gameplay, or use an Xbox controller.
- **Custom Songs** lists local PCM WAV files from `Levels/Songs/Custom`. Create that folder, add a WAV at least four seconds long, then choose **Start Game → Custom Songs**. Custom songs use the Adventure map and clear when the track finishes.
- **Tab**, **F1**, or the **Live Data** button opens the control panel. **L** writes a CSV signal trace and a JSON run summary to `Logs`.
- **Options → Twin Auto** replays the matching Simulink profile. **Live Simulation** runs the reference models in Python at 20 ms. Both paths expose controller duty and plant response.
- Integrated maps live in `Levels/Courses`. The supplied lossless `.wav.gz` assets are opened by the game with no extraction step. An uncompressed WAV with the same name can also be used.
- The [hardware setup guide](HARDWARE.md) covers temperature-only, motor-only, and combined tests with both boards connected.

### C. Reproducing Simulink profiles

The two reference `.slx` files use the R2024a format. `fitHeater.m` reproduces the heater fit. `buildDigitalTwinModels.m` can regenerate the models from source. Generate the input for Adventure from the repository root:

```sh
python ProjectYourHappyPaws.py --export-inputs Levels/Songs/4-ADVENTURE.wav.gz
```

With the same folder open as MATLAB's Current Folder, run:

```matlab
addpath('Models')
makeProfile('Inputs/4-ADVENTURE.csv','simulink')
```

The saved profile covers the entire level, including repeated playback for short tracks. The input and output units and audio digest are included in the CSV and its companion JSON. Use `import_music_pack.py` with the original asset pack ZIP to regenerate the catalog, courses and inputs.

### D. Remaining team work

1. Plug the team motor and heater models into the same model I/O and compare their outputs to the reference trajectories.
2. Add the other players' characters.
3. Validate the controller I/O on the hardware and perform the motor and heater stress tests.

Soundtrack by [dancramp](https://dancramp.itch.io/8-bit-retro-rpg-music-asset-pack), CC0. The accompanying text is in `Levels/Songs/LICENSE.txt`. Hazard and treat sprites by [Kenney](https://kenney.nl/assets/pixel-platformer), CC0. Press Start 2P is covered by `Fonts/OFL.txt`.
