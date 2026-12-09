"""Real Arduino motor interface for Your Happy Paws."""

from math import isfinite
import struct
import time

import serial


class Motor:
    HEADER = b"\xAA\x55"

    # Game's motor reference is +/-24 degrees.
    ANGLE_REF_LIMIT = 24.0

    # Physical Simulink limits are +/-1000 encoder counts.
    ENCODER_LIMIT = 1000.0

    def __init__(self, port="COM8", baud=9600):
        self.serial = serial.Serial(port, baud, timeout=0)
        time.sleep(2)

        self.serial.reset_input_buffer()

        self.buffer = bytearray()
        self.encoder = None
        self.encoder_received = 0.0

    def send_reference(self, angle_ref):
        """Send game motor reference to the real board."""

        command = angle_ref / self.ANGLE_REF_LIMIT
        command = max(-1.0, min(1.0, command))

        packet = self.HEADER + struct.pack("<f", command)

        self.serial.write(packet)

    def read_encoder(self):
        """Read latest corrected encoder position from Simulink."""

        waiting = self.serial.in_waiting

        if waiting:
            self.buffer.extend(
                self.serial.read(waiting)
            )

        while len(self.buffer) >= 6:

            index = self.buffer.find(self.HEADER)

            if index == -1:
                if self.buffer[-1:] == b"\xAA":
                    self.buffer = bytearray(b"\xAA")
                else:
                    self.buffer.clear()

                break

            if index:
                del self.buffer[:index]

            if len(self.buffer) < 6:
                break

            value, = struct.unpack(
                "<f",
                bytes(self.buffer[2:6])
            )
            if isfinite(value):
                self.encoder = value
                self.encoder_received = time.monotonic()

            del self.buffer[:6]

        if time.monotonic() - self.encoder_received <= 0.5:
            return self.encoder
        return None

    def update(self, angle_ref):
        """Send desired angle and return actual normalized position."""

        self.send_reference(angle_ref)

        encoder = self.read_encoder()
        if encoder is None:
            return None

        return max(
            -1.0,
            min(1.0, encoder / self.ENCODER_LIMIT)
        )

    def center(self):
        """Request center position."""

        self.send_reference(0.0)

    def close(self):
        """Return toward center and close serial connection."""

        if not self.serial.is_open:
            return

        # Give the real controller some time to return toward center.
        for _ in range(50):
            self.send_reference(0.0)
            time.sleep(0.02)

        self.serial.close()
