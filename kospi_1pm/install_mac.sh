#!/bin/bash
# 로그인할 때 KOSPI 13시 신호 창을 자동으로 띄움 (macOS launchd)
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
PY="$(command -v python3)"
"$PY" -m pip install --user --upgrade -r "$DIR/requirements.txt"
"$PY" -c "import tkinter" || { echo "tkinter가 없습니다. python.org 에서 Python을 설치하세요."; exit 1; }
LA="$HOME/Library/LaunchAgents"; mkdir -p "$LA"
for old in com.kospi.signal1pm com.kospi.exit1515; do
  launchctl unload "$LA/$old.plist" 2>/dev/null || true; rm -f "$LA/$old.plist"
done
P="$LA/com.kospi.resident.plist"
cat > "$P" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>com.kospi.resident</string>
<key>ProgramArguments</key><array><string>$PY</string><string>$DIR/kospi_1pm_signal.py</string></array>
<key>RunAtLoad</key><true/>
</dict></plist>
PL
launchctl unload "$P" 2>/dev/null || true
launchctl load "$P"
echo "설치 완료. 로그인할 때마다 창이 자동으로 열립니다."
