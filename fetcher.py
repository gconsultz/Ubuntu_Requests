#!/usr/bin/env python3
"""
fetcher.py - Ubuntu Image Fetcher (upgraded)

Features:
- Accepts multiple URLs (comma-separated) or @file.txt input
- Streams downloads with timeout and chunked writing
- Checks important HTTP headers (Content-Type, Content-Length, Content-Disposition)
- Skips non-image content and overly large files (MAX_SIZE)
- Prevents duplicate saves using SHA-256 manifest (Fetched_Images/manifest.json)
- Sanitizes filenames and ensures unique filenames when saving
- Graceful error handling and clear console messages
"""

import os
import re
import json
import time
import hashlib
import mimetypes
from pathlib import Path
from urllib.parse import urlparse, unquote

import requests

# ----------------- Configuration -----------------
IMAGES_DIR = Path("Fetched_Images")
MANIFEST_PATH = IMAGES_DIR / "manifest.json"
MAX_SIZE = 10 * 1024 * 1024   # 10 MB (adjust if you want bigger)
USER_AGENT = "UbuntuImageFetcher/1.0 (+https://github.com/yourusername/Ubuntu_Requests)"
CHUNK_SIZE = 8192
# -------------------------------------------------

def sanitize_filename(name: str) -> str:
    """Return a safe filename (remove query, unsafe chars)."""
    name = unquote(name or "")
    name = name.split("?")[0]              # remove query strings if present
    name = name.strip()
    if not name:
        return "downloaded_image"
    # replace disallowed chars with underscore
    name = re.sub(r'[^A-Za-z0-9._\-]', '_', name)
    # limit length
    return name[:200]

def guess_extension_from_content_type(content_type: str) -> str:
    """Return file extension suitable for the image content-type."""
    if not content_type:
        return ".jpg"
    ct = content_type.lower()
    if "jpeg" in ct or "jpg" in ct:
        return ".jpg"
    if "png" in ct:
        return ".png"
    if "gif" in ct:
        return ".gif"
    if "webp" in ct:
        return ".webp"
    if "bmp" in ct:
        return ".bmp"
    # fallback to mimetypes module
    ext = mimetypes.guess_extension(ct) or ".jpg"
    if ext == ".jpe":
        ext = ".jpg"
    return ext

def load_manifest() -> dict:
    """Load manifest mapping sha256 -> metadata. Return empty dict if missing."""
    if not MANIFEST_PATH.exists():
        return {}
    try:
        with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        print("⚠ Warning: manifest.json unreadable or corrupted. Starting fresh manifest.")
        return {}

