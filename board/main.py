import asyncio
import gc
import time
import sys
import io
from machine import Pin
from lcd import Screen
from market import MOVERS, overall_key

screen = Screen()
screen.splash("Starting display")
time.sleep_ms(1200)


stage = 'Startup'
state = {'pages': {}, 'keys': [], 'status': None, 'progress': None, 'synced': False, 'base_currency': 'GBP', 'privacy': False}


REFRESH_SECONDS = 30 * 60
RETRY_SECONDS = 60


def imported_pages(positions, base_currency='GBP'):
    costs = {}
    for p in positions:
        broker = p['broker']
        account = p.get('account', '') if broker == 'Trading 212' else ''
        pie = p.get('pie', '') if account else ''
        for name in ((pie, '') if pie else ('',)):
            key = (broker, account, p['currency'], name)
            costs[key] = costs.get(key, 0) + p['cost']
    pages = {}
    for key, cost in costs.items():
        broker, account, currency, pie = key
        tag = 'ISA' if account == 'Stocks ISA' else account
        title = (pie or 'Imported Pies') if account else broker
        pages[key] = [title, tag or broker, 'Invested: %s %.2f' % (currency, cost), 'Waiting for quotes']
    cost_line = 'Waiting for exchange rates'
    if all(p['currency'] == base_currency for p in positions):
        cost_line = 'Invested: %s %.2f' % (base_currency, sum(p['cost'] for p in positions))
    overall = overall_key(base_currency)
    pages[overall] = [overall[0], 'All imported holdings', cost_line, 'Waiting for quotes']
    return pages


def sort_keys(pages, base_currency='GBP'):
    overall = overall_key(base_currency)
    return sorted(pages, key=lambda k: (k != overall, k != MOVERS, k[0] != 'Trading 212', k[0], k[1] != 'Stocks ISA', k[1], k[2], k[3]))


def build_pages(groups, previous):
    pages = {}
    stamp = time.gmtime()
    stamp_text = 'Fetched %02d:%02d UTC' % (stamp[3], stamp[4])
    for key, g in groups.items():
        if key == MOVERS:
            pages[key] = ('movers', g['gainers'], g['losers'], stamp_text)
            continue
        broker, account, currency, pie = key
        tag = 'ISA' if account == 'Stocks ISA' else account
        title = (pie or 'Imported Pies') if account else broker
        if g['errors']:
            old = previous.get(key)
            if isinstance(old, tuple):
                pages[key] = old[:6] + ('Err: ' + g['errors'][0], old[7])
            else:
                base = old[:3] if isinstance(old, list) else [title, tag or broker, '']
                pages[key] = base + ['No quote: ' + g['errors'][0]]
            continue
        value, cost = g['value'], g['cost']
        pages[key] = (title, currency, value, value-g['previous'], value-cost, cost, stamp_text, tag)
    return pages


def progress(completed, total, symbol):
    state['progress'] = (completed, total, symbol)


def load_portfolio():
    import json
    with open('portfolio.json') as f:
        data = json.load(f)
    positions = data['positions']
    if not positions:
        raise ValueError('Empty portfolio')
    base = data.get('base_currency', 'GBP')
    if base not in ('GBP', 'USD', 'EUR'):
        base = 'GBP'
    return positions, base, bool(data.get('privacy', False))


def load_positions():
    return load_portfolio()[0]


async def refresh():
    global stage
    stage = 'Load configuration'
    import network
    import ntptime
    from market import refresh_quotes
    import wifi
    stage = 'Connect Wi-Fi'
    gc.collect()
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    if not wlan.isconnected():
        state['status'] = ['Portfolio', 'Connecting Wi-Fi']
        try:
            wlan.disconnect()
        except OSError:
            pass
        wlan.connect(wifi.SSID, wifi.PASSWORD)
        for _ in range(40):
            if wlan.isconnected():
                break
            await asyncio.sleep_ms(500)
        if not wlan.isconnected():
            raise OSError('Wi-Fi unavailable')
    stage = 'Sync clock'
    if time.gmtime()[0] < 2024 or not state["synced"]:
        ntptime.settime()
        state["synced"] = True
    stage = 'Fetch quotes'
    state['status'] = None
    base = state['base_currency']
    groups = await refresh_quotes(load_positions, progress, workers=2 if screen.has_psram else 1, base_currency=base)
    stage = 'Build account pages'
    pages = build_pages(groups, state['pages'])
    state['pages'] = pages
    state['keys'] = sort_keys(pages, base)
    state['progress'] = None


