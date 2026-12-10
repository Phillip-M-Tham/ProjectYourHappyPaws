# Hardware testing

The TCLab setup was tested with an Arduino Uno and MATLAB R2025a on Windows. MATLAB reads the TCLab and runs the heater PI controller every 0.5 seconds. Measured T1 sets the game's scroll speed and feeds back to the controller. T2 is monitored. Q2 stays off.

## Choose a test mode

Both boards can stay connected. Close the game before switching modes so the active serial ports can be released.

| Windows launcher | Temperature | Motor |
| --- | --- | --- |
| `Start Temperature Test.cmd` | TCLab control | Simulation |
| `Start Motor Test.cmd` | Simulation | Uno |
| `Start Temperature Control.cmd` | TCLab control | Uno |

The TCLab defaults to `COM3`. Its Windows launchers accept a COM port as their first argument. The motor Uno defaults to `COM8` in `UnoMotor.py`. Set that value to the motor board's port on the test PC.

## Set up and check the readout

1. Disconnect the TCLab heater power cable and leave the Arduino connected by USB. In Arduino IDE, select the board and its serial port and upload `Hardware/PawsTCLab/PawsTCLab.ino`. Close Arduino Serial Monitor so MATLAB can open the port.
2. From the repo root, run `python -m pip install -r requirements.txt`. Make sure MATLAB is installed. Set `MATLAB_EXE` to its executable path if the game cannot find it.
3. For a TCLab-only readout, run `python ProjectYourHappyPaws.py --temperature-hardware COM3 --simulate-motor` with your board's port. Wait for T1 and T2 to appear on the menu, then check **Live Data** in a level. Q1 stays at zero in readout mode.

Run `python ProjectYourHappyPaws.py --simulate-motor` to simulate both devices.

## Test closed-loop heating

1. Close the readout session, place the board on a heat-resistant surface, and connect the TCLab heater power cable. On Windows, open `Start Temperature Test.cmd` for a temperature-only test or `Start Temperature Control.cmd` for both devices. Press **Y** to enable heating.
2. Select a level to start warmup. The level starts when measured T1 reaches 1°C below its setpoint. Use **Start Now** to play immediately or **Cancel** to turn off Q1 and return to the menu.
3. Check **T1 MEASURED**, **SETPOINT**, and **Q1 PWM** in **Live Data**. Press **L** to export the run CSV and JSON to `Logs`. A pause or exit returns Q1 to zero. The board can stay hot after Q1 turns off.

The target is capped at 38°C. The Uno allows up to 80% Q1 PWM at 29°C or cooler, then lowers the limit to 25% by 34°C. Warmup times out after four minutes. The firmware stops Q1 about two seconds after the last valid heater command and latches it off if either sensor reaches 42°C or falls below 5°C.

## Check motor feedback

In motor hardware mode, the character uses measured encoder position once the game sees the counts change. Otherwise the character uses the motor model. **Live Data** shows the encoder count and Y offset. The exported CSV includes `motor_encoder_counts` and `motor_y_source` when the motor Uno was opened. A blank count means feedback was unavailable for that sample.
