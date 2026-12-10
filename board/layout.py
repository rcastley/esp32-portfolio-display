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
    def __init__(self, fb, cache_fonts=True):
        self.fb = fb
        self.fonts = []
        self._font_file = None if cache_fonts else open('type.bin', 'rb')
        self._glyph_buf = None
        f = self._font_file or open('type.bin', 'rb')
        try:
            max_slot = 0
            for chars in (TEXT, TEXT, NUMBERS, NUMBERS):
                w, h, count = f.read(3)
                if count != len(chars):
                    raise ValueError('Invalid display font')
                widths = f.read(count)
                slot = w * h // 2
                if slot > max_slot:
                    max_slot = slot
                if cache_fonts:
                    data = memoryview(bytearray(f.read(slot * count)))
                else:
                    data = f.tell()
                    f.seek(data + slot * count)
                self.fonts.append((chars, widths, w, h, slot, data))
            if not cache_fonts:
                self._glyph_buf = bytearray(max_slot)
        finally:
            if cache_fonts:
                f.close()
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
        y0 = getattr(self.fb, 'y0', None)
        if y0 is not None and (y + h <= y0 or y >= y0 + self.fb.h):
            return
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
        if self._font_file is None:
            for i in indices:
                glyph = framebuf.FrameBuffer(data[i*slot:(i+1)*slot], w, h, framebuf.GS4_HMSB)
                self.fb.blit(glyph, x, y, wire(BG), palette)
                x += widths[i]
        else:
            buf = memoryview(self._glyph_buf)[:slot]
            glyph = framebuf.FrameBuffer(self._glyph_buf, w, h, framebuf.GS4_HMSB)
            for i in indices:
                self._font_file.seek(data + i * slot)
                self._font_file.readinto(buf)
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

    def portfolio(self, name, currency, value, day, gain, cost, stamp, account="", nav="", privacy=False):
        self.header(name, (account + " / " if account else "") + currency)
        prefix = {'GBP':'£', 'EUR':'€', 'USD':'$'}.get(currency, '')
        prev = value - day
        day_pct = round(day * 100 / prev, 2) if prev else 0.0
        open_pct = round(gain * 100 / cost, 2) if cost else None
        pct_str = lambda v: ('%+.2f%%' if v != 0 else '%.2f%%') % (0.0 if v == 0 else v)
        pct_col = lambda v: MINT if v > 0 else CORAL if v < 0 else WHITE

        if privacy:
            self.text(14, 48, prefix + ' ----', 2, MUTED, limit=255 if nav else 306)
        else:
            balance = prefix + amount(value)
            self.text(14, 40, balance, 3 if len(balance) <= 12 else 2, limit=255 if nav else 306)
        if nav:
            self.text(305, 56, nav, color=MUTED, right=True)
        self.fb.hline(15, 85, 290, wire(LINE))
        self.fb.vline(159, 97, 40, wire(LINE))

        # Left column: Day change (with % on label row, or % as main figure in privacy mode)
        self.text(15, 95, 'Day change', color=MUTED)
        if privacy:
            self.text(15, 115, pct_str(day_pct), 2, pct_col(day_pct), limit=135)
        else:
            self.text(150, 95, pct_str(day_pct), color=pct_col(day_pct) if day_pct != 0 else MUTED, right=True)
            rounded = round(day, 2)
            number = amount(rounded, True)
            self.text(15, 115, number, 2 if len(number) <= 10 else 1, pct_col(rounded), limit=135)

        # Right column: Open gain / loss
        self.text(174, 95, 'Open gain / loss', color=MUTED)
        if privacy:
            rate = pct_str(open_pct) if open_pct is not None else 'n/a'
            self.text(174, 115, rate, 2, pct_col(open_pct) if open_pct is not None else MUTED, limit=135)
        else:
            rounded = round(gain, 2)
            number = amount(rounded, True)
            self.text(174, 115, number, 2 if len(number) <= 10 else 1, pct_col(rounded), limit=135)

        self.fb.hline(15, 145, 290, wire(LINE))
        left_foot = 'Privacy mode' if privacy else ('Return ' + (pct_str(open_pct) if open_pct is not None else 'n/a'))
        self.text(15, 151, left_foot, color=MUTED, limit=137)
        self.text(305, 151, stamp, right=True, color=MUTED)

    def movers(self, gainers, losers, stamp, nav=""):
        self.header('Top movers', 'Today')
        self.fb.hline(15, 40, 290, wire(LINE))
        self.fb.vline(159, 48, 88, wire(LINE))
        for x, rx, title, items, color in (
            (15, 150, 'Gainers', gainers, MINT),
            (174, 305, 'Losers', losers, CORAL),
        ):
            self.text(x, 48, title, color=MUTED)
            if not items:
                self.text(x, 76, 'None', color=MUTED)
            for idx, (sym, pct) in enumerate(items[:2]):
                y = 74 + idx * 32
                self.text(x, y, sym, 1, WHITE, limit=76)
                self.text(rx, y + 2, '%+.2f%%' % pct, 0, color, right=True)
        self.fb.hline(15, 145, 290, wire(LINE))
        self.text(15, 151, nav or 'Daily %', color=MUTED, limit=137)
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

    def splash(self, subtitle=''):
        self.fb.fill(wire(BG))
        # Centered 64x64 FolioMini icon tile (x=128..192, y=24..88)
        ix, iy, s = 128, 24, 64
        tile, border, halo = wire(0x182836), wire(0x314658), wire(0x285A48)
        self.fb.fill_rect(ix + 4, iy + 1, s - 8, s - 2, tile)
        self.fb.fill_rect(ix + 1, iy + 4, s - 2, s - 8, tile)
        self.fb.fill_rect(ix + 2, iy + 2, s - 4, s - 4, tile)
        self.fb.hline(ix + 4, iy, s - 8, border)
        self.fb.hline(ix + 4, iy + s - 1, s - 8, border)
        self.fb.vline(ix, iy + 4, s - 8, border)
        self.fb.vline(ix + s - 1, iy + 4, s - 8, border)
        # Signature gold bar
        self.fb.fill_rect(ix + 13, iy + 17, 6, 30, wire(GOLD))
        # Ascending mint sparkline (3px thick)
        pts = ((ix + 26, iy + 43), (ix + 35, iy + 33), (ix + 41, iy + 37), (ix + 49, iy + 23))
        mint = wire(MINT)
        for a, b in zip(pts, pts[1:]):
            for dy in (-1, 0, 1):
                self.fb.line(a[0], a[1] + dy, b[0], b[1] + dy, mint)
        # Glowing LED pip at sparkline tip
        px, py = pts[-1]
        self.fb.fill_rect(px - 4, py - 4, 9, 9, halo)
        self.fb.fill_rect(px - 3, py - 3, 7, 7, mint)
        self.fb.fill_rect(px - 1, py - 1, 3, 3, wire(WHITE))
        # Centered brand name and subtitle
        for label, y, font, color in (('FolioMini', 102, 1, WHITE), (subtitle, 132, 0, MUTED)):
            if not label:
                continue
            chars, widths = self.fonts[font][0], self.fonts[font][1]
            w = sum(widths[chars.find(c) if c in chars else chars.find('?')] for c in label)
            self.text((320 - w) // 2, y, label, font, color)
