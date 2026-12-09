# 8-bit parallel (i8080) bus for the LilyGo T-Display-S3's ST7789.
import machine
import micropython
from machine import Pin
from micropython import const

DATA = (39, 40, 41, 42, 45, 46, 47, 48)  # D0..D7, all in the GPIO 32-53 bank
WR = const(8)

_OUT1 = const(0x60004010)  # GPIO_OUT1_REG: output levels of GPIO 32-53
_W1TS = const(0x60004008)  # GPIO_OUT_W1TS_REG: set GPIO 0-31
_W1TC = const(0x6000400C)  # GPIO_OUT_W1TC_REG: clear GPIO 0-31
_WR_BIT = const(1 << WR)

_lut = bytearray(256 * 4)


def init():
    """Configure data/WR pins as outputs. Call after backlight setup."""
    for p in DATA:
        Pin(p, Pin.OUT, value=0)
    Pin(WR, Pin.OUT, value=1)
    data_mask = 0
    for p in DATA:
        data_mask |= 1 << (p - 32)
    keep = machine.mem32[_OUT1] & ~data_mask
    for v in range(256):
        word = keep
        for k in range(8):
            if v & (1 << k):
                word |= 1 << (DATA[k] - 32)
        i = v * 4
        _lut[i] = word & 255
        _lut[i + 1] = (word >> 8) & 255
        _lut[i + 2] = (word >> 16) & 255
        _lut[i + 3] = (word >> 24) & 255


@micropython.viper
def _bus(buf, n: int):
    out1 = ptr32(_OUT1)
    w1tc = ptr32(_W1TC)
    w1ts = ptr32(_W1TS)
    b = ptr8(buf)
    t = ptr32(_lut)
    wr = int(_WR_BIT)
    for i in range(n):
        out1[0] = t[b[i]]
        w1tc[0] = wr
        w1ts[0] = wr


def write(buf):
    _bus(buf, len(buf))
