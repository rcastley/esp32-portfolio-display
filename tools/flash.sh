#!/usr/bin/env bash
# Guided USB installer for the Waveshare ESP32-S3-LCD-1.47 (original model).
set -euo pipefail
shopt -s nullglob
usage() { echo "Usage: tools/flash.sh [path/to/portfolio.json]"; }
case ${1:-} in -h|--help) usage; exit 0;; esac
(( $# <= 1 )) || { usage >&2; exit 2; }
root=$(cd "$(dirname "$0")/.." && pwd)
portfolio=${1:-"$root/portfolio.json"}
if [[ $# == 0 && ! -f $portfolio ]]; then portfolio="$root/board/portfolio.json"; fi
image="$root/firmware/ESP32_GENERIC_S3-SPIRAM_OCT-20260824-v1.29.0.bin"
for tool in python3 whiptail esptool mpremote; do
    command -v "$tool" >/dev/null || { echo "Missing $tool. See README.md for installation." >&2; exit 1; }
done
umask 077
stage=$(mktemp -d "${TMPDIR:-/tmp}/portfolio-install.XXXXXXXX")
trap 'rm -rf "$stage"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
dialog() { whiptail --title 'ESP32 portfolio installer' "$@" 3>&1 1>&2 2>&3; }
die() { echo "$*" >&2; exit 1; }

# Freeze and validate everything before the board can be erased.
for file in layout.py type.bin lcd.py market.py root.der main.py; do cp "$root/board/$file" "$stage/"; done
[[ -r $portfolio ]] || die "Missing portfolio.json. Download it from import.html or pass its path."
cp "$portfolio" "$stage/portfolio.json"
cd "$stage"
python3 - "$image" <<'PY'
import hashlib, json, math, re, sys
from pathlib import Path
digest = hashlib.sha256(Path(sys.argv[1]).read_bytes()).hexdigest()
if digest != 'ab24eadfe3ef0e6ee38834d730e648def7cd82f3fa51ee0bbc59c29a6e1bd176':
    sys.exit('Bundled firmware checksum mismatch.')
positions = json.loads(Path('portfolio.json').read_text()).get('positions')
if not isinstance(positions, list) or not positions:
    sys.exit('Portfolio needs at least one position.')
for i, p in enumerate(positions, 1):
    try:
        assert isinstance(p['broker'], str) and p['broker'].strip()
        assert re.fullmatch(r'[A-Z0-9][A-Z0-9.^=-]{0,19}', p['symbol'])
        assert re.fullmatch(r'[A-Z]{3}', p['currency'])
        for key in ('shares', 'cost'):
            assert type(p[key]) in (int, float) and math.isfinite(p[key])
        assert p['shares'] > 0 and p['cost'] >= 0
    except (KeyError, TypeError, AssertionError):
        sys.exit(f'Invalid portfolio entry {i}. Export again from import.html.')
PY
if [[ -f "$root/board/wifi.py" ]]; then
    cp "$root/board/wifi.py" wifi.py
else
    ssid=$(dialog --inputbox '2.4 GHz Wi-Fi network name' 10 65) || exit 1
    [[ -n $ssid ]] || die 'Wi-Fi network name is required.'
    password=$(dialog --passwordbox 'Wi-Fi password' 10 65) || exit 1
    # Use stdin so the password is never part of a command line.
    printf '%s\0%s' "$ssid" "$password" | python3 -c 'import sys; s,p=sys.stdin.buffer.read().decode().split("\0"); print("SSID =",repr(s)); print("PASSWORD =",repr(p))' >wifi.py
    unset password
fi

python3 - <<'PY'
import ast
from pathlib import Path
for path in Path('.').glob('*.py'):
    compile(path.read_bytes(), path.name, 'exec')
settings = {}
for node in ast.parse(Path('wifi.py').read_text()).body:
    if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
        settings[node.targets[0].id] = ast.literal_eval(node.value)
if not isinstance(settings.get('SSID'), str) or not settings['SSID'] or not isinstance(settings.get('PASSWORD'), str) or settings['SSID'] == 'your Wi-Fi name':
    raise SystemExit('Set SSID and PASSWORD in board/wifi.py or remove it to enter Wi-Fi interactively.')
PY
backlight=$(dialog --menu 'Choose the LCD backlight wiring' 13 70 2 \
    46 'GPIO 46 - 1.47B (F1 dash default)' \
    48 'GPIO 48 - original 1.47') || exit 1
case "$backlight" in 46|48) ;; *) die 'Expected GPIO 46 or 48.';; esac
printf 'BACKLIGHT_PIN = %s\n' "$backlight" > lcd_config.py

pick_port() {
    local p ports items
    while :; do
        ports=(/dev/cu.usbmodem* /dev/cu.usbserial* /dev/ttyACM* /dev/ttyUSB*)
        if (( ${#ports[@]} )); then
            items=()
            for p in "${ports[@]}"; do items+=("$p" "USB serial"); done
            port=$(dialog --menu "$1" 16 72 6 "${items[@]}") || exit 1
            return
        fi
        dialog --yes-button Retry --yesno 'No USB serial ports found. Connect the board and retry?' 10 68 || exit 1
    done
}
dialog --msgbox 'Connect the ESP32-S3-LCD-1.47. Hold BOOT, press and release RESET, then release BOOT.' 10 68
pick_port 'Select the board in download mode'
esptool --chip esp32s3 --port "$port" --before no-reset --after no-reset chip-id || die 'Could not confirm ESP32-S3. Check the port and download mode.'
dialog --defaultno --yes-button 'Erase and install' --no-button Cancel --yesno \
    "Erase ALL firmware and files on $port and install MicroPython 1.29.0 plus the portfolio display?" 11 72 || exit 1

esp=(esptool --chip esp32s3 --port "$port" --before no-reset --after no-reset)
"${esp[@]}" erase-flash
"${esp[@]}" --baud 460800 write-flash 0 "$image" || {
    dialog --msgbox 'Write failed. Hold BOOT, press and release RESET, then release BOOT to retry at standard speed.' 11 68
    pick_port 'Select the board in download mode again'
    esptool --chip esp32s3 --port "$port" --before no-reset --after no-reset write-flash 0 "$image"
}

dialog --msgbox 'Firmware written. Press and release RESET with BOOT released. Wait for USB to reconnect, then choose OK.' 11 68
pick_port 'Select the board running MicroPython (its port may have changed)'
mp=(mpremote connect "$port" resume)
ready=0
for attempt in {1..10}; do
    if "${mp[@]}" exec "import sys, os, ssl, framebuf, ntptime; assert sys.implementation.name == 'micropython' and sys.implementation.version[:3] == (1,29,0) and 'ESP32S3' in os.uname().machine"; then ready=1; break; fi
    sleep 1
done
(( ready )) || die 'MicroPython did not respond as expected. Check the runtime port and RESET button.'
files=(root.der lcd_config.py layout.py type.bin lcd.py market.py wifi.py portfolio.json main.py)
"${mp[@]}" fs cp "${files[@]}" :
# Compare hashes without copying holdings or credentials to the console.
verify=$(python3 - "${files[@]}" <<'PY'
import hashlib, sys
from pathlib import Path
print('import hashlib, binascii')
for name in sys.argv[1:]:
    digest = hashlib.sha256(Path(name).read_bytes()).hexdigest()
    print(f"with open({name!r}, 'rb') as f: assert binascii.hexlify(hashlib.sha256(f.read()).digest()) == {digest.encode()!r}, {name!r}")
PY
)
"${mp[@]}" exec "$verify"
"${mp[@]}" reset
echo 'Portfolio files verified. The board is restarting.'
