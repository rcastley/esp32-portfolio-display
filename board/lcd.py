from machine import Pin, SPI
import framebuf
from layout import Layout
import struct
import time


class Screen:
    def __init__(self):
        try:
            from lcd_config import BACKLIGHT_PIN
        except ImportError:
            BACKLIGHT_PIN = 46  # F1 dash default for the 1.47B
        Pin(21, Pin.OUT, value=1)  # deselect the SD card
        self.light = Pin(BACKLIGHT_PIN, Pin.OUT, value=1)
        # SPI(2) defaults MISO to GPIO37, which the S3R8 uses for octal RAM.
        self.spi = SPI(2, baudrate=12_000_000, polarity=0, phase=0,
                       sck=Pin(40), mosi=Pin(45), miso=None)
        self.cs = Pin(42, Pin.OUT, value=0)
        self.dc = Pin(41, Pin.OUT, value=0)
        reset = Pin(39, Pin.OUT, value=1)
        time.sleep_ms(50)
        reset.off()
        time.sleep_ms(50)
        reset.on()
        time.sleep_ms(120)
        self.cs.on()
        self.command(0x11)
        time.sleep_ms(120)
        for number, data in (
            (0x36, b"\x60"), (0x3a, b"\x05"), (0xb0, b"\x00\xe0"),
            (0xb2, b"\x0c\x0c\x00\x33\x33"), (0xb7, b"\x35"),
            (0xbb, b"\x35"), (0xc0, b"\x2c"), (0xc2, b"\x01"),
            (0xc3, b"\x13"), (0xc4, b"\x20"), (0xc6, b"\x0f"),
            (0xd0, b"\xa4\xa1"), (0xd6, b"\xa1"),
            (0xe0, b"\xf0\x00\x04\x04\x04\x05\x29\x33\x3e\x38\x12\x12\x28\x30"),
            (0xe1, b"\xf0\x07\x0a\x0d\x0b\x07\x28\x33\x3e\x36\x14\x14\x29\x32"),
        ):
            self.command(number, data)
        self.command(0x21)
        self.command(0x29)
        # Build each page off-screen so Python rendering time is invisible.
        self.pixels = bytearray(320 * 172 * 2)
        self.layout = Layout(framebuf.FrameBuffer(self.pixels, 320, 172, framebuf.RGB565))
        self.last_page = None
        self._led_color = None
        try:
            from neopixel import NeoPixel
            self._led = NeoPixel(Pin(38, Pin.OUT), 1)
            self.led(0, 0, 0)
        except Exception:
            self._led = None

    def led(self, r, g, b):
        if self._led is None or self._led_color == (r, g, b):
            return
        # The 1.47B onboard LED expects RGB wire order; MicroPython NeoPixel defaults to GRB.
        self._led[0] = (g, r, b)
        self._led.write()
        self._led_color = (r, g, b)

    def command(self, cmd, payload=None):
        self.cs.off()
        self.dc.off()
        self.spi.write(bytes([cmd]))
        if payload:
            self.dc.on()
            self.spi.write(payload)
        self.cs.on()

    def show(self, lines):
        self._draw(self.layout.status, (tuple(lines),))

    def progress(self, completed, total, symbol):
        self._draw(self.layout.progress, (completed, total, symbol))

    def portfolio(self, *values):
        self._draw(self.layout.portfolio, values)

    def _draw(self, render, page):
        if self.last_page == page:
            return
        render(*page)
        self.command(0x2A, struct.pack('>HH', 0, 319))
        self.command(0x2B, struct.pack('>HH', 34, 205))
        self.cs.off()
        self.dc.off()
        self.spi.write(b'\x2c')
        self.dc.on()
        try:
            self.spi.write(self.pixels)
        finally:
            self.cs.on()
        self.last_page = page
