"""
app/utils/brdc_downloader.py

Low-level BRDC download logic, completely decoupled from the GUI.
The GUI calls `download_brdc()` in a worker thread and receives
progress updates through a thread-safe queue.
"""

import os
import gzip
import glob
import shutil
import datetime
import queue
from typing import Optional

import requests
from requests.auth import HTTPBasicAuth

# ---------------------------------------------------------------------------
# Public constants
# ---------------------------------------------------------------------------
CDDIS_BASE = "https://cddis.nasa.gov/archive/gnss/data/daily"
CHUNK_SIZE = 8_192  # bytes per download chunk


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def build_url(date: datetime.date) -> tuple[str, str, str, str]:
    """
    Return (url, compressed_filename, uncompressed_filename, yy)
    for the requested date.
    """
    year = date.strftime("%Y")
    doy  = date.strftime("%j")
    yy   = date.strftime("%y")

    filename_gz   = f"brdc{doy}0.{yy}n.gz"
    filename_nav  = filename_gz[:-3]              # strip .gz
    url = f"{CDDIS_BASE}/{year}/{doy}/{yy}n/{filename_gz}"

    data_dir        = os.path.join(os.path.dirname(__file__), "..", "..", "data")
    data_dir        = os.path.normpath(data_dir)
    compressed_path = os.path.join(data_dir, filename_gz)
    nav_path        = os.path.join(data_dir, filename_nav)
    return url, compressed_path, nav_path, yy


def cleanup_old_brdc_files(data_dir: str, yy: str) -> list[str]:
    """
    Remove any existing BRDC navigation / gz files for the given
    two-digit year.  Returns the list of removed paths.
    """
    removed: list[str] = []
    patterns = [
        os.path.join(data_dir, f"brdc*.{yy}n"),
        os.path.join(data_dir, f"brdc*.{yy}n.gz"),
    ]
    for pattern in patterns:
        for filepath in glob.glob(pattern):
            try:
                os.remove(filepath)
                removed.append(filepath)
            except OSError as exc:
                # Non-fatal – just report it upstream
                removed.append(f"[WARN] Could not remove {filepath}: {exc}")
    return removed


# ---------------------------------------------------------------------------
# Main download worker
# ---------------------------------------------------------------------------

def download_brdc(
    username: str,
    password: str,
    date: datetime.date,
    progress_queue: queue.Queue,
) -> None:
    """
    Download, decompress, and store a BRDC navigation file.

    All status messages are pushed onto *progress_queue* as dicts:
        {"type": "log",      "msg": str}
        {"type": "progress", "value": float}   # 0.0 – 1.0
        {"type": "done",     "success": bool, "msg": str}

    This function is designed to run inside a daemon thread.
    """

    def log(msg: str) -> None:
        progress_queue.put({"type": "log", "msg": msg})

    def progress(value: float) -> None:
        progress_queue.put({"type": "progress", "value": value})

    def done(success: bool, msg: str) -> None:
        progress_queue.put({"type": "done", "success": success, "msg": msg})

    # ------------------------------------------------------------------
    # 1. Resolve paths
    # ------------------------------------------------------------------
    url, compressed_path, nav_path, yy = build_url(date)
    data_dir = os.path.dirname(compressed_path)
    os.makedirs(data_dir, exist_ok=True)

    log(f"Target date  : {date.isoformat()}  (DOY {date.strftime('%j')})")
    log(f"Remote URL   : {url}")

    # ------------------------------------------------------------------
    # 2. Cleanup old files
    # ------------------------------------------------------------------
    log("Cleaning up old BRDC files …")
    removed = cleanup_old_brdc_files(data_dir, yy)
    if removed:
        for r in removed:
            log(f"  Removed: {r}")
    else:
        log("  No existing files to remove.")

    # ------------------------------------------------------------------
    # 3. Authenticate and download
    # ------------------------------------------------------------------
    log("Connecting to NASA CDDIS …")
    progress(0.05)

    session = requests.Session()
    session.auth = HTTPBasicAuth(username, password)
    session.headers.update({"User-Agent": "GNSSSimLabTool/1.0"})

    try:
        response = session.get(url, stream=True, allow_redirects=True, timeout=30)
    except requests.exceptions.ConnectionError as exc:
        log(f"[ERROR] Connection failed: {exc}")
        done(False, "Network error — check your internet connection.")
        return
    except requests.exceptions.Timeout:
        log("[ERROR] Request timed out after 30 s.")
        done(False, "Connection timed out.")
        return

    # Handle HTTP errors
    if response.status_code == 401:
        log("[ERROR] Authentication failed (HTTP 401).")
        log("  → Check your NASA Earthdata username and password.")
        done(False, "Authentication failed.")
        return
    if response.status_code == 404:
        log("[ERROR] File not found on CDDIS server (HTTP 404).")
        log("  → The navigation file may not yet be available for this date.")
        done(False, "File not found on server.")
        return
    if response.status_code != 200:
        log(f"[ERROR] Unexpected HTTP status: {response.status_code}")
        done(False, f"HTTP {response.status_code}")
        return

    # ------------------------------------------------------------------
    # 4. Stream to disk
    # ------------------------------------------------------------------
    total_bytes = int(response.headers.get("content-length", 0))
    downloaded  = 0
    log(f"Downloading  : {os.path.basename(compressed_path)}"
        + (f"  ({total_bytes / 1024:.1f} KB)" if total_bytes else ""))
    progress(0.10)

    try:
        with open(compressed_path, "wb") as fh:
            for chunk in response.iter_content(chunk_size=CHUNK_SIZE):
                if chunk:
                    fh.write(chunk)
                    downloaded += len(chunk)
                    if total_bytes:
                        frac = 0.10 + 0.70 * (downloaded / total_bytes)
                        progress(min(frac, 0.80))
    except OSError as exc:
        log(f"[ERROR] Write failed: {exc}")
        done(False, "Could not write file to disk.")
        return

    log(f"  Downloaded {downloaded / 1024:.1f} KB → {compressed_path}")
    progress(0.82)

    # ------------------------------------------------------------------
    # 5. Decompress
    # ------------------------------------------------------------------
    log("Decompressing …")
    try:
        with gzip.open(compressed_path, "rb") as f_in, \
             open(nav_path, "wb") as f_out:
            shutil.copyfileobj(f_in, f_out)
    except OSError as exc:
        log(f"[ERROR] Decompression failed: {exc}")
        done(False, "Decompression error.")
        return

    progress(0.95)

    # ------------------------------------------------------------------
    # 6. Remove compressed file, report success
    # ------------------------------------------------------------------
    try:
        os.remove(compressed_path)
    except OSError:
        pass  # Not critical

    nav_size_kb = os.path.getsize(nav_path) / 1024
    log(f"Decompressed : {nav_path}  ({nav_size_kb:.1f} KB)")
    log(f"✅  BRDC file ready: {os.path.basename(nav_path)}")
    progress(1.0)
    done(True, f"Saved to: {nav_path}")