def save_manifest(manifest: dict):
    """Save manifest to disk (create folder first)."""
    try:
        IMAGES_DIR.mkdir(parents=True, exist_ok=True)
        with open(MANIFEST_PATH, "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2)
    except Exception as e:
        print("⚠ Warning: could not save manifest:", e)

def ensure_unique_filename(directory: Path, filename: str, prefer_hash: str | None = None) -> Path:
    """
    Return a Path that does not yet exist by appending _1, _2, or a short hash suffix.
    If prefer_hash provided, prefer using short hash to make deterministic names.
    """
    directory.mkdir(parents=True, exist_ok=True)
    base, ext = os.path.splitext(filename)
    if prefer_hash:
        candidate = directory / f"{base}_{prefer_hash[:8]}{ext}"
        if not candidate.exists():
            return candidate
    candidate = directory / filename
    i = 1
    while candidate.exists():
        candidate = directory / f"{base}_{i}{ext}"
        i += 1
    return candidate

def extract_filename_from_cd(content_disposition: str) -> str | None:
    """Try to get filename from Content-Disposition header."""
    if not content_disposition:
        return None
    m = re.search(r'filename\*=UTF-8\'\'([^;]+)', content_disposition, flags=re.IGNORECASE)
    if m:
        return unquote(m.group(1))
    m = re.search(r'filename="?([^\";]+)"?', content_disposition, flags=re.IGNORECASE)
    if m:
        return m.group(1)
    return None

def load_urls_from_input(user_input: str) -> list:
    """Return list of URLs from user input (comma-separated or @file)."""
    user_input = (user_input or "").strip()
    if not user_input:
        return []
    if user_input.startswith("@"):
        path = user_input[1:].strip()
        try:
            with open(path, "r", encoding="utf-8") as f:
                lines = [line.strip() for line in f if line.strip() and not line.strip().startswith("#")]
            return lines
        except Exception as e:
            print(f"✗ Could not read file {path}: {e}")
            return []
    if "," in user_input:
        parts = [p.strip() for p in user_input.split(",") if p.strip()]
        return parts
    return [user_input]

def download_single(url: str, session: requests.Session, manifest: dict):
    """Download a single URL with header checks, size limit, and duplicate detection."""
    url = url.strip()
    if not url:
        return

    parsed = urlparse(url)
    if not parsed.scheme:
        url = "https://" + url  # try to be forgiving
        parsed = urlparse(url)

    print(f"\nFetching: {url}")
    try:
        resp = session.get(url, stream=True, timeout=12, allow_redirects=True)
        resp.raise_for_status()
    except requests.RequestException as e:
        print(f"✗ Connection error for {url}: {e}")
        return

    # Inspect headers
    content_type = resp.headers.get("Content-Type", "").split(";")[0].strip()
    content_length = resp.headers.get("Content-Length")
    content_disp = resp.headers.get("Content-Disposition", "")

    print(f"  - Content-Type: {content_type or 'unknown'}")
    if content_length:
        try:
            cl = int(content_length)
            print(f"  - Content-Length: {cl} bytes")
        except ValueError:
            cl = None
    else:
        cl = None

    # Basic header checks
    if not content_type or not content_type.startswith("image"):
        print("✗ Skipping: Content-Type does not indicate an image.")
        resp.close()
        return

    if cl is not None and cl > MAX_SIZE:
        print(f"✗ Skipping: content-length {cl} is larger than allowed MAX_SIZE {MAX_SIZE} bytes.")
        resp.close()
        return

    # Derive filename
    filename = extract_filename_from_cd(content_disp) or os.path.basename(parsed.path) or ""
    filename = filename.split("?")[0]
    filename = sanitize_filename(filename)
    # Ensure extension
    if not os.path.splitext(filename)[1]:
        filename += guess_extension_from_content_type(content_type)

    # Stream download while computing sha256
    temp_path = IMAGES_DIR / (filename + ".part")
    sha = hashlib.sha256()
    total = 0
    try:
        IMAGES_DIR.mkdir(parents=True, exist_ok=True)
        with open(temp_path, "wb") as f:
            for chunk in resp.iter_content(chunk_size=CHUNK_SIZE):
                if not chunk:
                    continue
                total += len(chunk)
                if total > MAX_SIZE:
                    print(f"✗ Aborting: download exceeded MAX_SIZE ({MAX_SIZE} bytes).")
                    temp_path.unlink(missing_ok=True)
                    resp.close()
                    return
                sha.update(chunk)
                f.write(chunk)
    except requests.RequestException as e:
        print("✗ Error while streaming content:", e)
        temp_path.unlink(missing_ok=True)
        resp.close()
        return
    except Exception as e:
        print("✗ Error saving temporary file:", e)
        temp_path.unlink(missing_ok=True)
        resp.close()
        return
    finally:
        resp.close()

    file_hash = sha.hexdigest()

    # Duplicate detection using manifest (content hash)
    if file_hash in manifest:
        existing = manifest[file_hash]
        print(f"✓ Duplicate detected: identical image already saved as '{existing.get('filename')}'. Skipping.")
        temp_path.unlink(missing_ok=True)
        return

    # Ensure final filename is unique (append short hash if necessary)
    final_path = ensure_unique_filename(IMAGES_DIR, filename, prefer_hash=file_hash)

    try:
        temp_path.rename(final_path)
    except Exception as e:
        print("✗ Error renaming temp file:", e)
        temp_path.unlink(missing_ok=True)
        return

    # Update manifest
    manifest[file_hash] = {
        "filename": str(final_path.name),
        "url": url,
        "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "content_type": content_type,
        "size": total
    }
    save_manifest(manifest)

    print(f"✓ Successfully fetched: {final_path.name}")
    print(f"✓ Image saved to {final_path}")

def main():
    print("Welcome to the Ubuntu Image Fetcher (upgraded)")
    print("A tool for mindfully collecting images from the web\n")

    IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    manifest = load_manifest()

    user_input = input("Enter image URLs (comma-separated) or '@urls.txt' to load from a file:\n> ")
    urls = load_urls_from_input(user_input)
    if not urls:
        print("No URLs provided. Exiting.")
        return

    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})

    for u in urls:
        download_single(u, session, manifest)

    print("\nConnection strengthened. Community enriched.")
    print("All done — check the 'Fetched_Images' folder and manifest.json.")

if __name__ == "__main__":
    main()
