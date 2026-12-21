#!/bin/bash
# Double-click to preview the site at http://localhost:8000 (close this window to stop).
cd "$(dirname "$0")" || exit 1
(sleep 1 && open "http://localhost:8000") &
python3 -m http.server 8000 --bind 127.0.0.1
