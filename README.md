<p align="left">
  <img src="docs/logo.svg" alt="FolioMini logo" width="44" height="44" align="absmiddle" />
  &nbsp;
</p>

# FolioMini

Standalone MicroPython portfolio display for small ESP32 LCD boards. Shows live **Trading 212** (Stocks ISA & Invest Pies) and **E*TRADE** valuations over Wi-Fi with no API keys or cloud servers.

### Supported boards

| Board | Screen | RGB LED | Controls | Wi-Fi |
|---|---|---|---|---|
| **Waveshare ESP32-S3-LCD-1.47B** *(Recommended)* | 320×172 ST7789 | GPIO 38 | BOOT tap (next) / hold (pause) | 2.4 GHz |
| **Waveshare ESP32-C6-Touch-LCD-1.47** | 320×172 JD9853 | None | Touch tap or BOOT | 2.4 GHz |
| **LilyGo T-Display-S3 (1.9")** | 320×170 ST7789 | None | BOOT next/pause, GPIO 14 prev | 2.4 GHz |

[Waveshare board wiki](https://www.waveshare.com/wiki/ESP32-S3-LCD-1.47)

### Display preview

![ESP32-S3-LCD-1.47B display mockup](docs/board-preview.svg)

![ESP32-S3-LCD-1.47B Top movers page mockup](docs/movers-preview.svg)

### FolioMini web builder (`import.html`)

![FolioMini web UI mockup](docs/webui-preview.svg)

---

## Quick start

### 1. Prerequisites (macOS)

Install the USB flashing tools:

```sh
brew install newt esptool
pipx install mpremote
```

### 2. Build `portfolio.json`

1. Open `import.html` directly in your desktop browser (100% offline — files never leave your machine).
2. **Trading 212:** Select **Stocks ISA** or **Invest**, pick the cost currency, and drop one or more exported Pie CSVs (`Slice`, `Owned quantity`, `Invested value`).
3. **E*TRADE:** Switch to **E*TRADE** and drop either an expanded **By Benefit Type** workbook (`.xlsx`, sellable lots only) or a **Portfolios > Positions** summary CSV (`Symbol`, `Qty #`, `Price Paid $`).
4. Review the Yahoo Finance ticker suffixes in the table (e.g. `.L` for London listings). In the right-hand **Display** panel, choose your **Overall** currency (`GBP`, `USD`, or `EUR`), optionally toggle **Privacy (% only)**, and check the live screen preview.
5. Click **Download portfolio.json** and save it in the project root. (You can also edit `"base_currency"` or `"privacy"` directly in `portfolio.json`.)

> **Updating later:** Click **Resume JSON** in `import.html` to reload your saved `portfolio.json`, drop only the Pie CSV (or E*TRADE file) that changed, and download again. Custom ticker suffixes are preserved automatically.

### 3. Flash the ESP32

Connect the board via USB and run the guided installer from the project root:

```sh
./tools/flash.sh
```

The installer verifies the bundled MicroPython 1.29.0 firmware and `portfolio.json`, prompts for your board and Wi-Fi credentials (or uses `board/wifi.py` if present), flashes MicroPython, copies and SHA-256 verifies all app files, and restarts the board.

---

## Updating an existing board

Replace `PORT` with your board's USB serial port (for example `/dev/cu.usbmodem*`).

**Update holdings only:**

```sh
mpremote connect PORT resume fs cp portfolio.json :portfolio.json
mpremote connect PORT resume reset
```

**Update display code only:**

```sh
mpremote connect PORT resume fs cp board/layout.py board/lcd.py board/market.py board/main.py :
mpremote connect PORT resume reset
```

---

## Using the display

- **Pages:** Cycles every 8 seconds through **Overall total** (in your chosen `GBP` / `USD` / `EUR` base currency), **Top movers** (top 2 daily gainers and losers), each Trading 212 account overview, individual Pies, and E*TRADE.
- **Metrics:** Shows market value, daily change (both value and `%`), open gain/loss, return `%`, and **`Fetched HH:MM UTC`**.
- **BOOT button:**
  - **Tap** (or tap the touchscreen on C6) to advance to the next page immediately.
  - **Hold (~0.6s)** to pause or resume auto-cycling (`||` appears next to the page counter).
  - **Hold (~2.0s)** to toggle **Privacy mode** (hides exact currency balances and shows `%` changes only — can also be set in `import.html`).
  - On **LilyGo T-Display-S3**, the second button (**GPIO 14**) steps to the previous page.
- **RGB LED (S3-1.47B, GPIO 38):** Glows **green** when the displayed page's Day change is up, **red** when down, and turns **off** on `0.00`, Top movers, or status screens.
- **Quotes & errors:** Fetches prices and FX rates from Yahoo Finance over certificate-verified TLS (`board/root.der`, DigiCert Global Root G2) every 30 minutes, retrying after 60 seconds on network failure. If a symbol fails to price, the footer shows `Err: SYMBOL` while retaining the last complete valuation.

---

## Testing quickly with sample data

Want to test a board before exporting your own broker CSVs? Pass the included `portfolio.example.json` to the installer:

```sh
./tools/flash.sh portfolio.example.json
```

---

## Manual install (Windows & Linux)

If you are on Windows or Linux (or prefer not to use `tools/flash.sh`), install Python 3, `esptool`, and `mpremote` (`pip install esptool mpremote`), then:

1. Copy `board/wifi.example.py` to `board/wifi.py` and enter your 2.4 GHz Wi-Fi `SSID` and `PASSWORD`.
2. Flash the matching MicroPython 1.29.0 image from `firmware/` at offset `0` (`esp32s3` for Waveshare S3-1.47B / LilyGo T-Display-S3, or `esp32c6` for Waveshare C6-Touch):
   ```sh
   esptool --chip esp32s3 --port PORT erase-flash
   esptool --chip esp32s3 --port PORT write-flash 0 firmware/ESP32_GENERIC_S3-SPIRAM_OCT-20260824-v1.29.0.bin
   ```
3. Create `board/lcd_config.py` so `board/lcd.py` knows which display driver and pins to use (`tools/flash.sh` generates this file automatically; if omitted, it defaults to Waveshare S3-1.47B):

   | Board | `board/lcd_config.py` contents | Extra file |
   | --- | --- | --- |
   | **Waveshare ESP32-S3-LCD-1.47B** | `BOARD = 'waveshare'`<br>`BACKLIGHT_PIN = 46` | *(none)* |
   | **Waveshare ESP32-C6-Touch-LCD-1.47** | `BOARD = 'waveshare_c6'` | *(none)* |
   | **LilyGo T-Display-S3** | `BOARD = 'tdisplay_s3'` | `board/lcd_i80.py` |

4. Reset the board, then copy the app files (include `board/lcd_i80.py` for LilyGo T-Display-S3):
   ```sh
   mpremote connect PORT resume fs cp board/root.der board/lcd_config.py board/layout.py board/type.bin board/lcd.py board/market.py board/wifi.py board/main.py portfolio.json :
   mpremote connect PORT resume reset
   ```

---

## Hardware links & troubleshooting

- **Boards:** [Waveshare ESP32-S3-LCD-1.47B](https://www.waveshare.com/wiki/ESP32-S3-LCD-1.47) · [Waveshare ESP32-C6-Touch-LCD-1.47](https://www.waveshare.com/wiki/ESP32-C6-Touch-LCD-1.47) · [LilyGo T-Display-S3](https://github.com/Xinyuan-LilyGO/T-Display-S3)
- **No USB port detected:** Make sure you are using a **data-capable USB-C cable** (many charging cables have no data lines). On S3 boards, hold **BOOT**, tap **RESET**, then release **BOOT** to enter download mode.
- **Wi-Fi won't connect:** All three supported boards use **2.4 GHz Wi-Fi only** (5 GHz-only SSIDs will not appear).
- **`No quote` / `Err: SYMBOL`:** Check the ticker on Yahoo Finance — non-US listings usually need an exchange suffix (e.g. `.L` for London, `.DE` for Xetra, `.TO` for Toronto).

---

## Contributing new brokers

PRs for additional brokers (IBKR, Freetrade, Vanguard, Hargreaves Lansdown, Fidelity, Schwab, etc.) are very welcome! The ESP32 only reads `portfolio.json`, so adding a broker is purely a parser in `import.html` emitting:

```json
{
  "base_currency": "GBP",
  "privacy": false,
  "positions": [
    {
      "broker": "Your Broker",
      "symbol": "VUSA.L",
      "shares": 25,
      "cost": 2100.0,
      "currency": "GBP",
      "account": "Optional account",
      "pie": "Optional group / Pie"
    }
  ]
}
```

---

## Notes & privacy

- **Valuation basis:** Market value = shares × latest price (converted at current FX). Daily change compares latest price against previous close at the same FX rate. Return = open gain ÷ invested cost. Cash, dividends, and closed positions are excluded.
- **Keep secrets local:** `board/wifi.py` and `portfolio.json` are listed in `.gitignore` so your Wi-Fi credentials and holdings stay private (`board/lcd_config.py` is also gitignored as generated per-board config).
- **Certificate pin:** If Yahoo Finance changes its root CA in the future, replace `board/root.der` with the new DER root certificate ([DigiCert root certificates](https://www.digicert.com/kb/digicert-root-certificates.htm)).

---

## License

Project code is licensed under the [MIT License](LICENSE). Bundled third-party assets retain their respective licenses (`vendor/JSZip-LICENSE.md`, `Inter-LICENSE.txt`, and MicroPython 1.29.0).
