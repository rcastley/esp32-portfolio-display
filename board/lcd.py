from machine import Pin, SPI
import framebuf
import os
from layout import Layout
import struct
import time


class _BandFB:
    """Thin y-offset wrapper around a strip FrameBuffer to save ~83 KB RAM on non-PSRAM chips."""
    def __init__(self, fb, h):
        self._fb = fb
        self.h = h
        self.y0 = 0

    def fill(self, c):
        self._fb.fill(c)

    def fill_rect(self, x, y, w, h, c):
        y -= self.y0
        if y + h > 0 and y < self.h:
            self._fb.fill_rect(x, y, w, h, c)

    def hline(self, x, y, w, c):
        y -= self.y0
        if 0 <= y < self.h:
            self._fb.hline(x, y, w, c)

    def vline(self, x, y, h, c):
        y -= self.y0
        if y + h > 0 and y < self.h:
            self._fb.vline(x, y, h, c)

    def line(self, x1, y1, x2, y2, c):
        self._fb.line(x1, y1 - self.y0, x2, y2 - self.y0, c)

    def blit(self, src, x, y, key=-1, pal=None):
        self._fb.blit(src, x, y - self.y0, key, pal)


class Screen:
    def __init__(self):
        machine_name = os.uname().machine
        try:
            import lcd_config
        except ImportError:
            lcd_config = None
        variant = getattr(lcd_config, 'BOARD', 'waveshare') if lcd_config else 'waveshare'

        self.height = 172
        self.offset = 34
        self.button_pin = 0
        self.button2_pin = None
        self.has_psram = 'ESP32S3' in machine_name
        self._touch_pending = False
        self._touch_irq = 0
        self._led_color = None
        self._led = None
        led_pin = None
        panel_mode = 'waveshare'

        if 'ESP32S3' in machine_name and variant == 'tdisplay_s3':
            # LilyGo T-Display-S3: ST7789 320x170 on 8-bit parallel i8080 bus, no LED.
            import lcd_i80
            self.height = 170
            self.offset = 35
            self.button_pin = 0
            self.button2_pin = 14
            Pin(15, Pin.OUT, value=1)  # panel power
            self.light = Pin(38, Pin.OUT, value=1)
            Pin(9, Pin.OUT, value=1)   # RD high
            lcd_i80.init()
            self._write = lcd_i80.write
            cs_pin, dc_pin, rst_pin = 6, 7, 5
            panel_mode = 'lilygo'
        elif 'ESP32S3' in machine_name:
            # Waveshare ESP32-S3-LCD-1.47B: ST7789 320x172 on SPI(2), WS2812 on GPIO38.
            bl_pin = getattr(lcd_config, 'BACKLIGHT_PIN', 46) if lcd_config else 46
            Pin(21, Pin.OUT, value=1)  # deselect SD card
            self.light = Pin(bl_pin, Pin.OUT, value=1)
            # SPI(2) defaults MISO to GPIO37, which the S3R8 uses for octal RAM.
            self.spi = SPI(2, baudrate=12_000_000, polarity=0, phase=0,
                           sck=Pin(40), mosi=Pin(45), miso=None)
            self._write = self.spi.write
            cs_pin, dc_pin, rst_pin = 42, 41, 39
            led_pin = 38
            self.button_pin = 0
            panel_mode = 'waveshare'
        elif 'ESP32C5' in machine_name:
            # Waveshare ESP32-C5-LCD-1.47: ST7789 320x172 on SPI(1), WS2812 on GPIO8.
            Pin(4, Pin.OUT, value=1)  # deselect SD card (shared MOSI/SCK)
            self.light = Pin(10, Pin.OUT, value=1)
            self.spi = SPI(1, baudrate=20_000_000, polarity=0, phase=0,
                           sck=Pin(7), mosi=Pin(6))
            self._write = self.spi.write
            cs_pin, dc_pin, rst_pin = 23, 24, 26
            led_pin = 8
            self.button_pin = 28
            panel_mode = 'c5'
        elif 'ESP32C6' in machine_name:
            # Waveshare ESP32-C6-Touch-LCD-1.47: JD9853 320x172 on SPI(1), no LED, touch on 20/21.
            Pin(4, Pin.OUT, value=1)  # deselect SD card
            self.light = Pin(23, Pin.OUT, value=1)
            self.spi = SPI(1, baudrate=20_000_000, polarity=0, phase=0,
                           sck=Pin(1), mosi=Pin(2), miso=Pin(3))
            self._write = self.spi.write
            cs_pin, dc_pin, rst_pin = 14, 15, 22
            self.button_pin = 9
            panel_mode = 'jd9853'
            self._init_touch(20, 21)
        else:
            raise RuntimeError('Unsupported board: ' + machine_name)

        self.cs = Pin(cs_pin, Pin.OUT, value=0)
        self.dc = Pin(dc_pin, Pin.OUT, value=0)
        reset = Pin(rst_pin, Pin.OUT, value=1)
        time.sleep_ms(50)
        reset.off()
        time.sleep_ms(50)
        reset.on()
        time.sleep_ms(120)
        self.cs.on()

        self._init_panel(panel_mode)

        # Use a full-screen buffer on PSRAM boards, or 43-row strips (~27.5 KB) on C5/C6.
        self.band_h = self.height if self.has_psram else 43
        self.pixels = bytearray(320 * self.band_h * 2)
        fb = framebuf.FrameBuffer(self.pixels, 320, self.band_h, framebuf.RGB565)
        self._band = None if self.has_psram else _BandFB(fb, self.band_h)
        self.layout = Layout(fb if self.has_psram else self._band, cache_fonts=self.has_psram)
        self.last_page = None

        if led_pin is not None:
            try:
                from neopixel import NeoPixel
                self._led = NeoPixel(Pin(led_pin, Pin.OUT), 1)
                self.led(0, 0, 0)
            except Exception:
                self._led = None

    def _init_touch(self, rst_pin, int_pin):
        rst = Pin(rst_pin, Pin.OUT, value=0)
        time.sleep_ms(20)
        rst.on()
        time.sleep_ms(50)
        self._touch_irq = time.ticks_add(time.ticks_ms(), -300)
        self._touch = Pin(int_pin, Pin.IN, Pin.PULL_UP)
        self._touch.irq(trigger=Pin.IRQ_FALLING, handler=self._on_touch)

    def _on_touch(self, _pin):
        now = time.ticks_ms()
        if time.ticks_diff(now, self._touch_irq) >= 250:
            self._touch_pending = True
        self._touch_irq = now

    def poll_touch(self):
        if self._touch_pending:
            self._touch_pending = False
            return True
        return False

    def _init_panel(self, mode):
        if mode == 'lilygo':
            self.command(0x11)
            time.sleep_ms(120)
            for number, data in (
                (0x36, b"\x60"), (0x3a, b"\x05"), (0xb2, b"\x0b\x0b\x00\x33\x33"),
                (0xb7, b"\x75"), (0xbb, b"\x28"), (0xc0, b"\x2c"),
                (0xc2, b"\x01"), (0xc3, b"\x1f"), (0xc6, b"\x13"),
                (0xd0, b"\xa7"), (0xd0, b"\xa4\xa1"), (0xd6, b"\xa1"),
                (0xe0, b"\xf0\x05\x0a\x06\x06\x03\x2b\x32\x43\x36\x11\x10\x2b\x32"),
                (0xe1, b"\xf0\x08\x0c\x0b\x09\x24\x2b\x22\x43\x38\x15\x16\x2f\x37"),
            ):
                self.command(number, data)
            self.command(0x21)
            self.command(0x29)
            return

        if mode == 'jd9853':
            self.command(0x11)
            time.sleep_ms(120)
            for number, data in (
                (0xDF, b"\x98\x53"), (0xB2, b"\x23"), (0xB7, b"\x00\x47\x00\x6f"),
                (0xBB, b"\x1c\x1a\x55\x73\x63\xf0"), (0xC0, b"\x44\xa4"), (0xC1, b"\x16"),
                (0xC3, b"\x7d\x07\x14\x06\xcf\x71\x72\x77"),
                (0xC4, b"\x00\x00\xa0\x79\x0b\x0a\x16\x79\x0b\x0a\x16\x82"),
                (0xC8, b"\x3f\x32\x29\x29\x27\x2b\x27\x28\x28\x26\x25\x17\x12\x0d\x04\x00"
                       b"\x3f\x32\x29\x29\x27\x2b\x27\x28\x28\x26\x25\x17\x12\x0d\x04\x00"),
                (0xD0, b"\x04\x06\x6b\x0f\x00"), (0xD7, b"\x00\x30"), (0xE6, b"\x14"),
                (0xDE, b"\x01"), (0xB7, b"\x03\x13\xef\x35\x35"), (0xC1, b"\x14\x15\xc0"),
                (0xC2, b"\x06\x3a"), (0xC4, b"\x72\x12"), (0xBE, b"\x00"),
                (0xDE, b"\x02"), (0xE5, b"\x00\x02\x00"), (0xE5, b"\x01\x02\x00"),
                (0xDE, b"\x00"), (0x35, b"\x00"), (0x3A, b"\x05"),
                (0x2A, b"\x00\x22\x00\xcd"), (0x2B, b"\x00\x00\x01\x3f"),
                (0xDE, b"\x02"), (0xE5, b"\x00\x02\x00"), (0xDE, b"\x00"),
            ):
                self.command(number, data)
            self.command(0x36, b"\x60")
            self.command(0x21)
            time.sleep_ms(10)
            self.command(0x29)
            return

        if mode == 'c5':
            self.command(0x01)
            time.sleep_ms(150)
            self.command(0x11)
            time.sleep_ms(120)
            for number, data in (
                (0x36, b"\x60"), (0x3a, b"\x55"), (0xb2, b"\x0c\x0c\x00\x33\x33"),
                (0xb7, b"\x35"), (0xbb, b"\x19"), (0xc0, b"\x2c"),
                (0xc2, b"\x01"), (0xc3, b"\x12"), (0xc4, b"\x20"),
                (0xc6, b"\x0f"), (0xd0, b"\xa4\xa1"),
            ):
                self.command(number, data)
            self.command(0x21)
            self.command(0x13)
            self.command(0x29)
            return

        # Default: Waveshare ESP32-S3-LCD-1.47B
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

    def led(self, r, g, b):
        if self._led is None or self._led_color == (r, g, b):
            return
        # Both S3 and C5 onboard LEDs expect RGB wire order; MicroPython NeoPixel defaults to GRB.
        self._led[0] = (g, r, b)
        self._led.write()
        self._led_color = (r, g, b)

    def command(self, cmd, payload=None):
        self.cs.off()
        self.dc.off()
        self._write(bytes([cmd]))
        if payload:
            self.dc.on()
            self._write(payload)
        self.cs.on()

    def show(self, lines):
        self._draw(self.layout.status, (tuple(lines),))

    def splash(self, subtitle=''):
        self._draw(self.layout.splash, (subtitle,))

    def progress(self, completed, total, symbol):
        self._draw(self.layout.progress, (completed, total, symbol))

    def portfolio(self, *values):
        self._draw(self.layout.portfolio, values)

    def _draw(self, render, page):
        if self.last_page == page:
            return
        if self._band is None:
            render(*page)
            self.command(0x2A, struct.pack('>HH', 0, 319))
            self.command(0x2B, struct.pack('>HH', self.offset, self.offset + self.height - 1))
            self.cs.off()
            self.dc.off()
            self._write(b'\x2c')
            self.dc.on()
            try:
                self._write(self.pixels)
            finally:
                self.cs.on()
        else:
            for y0 in range(0, self.height, self.band_h):
                self._band.y0 = y0
                render(*page)
                self.command(0x2A, struct.pack('>HH', 0, 319))
                self.command(0x2B, struct.pack('>HH', self.offset + y0, self.offset + y0 + self.band_h - 1))
                self.cs.off()
                self.dc.off()
                self._write(b'\x2c')
                self.dc.on()
                try:
                    self._write(self.pixels)
                finally:
                    self.cs.on()
        self.last_page = page
