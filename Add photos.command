#!/bin/bash
# Double-click to add everything in add-photos/ to the site and publish it to GitHub.
cd "$(dirname "$0")" || exit 1
python3 tools/add_photos.py --push
echo
read -n 1 -s -r -p "Press any key to close this window."
