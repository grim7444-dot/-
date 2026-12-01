#!/bin/bash
# 월~금 12:58 신호창, 15:14 청산알림 자동 실행 (macOS launchd)
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
PY="$(command -v python3)"
"$PY" -m pip install --user --upgrade -r "$DIR/requirements.txt"
"$PY" -c "import tkinter" || { echo "tkinter가 없습니다. python.org 에서 Python을 설치하세요."; exit 1; }
mk() { # label hour minute extra-arg
  P="$HOME/Library/LaunchAgents/$1.plist"
  {
  echo '<?xml version="1.0" encoding="UTF-8"?><!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd"><plist version="1.0"><dict>'
  echo "<key>Label</key><string>$1</string>"
  echo "<key>ProgramArguments</key><array><string>$PY</string><string>$DIR/kospi_1pm_signal.py</string>${4:+<string>$4</string>}</array>"
  echo '<key>StartCalendarInterval</key><array>'
  for d in 1 2 3 4 5; do echo "<dict><key>Weekday</key><integer>$d</integer><key>Hour</key><integer>$2</integer><key>Minute</key><integer>$3</integer></dict>"; done
  echo '</array></dict></plist>'
  } > "$P"
  launchctl unload "$P" 2>/dev/null || true
  launchctl load "$P"
}
mk com.kospi.signal1pm 12 58
mk com.kospi.exit1515 15 14 --exit
echo "설치 완료. 테스트 창을 띄웁니다."
"$PY" "$DIR/kospi_1pm_signal.py" --now &
