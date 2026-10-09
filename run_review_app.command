#!/bin/bash
# Start the duplicate review app on macOS (or Linux): double-click this file in Finder,
# or run ./run_review_app.command in Terminal. Then use http://127.0.0.1:5051
# The first start creates a private Python environment (.venv) and installs Flask, pandas and NumPy.
cd "$(dirname "$0")" || exit 1
REPO="$(pwd)"

fail() { echo; echo "$1"; echo; read -r -p "Press Enter to close this window." _; exit 1; }

# Finder unzips gesla-dedup-review-data.zip into its own folder: move its contents into place.
if [ ! -f "$REPO/review_app/cache/index.json" ]; then
  for pkg in "$REPO/gesla-dedup-review-data" "$REPO/../gesla-dedup-review-data" "$HOME/Downloads/gesla-dedup-review-data"; do
    if [ -f "$pkg/review_app/cache/index.json" ] && [ -d "$pkg/review_data" ]; then
      echo "Moving the review data from $pkg into place ..."
      mkdir -p "$REPO/review_app"
      mv "$pkg/review_app/cache" "$REPO/review_app/cache" && mv "$pkg/review_data" "$REPO/review_data" && rmdir "$pkg/review_app" "$pkg" 2>/dev/null
      break
    fi
  done
fi

[ -f "$REPO/review_app/cache/index.json" ] || fail "The review data is missing.
Download gesla-dedup-review-data.zip (the link you received) and unzip it into this folder:
$REPO
so that the folders review_app/cache and review_data appear here. Then start this file again."

if [ ! -x "$REPO/.venv/bin/python" ]; then
  PY=""
  for cand in python3 /opt/homebrew/bin/python3 /usr/local/bin/python3 \
              /Library/Frameworks/Python.framework/Versions/Current/bin/python3; do
    if command -v "$cand" >/dev/null 2>&1 && "$cand" -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
      PY="$cand"; break
    fi
  done
  [ -n "$PY" ] || fail "Python 3.10 or newer was not found.
Install it from https://www.python.org/downloads/macos/ (or: brew install python), then start this file again."
  echo "First start: creating the Python environment (one minute) ..."
  "$PY" -m venv "$REPO/.venv" || fail "Could not create the Python environment (.venv)."
  "$REPO/.venv/bin/python" -m pip install --quiet --disable-pip-version-check flask pandas numpy \
    || fail "Installing Flask, pandas and NumPy failed (see the messages above; an internet connection is needed)."
fi

echo "Starting the review app at http://127.0.0.1:5051  (close this window or press Ctrl+C to stop)"
( sleep 3; open "http://127.0.0.1:5051" 2>/dev/null || xdg-open "http://127.0.0.1:5051" 2>/dev/null ) &
cd "$REPO/review_app" && exec "$REPO/.venv/bin/python" app.py
