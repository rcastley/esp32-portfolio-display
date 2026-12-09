import framebuf

BG = 0x101B25
WHITE = 0xF2F3E9
MUTED = 0xA5B4BA
LINE = 0x384650
MINT = 0x91E5B8
CORAL = 0xFF9C91
GOLD = 0xEACB88
NUMBERS = '0123456789.,+-£$€%'
TEXT = ''.join(chr(i) for i in range(32, 127)) + '£€'


def wire(rgb):
    # The LCD consumes the high byte first. MicroPython's RGB565 buffer is little-endian.
    v = ((rgb >> 8) & 0xf800) | ((rgb >> 5) & 0x07e0) | ((rgb >> 3) & 31)
    return (v >> 8) | ((v & 255) << 8)


def amount(value, signed=False):
    rounded = round(value, 2)
    whole, cents = ('%.2f' % abs(rounded)).split('.')
    parts = []
    while whole:
        parts.append(whole[-3:])
        whole = whole[:-3]
    prefix = '-' if rounded < 0 else '+' if signed and rounded > 0 else ''
    return prefix + ','.join(reversed(parts)) + '.' + cents


class Layout:
    def __init__(self, fb):
        self.fb = fb
        self.fonts = []
        with open('type.bin', 'rb') as f:
            for chars in (TEXT, TEXT, NUMBERS, NUMBERS):
                w, h, count = f.read(3)
                if count != len(chars):
                    raise ValueError('Invalid display font')
                widths = f.read(count)
                slot = w * h // 2
                data = memoryview(bytearray(f.read(slot * count)))
                self.fonts.append((chars, widths, w, h, slot, data))
        self.palettes = {}

    def palette(self, color):
        if color not in self.palettes:
            pal = framebuf.FrameBuffer(bytearray(32), 16, 1, framebuf.RGB565)
            for i in range(16):
                rgb = 0
                for shift in (16, 8, 0):
                    a, b = (BG >> shift) & 255, (color >> shift) & 255
                    rgb |= ((a * (15-i) + b * i) // 15) << shift
                pal.pixel(i, 0, wire(rgb))
            self.palettes[color] = pal
        return self.palettes[color]

    def text(self, x, y, text, font=0, color=WHITE, right=False, limit=320):
        chars, widths, w, h, slot, data = self.fonts[font]
        indices = []
        width = 0
        for c in text:
            i = chars.find(c)
            if i < 0:
                i = chars.find('?')
            if i < 0 or width + widths[i] > limit:
                break
            indices.append(i)
            width += widths[i]
        if right:
            x -= width
        palette = self.palette(color)
        for i in indices:
            glyph = framebuf.FrameBuffer(data[i*slot:(i+1)*slot], w, h, framebuf.GS4_HMSB)
            self.fb.blit(glyph, x, y, wire(BG), palette)
            x += widths[i]

    def header(self, name, unit=''):
        self.fb.fill(wire(BG))
        self.fb.fill_rect(15, 14, 3, 15, wire(GOLD))
        title_width = 204 if len(unit) > 3 else 238
        widths = self.fonts[1][1]
        compact = sum(widths[TEXT.find(c) if c in TEXT else TEXT.index('?')] for c in name) > title_width
        self.text(25, 14 if compact else 10, name, 0 if compact else 1, limit=title_width)
        self.text(305, 14, unit, color=MUTED, right=True)

    def portfolio(self, name, currency, value, day, gain, cost, stamp, account="", nav=""):
        self.header(name, (account + " / " if account else "") + currency)
        prefix = {'GBP':'£', 'EUR':'€', 'USD':'$'}.get(currency, '')
        balance = prefix + amount(value)
        self.text(14, 40, balance, 3 if len(balance) <= 12 else 2, limit=255 if nav else 306)
        if nav:
            self.text(305, 56, nav, color=MUTED, right=True)
        self.fb.hline(15, 85, 290, wire(LINE))
        self.fb.vline(159, 97, 40, wire(LINE))
        for x, label, change in ((15, 'Day change', day), (174, 'Open gain / loss', gain)):
            self.text(x, 95, label, color=MUTED)
            rounded = round(change, 2)
            number = amount(rounded, True)
            self.text(x, 115, number, 2 if len(number) <= 10 else 1,
                      MINT if rounded > 0 else CORAL if rounded < 0 else WHITE, limit=135)
        self.fb.hline(15, 145, 290, wire(LINE))
        if cost:
            pct = round(gain * 100 / cost, 2)
            rate = ('%+.2f%%' if pct != 0 else '%.2f%%') % (0.0 if pct == 0 else pct)
        else:
            rate = 'n/a'
        self.text(15, 151, 'Return ' + rate, color=MUTED, limit=137)
        self.text(305, 151, stamp, right=True, color=MUTED)

    def progress(self, completed, total, symbol):
        self.header('Fetching quotes')
        self.text(15, 55, symbol or 'Finishing refresh', 1)
        self.fb.fill_rect(15, 96, 290, 6, wire(LINE))
        filled = (290 * completed // total) if total else 0
        if filled:
            self.fb.fill_rect(15, 96, filled, 6, wire(MINT))
        self.text(15, 118, '%d of %d quotes checked' % (completed, total), color=MUTED)
        self.text(305, 118, '%d left' % (total - completed), right=True)

    def status(self, lines):
        self.header(lines[0])
        self.fb.hline(15, 43, 290, wire(LINE))
        y = 56
        for i, line in enumerate(lines[1:]):
            self.text(15, y, str(line), 1 if i == 0 else 0, WHITE if i == 0 else MUTED, limit=290)
            y += 30
