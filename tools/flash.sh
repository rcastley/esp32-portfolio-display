#!/usr/bin/env bash
# Guided USB installer for Waveshare 1.47" LCD boards (S3 / C5 / C6) and LilyGo T-Display-S3.
set -euo pipefail
shopt -s nullglob
usage() { echo "Usage: tools/flash.sh [path/to/portfolio.json]"; }
case ${1:-} in -h|--help) usage; exit 0;; esac
(( $# <= 1 )) || { usage >&2; exit 2; }
root=$(cd "$(dirname "$0")/.." && pwd)
portfolio=${1:-"$root/portfolio.json"}
if [[ $# == 0 && ! -f $portfolio ]]; then portfolio="$root/board/portfolio.json"; fi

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

board=$(dialog --menu 'Choose your ESP32 board' 16 72 4 \
    S3 'Waveshare ESP32-S3-LCD-1.47B (RGB LED)' \
    C5 'Waveshare ESP32-C5-LCD-1.47 (RGB LED, 2.4/5 GHz)' \
    C6 'Waveshare ESP32-C6-Touch-LCD-1.47 (Touch, no LED)' \
    TD 'LilyGo T-Display-S3 1.9" (2 buttons, no LED)') || exit 1

extra_files=()
case "$board" in
    S3)
        board_name='Waveshare ESP32-S3-LCD-1.47B'
        chip=esp32s3; expect_machine=ESP32S3; is_s3=1; after=no-reset; offset=0
        image="$root/firmware/ESP32_GENERIC_S3-SPIRAM_OCT-20260824-v1.29.0.bin"
        expect_sha='ab24eadfe3ef0e6ee38834d730e648def7cd82f3fa51ee0bbc59c29a6e1bd176'
        lcd_cfg="BOARD = 'waveshare'\nBACKLIGHT_PIN = 46\n"
        ;;
    TD)
        board_name='LilyGo T-Display-S3'
        chip=esp32s3; expect_machine=ESP32S3; is_s3=1; after=no-reset; offset=0
        image="$root/firmware/ESP32_GENERIC_S3-SPIRAM_OCT-20260824-v1.29.0.bin"
        expect_sha='ab24eadfe3ef0e6ee38834d730e648def7cd82f3fa51ee0bbc59c29a6e1bd176'
        extra_files=(lcd_i80.py)
        lcd_cfg="BOARD = 'tdisplay_s3'\n"
        ;;
    C5)
        board_name='Waveshare ESP32-C5-LCD-1.47'
        chip=esp32c5; expect_machine=ESP32C5; is_s3=0; after=hard-reset; offset=0x2000
        image="$root/firmware/ESP32_GENERIC_C5-20260824-v1.29.0.bin"
        expect_sha='24a9d43e2b97b191507b6c23ce6825f79a1b6e3292e51ffe4de2d5240bdc77d0'
        lcd_cfg="BOARD = 'waveshare_c5'\n"
        ;;
    C6)
        board_name='Waveshare ESP32-C6-Touch-LCD-1.47'
        chip=esp32c6; expect_machine=ESP32C6; is_s3=0; after=hard-reset; offset=0
        image="$root/firmware/ESP32_GENERIC_C6-20260824-v1.29.0.bin"
        expect_sha='3688ba4e2c3949e639f5772e99fdb0efa1258b162a496133f78c108434195c89'
        lcd_cfg="BOARD = 'waveshare_c6'\n"
        ;;
    *) die "Unsupported board: $board" ;;
esac

# Freeze and validate everything before the board can be erased.
for file in layout.py type.bin lcd.py market.py root.der main.py "${extra_files[@]}"; do
    cp "$root/board/$file" "$stage/"
done
[[ -r $portfolio ]] || die "Missing portfolio.json. Download it from import.html or pass its path."
cp "$portfolio" "$stage/portfolio.json"
cd "$stage"
printf "$lcd_cfg" > lcd_config.py

python3 - "$image" "$expect_sha" <<'PY'
import hashlib, json, math, re, sys
from pathlib import Path
digest = hashlib.sha256(Path(sys.argv[1]).read_bytes()).hexdigest()
if digest != sys.argv[2]:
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
    wifi_prompt='2.4 GHz Wi-Fi network name'
    [[ $board == C5 ]] && wifi_prompt='Wi-Fi network name (2.4 GHz or 5 GHz)'
    ssid=$(dialog --inputbox "$wifi_prompt" 10 65) || exit 1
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

if (( is_s3 )); then
    dialog --msgbox "Connect the $board_name. Hold BOOT, press and release RESET, then release BOOT." 10 68
    pick_port 'Select the board in download mode'
    esp=(esptool --chip "$chip" --port "$port" --before no-reset --after "$after")
else
    dialog --msgbox "Connect the $board_name via USB-C." 9 68
    pick_port "Select the $board_name USB port"
    esp=(esptool --chip "$chip" --port "$port" --after "$after")
fi

"${esp[@]}" chip-id || die "Could not confirm $board_name ($chip). Check the port and download mode."
dialog --defaultno --yes-button 'Erase and install' --no-button Cancel --yesno \
    "Erase ALL firmware and files on $port ($board_name) and install MicroPython 1.29.0 plus the portfolio display?" 11 72 || exit 1

"${esp[@]}" erase-flash
"${esp[@]}" --baud 460800 write-flash "$offset" "$image" || {
    dialog --msgbox 'Write failed at 460800 baud. Put the board in download mode if needed and retry at standard speed.' 11 68
    pick_port 'Select the board USB port again'
    esptool --chip "$chip" --port "$port" --after "$after" write-flash "$offset" "$image"
}

if (( is_s3 )); then
    dialog --msgbox 'Firmware written. Press and release RESET with BOOT released. Wait for USB to reconnect, then choose OK.' 11 68
    pick_port 'Select the board running MicroPython (its port may have changed)'
else
    sleep 3
    if [[ ! -e $port ]]; then
        pick_port 'Select the board running MicroPython'
    fi
fi

mp=(mpremote connect "$port" resume)
ready=0
for attempt in {1..10}; do
    if "${mp[@]}" exec "import sys, os, ssl, framebuf, ntptime; assert sys.implementation.name == 'micropython' and sys.implementation.version[:3] == (1,29,0) and '$expect_machine' in os.uname().machine"; then ready=1; break; fi
    sleep 1
done
(( ready )) || die 'MicroPython did not respond as expected. Check the runtime port and RESET button.'

files=(root.der lcd_config.py layout.py type.bin lcd.py market.py wifi.py portfolio.json main.py "${extra_files[@]}")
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
echo "Portfolio files verified for $board_name. The board is restarting."
