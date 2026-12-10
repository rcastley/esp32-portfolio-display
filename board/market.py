import asyncio
import gc
import json
import ssl

HOST = 'query1.finance.yahoo.com'


def overall_key(base_currency='GBP'):
    return ('Overall total', '', base_currency, '')


OVERALL = overall_key('GBP')
MOVERS = ('Top movers', '', '', '')


class QuoteConnection:
    """One worker owns one TLS stream. Reuse it while HTTP framing permits."""
    def __init__(self, ctx):
        self.ctx = ctx
        self.reader = self.writer = None

    async def close(self):
        if self.writer:
            writer = self.writer
            self.reader = self.writer = None
            writer.close()
            await writer.wait_closed()

    async def quote(self, symbol):
        if not symbol or not all(c in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.^=-' for c in symbol):
            raise ValueError('Invalid quote symbol')
        reused = self.writer is not None
        try:
            return await self.request(symbol)
        except (OSError, EOFError):
            await self.close()
            if not reused:
                raise
            return await self.request(symbol)

    async def request(self, symbol):
        if self.writer is None:
            gc.collect()
            self.reader, self.writer = await asyncio.open_connection(HOST, 443, ssl=self.ctx)
        path = '/v8/finance/chart/' + symbol + '?range=1d&interval=1d'
        self.writer.write(('GET ' + path + ' HTTP/1.1\r\nHost: ' + HOST +
                           '\r\nUser-Agent: Mozilla/5.0\r\nAccept-Encoding: identity\r\n\r\n').encode())
        await self.writer.drain()
        status = (await self.reader.readline()).split()
        if not status:
            raise EOFError('Connection closed')
        if len(status) < 2 or status[1] != b'200':
            raise ValueError('Quote HTTP ' + (status[1].decode() if len(status)>1 else '?'))
        length = None
        close_after = False
        chunked = False
        while True:
            header = (await self.reader.readline()).lower()
            if header in (b'\r\n', b'\n'):
                break
            if not header:
                raise EOFError('Incomplete HTTP headers')
            if header.startswith(b'content-length:'):
                length = int(header.split(b':', 1)[1])
            elif header.startswith(b'connection:') and b'close' in header:
                close_after = True
            elif header.startswith(b'transfer-encoding:') and b'chunked' in header:
                chunked = True
        if chunked:
            body = bytearray()
            while True:
                size = int((await self.reader.readline()).split(b';', 1)[0].strip(), 16)
                if not size:
                    # May have trailers. Close to avoid reusing a partially drained stream.
                    await self.close()
                    break
                if size < 0 or len(body) + size > 48000:
                    raise ValueError('Oversized quote')
                body.extend(await self.reader.readexactly(size))
                if await self.reader.readexactly(2) != b'\r\n':
                    raise ValueError('Invalid chunk')
        elif length is not None:
            if not 0 < length <= 48000:
                raise ValueError('Invalid quote length')
            body = await self.reader.readexactly(length)
        else:
            body = bytearray()
            while True:
                block = await self.reader.read(2048)
                if not block:
                    break
                body.extend(block)
                if len(body) > 48000:
                    raise ValueError('Oversized quote')
            close_after = True
        if close_after:
            await self.close()
        meta = json.loads(body.decode())['chart']['result'][0]['meta']
        return meta['regularMarketPrice'], meta['chartPreviousClose'], meta['currency'], meta['regularMarketTime']


async def refresh_quotes(load_positions, progress, workers=2, base_currency='GBP'):
    positions = load_positions() if callable(load_positions) else load_positions
    symbols = set()
    sym_currencies = {}
    rates = set()
    for p in positions:
        sym, cur = p['symbol'], p['currency']
        symbols.add(sym)
        if cur != base_currency:
            rates.add(cur + base_currency + '=X')
        sym_currencies.setdefault(sym, set()).add(cur)
    if callable(load_positions):
        del positions
        gc.collect()

    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.verify_mode = ssl.CERT_REQUIRED
    with open('root.der', 'rb') as f:
        ctx.load_verify_locations(cadata=f.read())
    cache = {}
    rate_limited = False

    async def load(todo, phase):
        nonlocal rate_limited
        pending = sorted(todo, reverse=True)
        total = len(pending)
        completed = 0

        async def worker():
            nonlocal completed, rate_limited
            connection = QuoteConnection(ctx)
            try:
                while pending:
                    symbol = pending.pop()
                    progress(completed, total, phase + symbol)
                    try:
                        cache[symbol] = await asyncio.wait_for(connection.quote(symbol), 15)
                    except Exception as exc:
                        print('Fetch failed', symbol, repr(exc))
                        await connection.close()
                        if str(exc) == 'Quote HTTP 429':
                            rate_limited = True
                            pending.clear()
                    completed += 1
                    progress(completed, total, phase + symbol)
            finally:
                await connection.close()

        if pending:
            if workers > 1:
                await asyncio.gather(*(worker() for _ in range(workers)))
            else:
                await worker()

    await load(symbols, '')
    if not rate_limited:
        for sym, curs in sym_currencies.items():
            data = cache.get(sym)
            if data:
                unit = 'GBP' if data[2] in ('GBp', 'GBX') else data[2]
                for cur in curs:
                    if unit != cur:
                        rates.add(unit + cur + '=X')
        await load(rates.difference(cache), 'FX ')
    del ctx, symbols, sym_currencies, rates
    gc.collect()
    positions = load_positions() if callable(load_positions) else positions
    totals = calculate(positions, cache.__getitem__, base_currency=base_currency)
    # Compute top 2 daily gainers and losers across distinct stock tickers
    moves = []
    for sym, data in cache.items():
        if sym.endswith('=X'):
            continue
        price, prev = data[0], data[1]
        if price > 0 and prev > 0:
            pct = round((price - prev) * 100 / prev, 2)
            if pct != 0:
                moves.append((pct, sym))
    if moves:
        moves.sort(reverse=True)
        gainers = [(sym, pct) for pct, sym in moves if pct > 0][:2]
        losers = [(sym, pct) for pct, sym in reversed(moves) if pct < 0][:2]
        if gainers or losers:
            totals[MOVERS] = {'gainers': gainers, 'losers': losers}
    return totals


def calculate(positions, fetch, progress=None, base_currency='GBP'):
    cache = {}
    def get(symbol):
        if symbol not in cache:
            cache[symbol] = fetch(symbol)
        return cache[symbol]

    totals = {}
    for completed, p in enumerate(positions):
        if progress:
            progress(completed, len(positions), p['symbol'])
        currency = p['currency']
        broker = p['broker']
        account = p.get('account', '') if broker == 'Trading 212' else ''
        pie = p.get('pie', '') if account else ''
        key = (broker, account, currency, pie)
        group = totals.setdefault(key, {'value': 0, 'cost': 0, 'previous': 0, 'asof': None, 'errors': []})
        try:
            price, previous, unit, asof = get(p['symbol'])
            scale = 1
            if unit == 'GBp' or unit == 'GBX':
                unit, scale = 'GBP', 0.01
            if unit != currency:
                rate = get(unit + currency + '=X')[0]
                if rate <= 0:
                    raise ValueError('FX rate')
                scale *= rate
            if price <= 0 or previous <= 0 or not asof:
                raise ValueError('Incomplete quote')
            group['value'] += price * scale * p['shares']
            group['previous'] += previous * scale * p['shares']
            group['cost'] += p['cost']
            group['asof'] = min(group['asof'] or asof, asof)
        except Exception as exc:
            print('Quote failed', p['symbol'], exc)
            group['errors'].append(p['symbol'])
    if progress and positions:
        progress(len(positions), len(positions), '')
    # At this point every group contains disjoint imported lots. Sum before
    # adding the account overviews, which reference those same holdings.
    overall = {'value': 0, 'cost': 0, 'previous': 0, 'asof': None, 'errors': []}
    for (_, _, currency, _), group in totals.items():
        overall['errors'].extend(group['errors'])
        scale = 1
        if currency != base_currency:
            pair = currency + base_currency + '=X'
            try:
                scale = get(pair)[0]
                if not scale > 0:
                    raise ValueError('Invalid FX rate')
            except Exception:
                overall['errors'].append(pair)
                continue
        for field in ('value', 'previous', 'cost'):
            overall[field] += group[field] * scale
        if group['asof'] is not None:
            overall['asof'] = min(overall['asof'] or group['asof'], group['asof'])
    # Build each account overview from its disjoint Pie totals.
    for (broker, account, currency, pie), group in list(totals.items()):
        if not pie:
            continue
        overview = totals.setdefault((broker, account, currency, ''),
                                     {'value': 0, 'cost': 0, 'previous': 0, 'asof': None, 'errors': []})
        for key in ('value', 'previous', 'cost'):
            overview[key] += group[key]
        overview['errors'].extend(group['errors'])
        if group['asof'] is not None:
            overview['asof'] = min(overview['asof'] or group['asof'], group['asof'])
    totals[overall_key(base_currency)] = overall
    return totals
