<p align="left">
  <img src="docs/logo.svg" alt="FolioMini logo" width="44" height="44" align="absmiddle" />
  &nbsp;
</p>

# FolioMini

Standalone MicroPython portfolio display for small ESP32 LCD boards. Shows live **Trading 212** (Stocks ISA & Invest Pies) and **E*TRADE** valuations over Wi-Fi with no API keys or cloud servers.

### Supported boards

| Board | Screen | RGB LED | Controls | Wi-Fi |
|---|---|---|---|---|
| **Waveshare ESP32-S3-LCD-1.47B** | 320×172 ST7789 | GPIO 38 | BOOT tap (next) / hold (pause) | 2.4 GHz |
| **Waveshare ESP32-C5-LCD-1.47** | 320×172 ST7789 | GPIO 8 | BOOT tap (next) / hold (pause) | 2.4 & 5 GHz |
| **Waveshare ESP32-C6-Touch-LCD-1.47** | 320×172 JD9853 | None | Touch tap or BOOT | 2.4 GHz |
| **LilyGo T-Display-S3 (1.9")** | 320×170 ST7789 | None | BOOT next/pause, GPIO 14 prev | 2.4 GHz |

[Waveshare board wiki](https://www.waveshare.com/wiki/ESP32-S3-LCD-1.47)

### Display preview

![ESP32-S3-LCD-1.47B display mockup](docs/board-preview.svg)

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
4. Review the Yahoo Finance ticker suffixes in the table (e.g. `.L` for London listings) and check the **1.47" display preview**.
5. Click **Download portfolio.json** and save it in the project root.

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

- **Pages:** Cycles every 8 seconds through **Overall total (GBP)**, each Trading 212 account overview, individual Pies, and E*TRADE.
- **BOOT button:**
  - **Tap** to advance to the next page immediately.
  - **Hold (~0.6s)** to pause or resume auto-cycling (`||` appears next to the page counter).
- **RGB LED (GPIO38):** Glows **green** when the displayed page's Day change is up, **red** when down, and turns **off** on `0.00` or status screens.
- **Quotes & errors:** Fetches prices and FX rates from Yahoo Finance over certificate-verified TLS (`board/root.der`, DigiCert Global Root G2) every 30 minutes, retrying after 60 seconds on network failure. If a symbol fails to price, the footer shows `Err: SYMBOL` while retaining the last complete valuation.

---

## Notes & privacy

- **Valuation basis:** Market value = shares × latest price (converted at current FX). Daily change compares latest price against previous close at the same FX rate. Return = open gain ÷ invested cost. Cash, dividends, and closed positions are excluded.
- **Keep secrets local:** `board/wifi.py`, `board/lcd_config.py`, and `portfolio.json` are listed in `.gitignore`. Keep them private.
- **Certificate pin:** If Yahoo Finance changes its root CA in the future, replace `board/root.der` with the new DER root certificate ([DigiCert root certificates](https://www.digicert.com/kb/digicert-root-certificates.htm)).

---

## License

Project code is licensed under the [MIT License](LICENSE). Bundled third-party assets retain their respective licenses (`vendor/JSZip-LICENSE.md`, `Inter-LICENSE.txt`, and MicroPython 1.29.0).