async def refresh_loop():
    while True:
        delay = REFRESH_SECONDS
        try:
            await refresh()
        except Exception as exc:
            delay = RETRY_SECONDS
            trace = io.StringIO()
            sys.print_exception(exc, trace)
            diagnostic = trace.getvalue()
            print(stage, diagnostic)
            location = ''
            for line in diagnostic.splitlines():
                if line.strip().startswith('File "'):
                    location = line.strip().split(', in ')[0].replace('File "', '').replace('", line ', ':')
            state['status'] = [stage, type(exc).__name__, str(exc), location]
            state['progress'] = None
        finally:
            gc.collect()
        await asyncio.sleep(delay)


async def display_loop():
    button = Pin(screen.button_pin, Pin.IN, Pin.PULL_UP)
    button2 = Pin(screen.button2_pin, Pin.IN, Pin.PULL_UP) if screen.button2_pin is not None else None
    selected = None
    pressed = not button.value()
    raw = pressed
    changed = time.ticks_ms()
    press_at = changed
    long_handled = False
    priv_handled = False
    pressed2 = (not button2.value()) if button2 is not None else False
    raw2 = pressed2
    changed2 = changed
    paused = False
    switch_at = changed
    while True:
        keys = state['keys']
        pages = state['pages']
        progress_now = state['progress']
        status_now = state['status']
        delta = 0
        sample = not button.value()
        now = time.ticks_ms()
        if sample != raw:
            raw = sample
            changed = now
        if raw != pressed and time.ticks_diff(now, changed) >= 35:
            pressed = raw
            if pressed:
                press_at = now
                long_handled = False
                priv_handled = False
            elif not long_handled:
                delta = 1
        if pressed and not long_handled and time.ticks_diff(now, press_at) >= 600:
            paused = not paused
            long_handled = True
            switch_at = time.ticks_add(now, 8000)
        if pressed and long_handled and not priv_handled and time.ticks_diff(now, press_at) >= 2000:
            paused = not paused  # undo the 0.6s pause toggle
            state['privacy'] = not state['privacy']
            priv_handled = True
            switch_at = time.ticks_add(now, 8000)

        if button2 is not None:
            sample2 = not button2.value()
            if sample2 != raw2:
                raw2 = sample2
                changed2 = now
            if raw2 != pressed2 and time.ticks_diff(now, changed2) >= 35:
                pressed2 = raw2
                if pressed2:
                    delta = -1

        if screen.poll_touch():
            delta = 1

        if keys:
            if selected not in keys:
                selected = keys[0]
                switch_at = time.ticks_add(now, 8000)
            elif delta or (not paused and time.ticks_diff(now, switch_at) >= 0):
                step = delta or 1
                selected = keys[(keys.index(selected) + step) % len(keys)]
                switch_at = time.ticks_add(now, 8000)
            page = pages.get(selected)
            nav = '%d/%d%s' % (keys.index(selected) + 1, len(keys), ' ||' if paused else '')
            if isinstance(page, tuple) and page[0] == 'movers':
                screen.led(0, 0, 0)
                stamp = ('Updating %d/%d' % progress_now[:2]) if progress_now else ('Refresh delayed' if status_now else page[3])
                screen.movers(page[1], page[2], stamp, nav)
            elif isinstance(page, tuple):
                day = round(page[3], 2)
                screen.led(0, 20, 0) if day > 0 else screen.led(20, 0, 0) if day < 0 else screen.led(0, 0, 0)
                if progress_now:
                    done, total, _ = progress_now
                    page = page[:6] + ('Updating %d/%d' % (done, total), page[7])
                elif status_now:
                    page = page[:6] + ('Refresh delayed', page[7])
                screen.portfolio(*(page + (nav, state['privacy'])))
            elif page is not None:
                screen.led(0, 0, 0)
                if progress_now:
                    done, total, symbol = progress_now
                    screen.show(page[:3] + ['Quotes %d/%d  %s' % (done, total, symbol)])
                elif status_now:
                    screen.show(page[:3] + [status_now[0] + ' delayed'])
                else:
                    screen.show(page)
        elif progress_now:
            screen.led(0, 0, 0)
            screen.progress(*progress_now)
        elif status_now:
            screen.led(0, 0, 0)
            screen.show(status_now)
        await asyncio.sleep_ms(50)


async def run_app():
    await asyncio.gather(refresh_loop(), display_loop())


def main():
    positions, base, privacy = load_portfolio()
    pages = imported_pages(positions, base)
    del positions
    state['base_currency'] = base
    state['privacy'] = privacy
    state['pages'] = pages
    state['keys'] = sort_keys(pages, base)
    gc.collect()
    asyncio.run(run_app())


try:
    main()
except Exception as exc:
    sys.print_exception(exc)
    screen.led(0, 0, 0)
    screen.show(['Portfolio', 'Startup error', str(exc)])
