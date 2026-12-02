### A. Dataflow
1. ![Description](/RAS550_ProjectYourHappyPaws.drawio.png)
2. Logic
    1. Xbox Controller Input → Reads menu navigation, character selection, and manual player Y movement through XInput. 
    2. Level Manager → Selects and loads the level file, character, and associated WAV song. 
    3. Level Processing → Converts the level file into the tile map, player spawn location, and collision boundaries. 
    4. Song Analysis → Librosa processes the WAV and extracts two control signals: pitch frequency and tempo/BPM. 
    5. Pitch → Motor Path → Pitch is normalized to [-1, +1] → sent as the virtual motor reference → motor output determines player vertical movement. The current code
  uses dummyMotorOutput as perfect motor tracking. 
    6. Tempo → Temperature Path → Tempo is normalized to [0, 1] → sent as the virtual temperature reference → temperature output determines treadmill speed. The current code uses dummyTempOutput as perfect temperature tracking. 
    7. Gameplay Processing → Combines player movement, treadmill movement, collision detection, and camera positioning into the current game state. 
    8. Game Renderer → Uses the game state, level map, and camera position to draw the level and player to the Pygame screen.
### B. To dos
1. Connect Simulink motor digital twin to motor input and motor output.
2. Connect Simulink temperature board digital twin to temperature input and temperature output.
3. Stress Test with digital twins, (add the 10 levels and songs).
4. Add Mouse and Key support
5. Add the other players support
6. Deploy to Hardware->Did we pass the stress tests?
    1. Motor PID
    2. Temperature PID
