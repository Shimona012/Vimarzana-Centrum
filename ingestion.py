"""
vimarzana_centrum / ingestion.py
================================
Layer 1 — Ingestion engine.

Accepts ANYTHING and returns clean normalised text.

Supported inputs
----------------
Text        plain paste
URL         article, social post, any web page
            ↳ paywalled? tries archive.org / Google AMP cache fallback
PDF         text-based or image-based (scanned)
DOCX        Word documents (paragraphs + tables)
TXT         plain text files
RTF         rich text (extracted as plain text)
CSV / JSON  treated as readable text — AI handles tabular data well
HTML        uploaded HTML files — stripped to readable text
XLSX        Excel spreadsheets — all sheets extracted as text
PPTX        PowerPoint presentations — all slide text extracted
EPUB        e-books — all chapters extracted as text
Images      .png .jpg .jpeg .webp .gif .bmp .tiff .heic — OCR via Tesseract
            ↳ fallback 1: Groq vision (free, uses GROQ_API_KEY)
            ↳ fallback 2: Google Cloud Vision free tier (1000 calls/month)
Audio       .mp3 .wav .ogg .m4a .flac .aac .opus → Groq Whisper transcription
            ↳ fallback: local OpenAI Whisper (free, no key, slower)
Video (URL) YouTube/Vimeo/Twitter → yt-dlp audio download → Whisper transcription
            (no ffmpeg needed for URLs — yt-dlp handles it natively)
Video (file).mp4 .mov .avi .mkv → ffmpeg audio extract → Whisper transcription
            (ffmpeg required: winget install ffmpeg)
            ↳ tip: if no ffmpeg, extract audio with VLC first, upload audio file
.webm       handled as audio (browser recordings, WhatsApp Web) — no ffmpeg needed

Return shape (always a dict)
----------------------------
{
  "text":         str,        clean extracted text
  "source_type":  str,        text | url | pdf | docx | image | video | audio | error
  "source_label": str,        URL or filename
  "char_count":   int,
  "word_count":   int,
  "error":        str | None  None = success
}

Free APIs / libraries used
--------------------------
requests + BeautifulSoup   URL scraping (no key)
wayback_machine            paywall bypass (no key)
pdfplumber                 text PDF extraction (no key)
pytesseract + Pillow       image OCR (no key, needs Tesseract installed)
python-docx                Word doc extraction (no key)
yt-dlp                     YouTube audio download (no key)
openai-whisper             audio transcription, runs locally (no key)

Optional upgrades (for better accuracy, still free tiers)
---------------------------------------------------------
GROQ_API_KEY     Groq Whisper API — faster transcription (free: 28hr audio/day)
ASSEMBLY_AI_KEY  AssemblyAI — better speaker diarisation (free: 5hr/month)
"""

import os, re, base64, mimetypes, io, tempfile, subprocess, ipaddress, socket, zipfile
from pathlib import Path
from urllib.parse import urlparse, urljoin

import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv

load_dotenv()

MAX_URL_BYTES = 5 * 1024 * 1024       # 5 MB download cap for remote web pages
MAX_ARCHIVE_BYTES = 50 * 1024 * 1024  # 50 MB total uncompressed cap for ZIP-based docs
MAX_ARCHIVE_ENTRIES = 1000
MAX_IMAGE_PIXELS = 40_000_000         # 40 MP decompression bomb guard
MAX_PDF_PAGES = 150
MAX_DOCX_PARAS = 3000
MAX_XLSX_ROWS = 5000


def _is_blocked_ip(ip_obj) -> bool:
    """Return True if IP address is internal, loopback, link-local, or otherwise unsafe for SSRF."""
    if (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_unspecified
        or ip_obj.is_reserved
    ):
        return True
    # CGNAT 100.64.0.0/10
    if isinstance(ip_obj, ipaddress.IPv4Address) and ip_obj in ipaddress.ip_network("100.64.0.0/10"):
        return True
    return False


def validate_safe_url(url: str) -> str:
    """
    Validate an external URL against SSRF rules.
    Allows only http/https with resolvable public IP addresses and no embedded credentials.
    Raises ValueError on unsafe or malformed URLs.
    """
    if not url or not isinstance(url, str):
        raise ValueError("Empty URL.")
    clean = url.strip()
    parsed = urlparse(clean)
    if parsed.scheme.lower() not in ("http", "https"):
        raise ValueError(f"Unsupported URL scheme: {parsed.scheme or 'none'}")
    if parsed.username or parsed.password:
        raise ValueError("URLs with embedded credentials are not allowed.")
    host = parsed.hostname
    if not host:
        raise ValueError("URL is missing a hostname.")

    host_lower = host.lower().rstrip(".")
    if host_lower in ("localhost", "localhost.localdomain") or host_lower.endswith(".local") or host_lower.endswith(".internal"):
        raise ValueError(f"Blocked internal hostname: {host}")

    # Direct IP literal check first
    try:
        ip_lit = ipaddress.ip_address(host.split("%")[0])
        if _is_blocked_ip(ip_lit):
            raise ValueError(f"Blocked private or restricted IP address: {host}")
        return clean
    except ValueError as e:
        if "Blocked" in str(e):
            raise

    # Resolve DNS and check every returned address
    port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as e:
        raise ValueError(f"Could not resolve hostname '{host}': {e}")

    if not infos:
        raise ValueError(f"No network addresses resolved for '{host}'.")

    for _, _, _, _, sockaddr in infos:
        ip_str = sockaddr[0].split("%")[0]
        try:
            ip_obj = ipaddress.ip_address(ip_str)
        except ValueError:
            raise ValueError(f"Invalid resolved IP address: {ip_str}")
        if _is_blocked_ip(ip_obj):
            raise ValueError(f"Blocked private or restricted IP address ({ip_str}) for host '{host}'.")

    return clean


def _validate_zip_archive(data: bytes) -> str | None:
    """Guard against ZIP/decompression bombs in EPUB, DOCX, XLSX, PPTX files."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            infos = zf.infolist()
            if len(infos) > MAX_ARCHIVE_ENTRIES:
                return f"Archive has too many entries ({len(infos)} > {MAX_ARCHIVE_ENTRIES})."
            total_uncompressed = 0
            for info in infos:
                if info.file_size > 25 * 1024 * 1024:
                    return f"Archive entry '{info.filename}' exceeds 25MB uncompressed limit."
                total_uncompressed += info.file_size
                if total_uncompressed > MAX_ARCHIVE_BYTES:
                    return "Archive uncompressed size exceeds 50MB safety limit."
                if info.compress_size > 0 and info.file_size > 5 * 1024 * 1024:
                    if (info.file_size / info.compress_size) > 100:
                        return "Archive rejected due to suspicious compression ratio."
    except zipfile.BadZipFile:
        return "File is not a valid ZIP-based document."
    except Exception as e:
        return f"Archive validation failed: {e}"
    return None


def _safe_ext(filename: str, default: str = ".bin") -> str:
    """Sanitize a filename extension for safe temp file creation."""
    raw = Path(filename).suffix.lower().lstrip(".") if filename else ""
    clean = re.sub(r"[^a-z0-9]", "", raw)[:10]
    return f".{clean}" if clean else default


def _validate_magic_bytes(data: bytes, ext: str) -> str | None:
    """Verify binary file header signatures to block spoofed extensions and executables."""
    if not data:
        return "Uploaded file is empty."
    if data[:2] == b"MZ" or data[:4] == b"\x7fELF":
        return "Executable files cannot be uploaded."

    e = (ext or "").lower()
    if e == ".pdf":
        if b"%PDF-" not in data[:1024]:
            return "File content does not match its extension (.pdf). Please upload a valid PDF."
    elif e in (".docx", ".xlsx", ".pptx", ".epub"):
        if data[:4] != b"PK\x03\x04":
            return f"File content does not match its extension ({e}). Please upload a valid document."
    elif e == ".png":
        if data[:8] != b"\x89PNG\r\n\x1a\n":
            return "File content does not match its extension (.png)."
    elif e in (".jpg", ".jpeg"):
        if data[:3] != b"\xff\xd8\xff":
            return f"File content does not match its extension ({e})."
    elif e == ".gif":
        if data[:6] not in (b"GIF87a", b"GIF89a"):
            return "File content does not match its extension (.gif)."
    elif e == ".webp":
        if not (data[:4] == b"RIFF" and data[8:12] == b"WEBP"):
            return "File content does not match its extension (.webp)."
    elif e == ".bmp":
        if data[:2] != b"BM":
            return "File content does not match its extension (.bmp)."
    elif e in (".tiff", ".tif"):
        if data[:4] not in (b"II*\x00", b"MM\x00*"):
            return f"File content does not match its extension ({e})."
    elif e in (".heic", ".heif"):
        if not (len(data) >= 12 and data[4:8] == b"ftyp"):
            return f"File content does not match its extension ({e})."
    elif e == ".wav":
        if not (data[:4] == b"RIFF" and data[8:12] == b"WAVE"):
            return "File content does not match its extension (.wav)."
    elif e in (".ogg", ".opus"):
        if data[:4] != b"OggS":
            return f"File content does not match its extension ({e})."
    elif e == ".flac":
        if data[:4] != b"fLaC":
            return "File content does not match its extension (.flac)."
    elif e in (".webm", ".mkv"):
        if data[:4] != b"\x1a\x45\xdf\xa3":
            return f"File content does not match its extension ({e})."
    elif e == ".avi":
        if not (data[:4] == b"RIFF" and data[8:12] == b"AVI "):
            return "File content does not match its extension (.avi)."
    elif e in (".mp4", ".m4a", ".mov"):
        if not (len(data) >= 12 and data[4:8] in (b"ftyp", b"moov", b"mdat", b"wide", b"free")):
            return f"File content does not match its extension ({e})."
    elif e in (".mp3", ".aac"):
        is_id3 = data[:3] == b"ID3"
        is_sync = len(data) >= 2 and data[0] == 0xFF and (data[1] & 0xE0) == 0xE0
        if not (is_id3 or is_sync):
            return f"File content does not match its extension ({e})."
    return None


# ─── lazy import helper ────────────────────────────────────────────────────────
def _imp(name):
    try:
        return __import__(name)
    except ImportError:
        return None


# ══════════════════════════════════════════════════════════════════════════════
#  PUBLIC ENTRY POINT
# ══════════════════════════════════════════════════════════════════════════════

def ingest(source, source_type: str = "auto", filename: str = "") -> dict:
    """
    Main function. Call this for everything.

    source      : str  → raw text or URL
                  bytes → raw file bytes (upload)
    source_type : "auto" | "text" | "url" | "file"
    filename    : original filename (only matters when source is bytes)
    """
    try:
        if isinstance(source, (bytes, bytearray)):
            return _dispatch_file(bytes(source), filename)

        source = str(source).strip()
        if not source:
            return _err("Empty input.")

        if source_type == "url" or (source_type == "auto" and _is_url(source)):
            return _ingest_url(source)

        return _ingest_text(source)

    except Exception as exc:
        return _err(f"Unexpected error: {exc}")


# ══════════════════════════════════════════════════════════════════════════════
#  TEXT
# ══════════════════════════════════════════════════════════════════════════════

def _ingest_text(text: str) -> dict:
    text = _clean(text)
    return _ok(text, "text", "Pasted text")


# ══════════════════════════════════════════════════════════════════════════════
#  URL  — with paywall bypass fallback chain
# ══════════════════════════════════════════════════════════════════════════════

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}

def _ingest_url(url: str) -> dict:
    url = url.strip()
    if "://" not in url:
        url = "https://" + url

    try:
        url = validate_safe_url(url)
    except ValueError as e:
        return _err(f"Blocked unsafe or invalid URL: {e}")

    # ── step 1: try direct fetch ──────────────────────────────────────────────
    result = _fetch_url(url)

    # ── step 2: if thin content → try Wayback Machine (archive.org) ──────────
    #   archive.org is free, no key needed, often has paywalled content
    if result and len(result) < 400:
        archived = _fetch_wayback(url)
        if archived and len(archived) > len(result):
            result = archived

    # ── step 3: if still thin → try Google AMP cache (free, no key) ──────────
    if result and len(result) < 400:
        amp = _fetch_google_amp(url)
        if amp and len(amp) > len(result):
            result = amp

    if not result:
        return _err(
            f"Could not fetch content from this URL.\n\n"
            "Common reasons and fixes:\n"
            "  • Paywalled article → paste the text directly, or try archive.ph/12ft.io first\n"
            "  • Login required → log in, then copy-paste the article text\n"
            "  • PDF link → download it and upload as a file\n"
            "  • Private/restricted page → no workaround; use public sources\n"
            "  • Site blocks bots → right-click → Save As → upload the .html file\n\n"
            "Tip: if you can read it in your browser, you can paste it here."
        )

    text = _clean(result)
    return _ok(text, "url", url)


def _fetch_url(url: str, max_redirects: int = 5) -> str | None:
    current = url
    try:
        for _ in range(max_redirects + 1):
            validate_safe_url(current)
            with requests.get(
                current, headers=_HEADERS, timeout=12, allow_redirects=False, stream=True
            ) as resp:
                if resp.status_code in (301, 302, 303, 307, 308):
                    loc = resp.headers.get("Location", "")
                    if not loc:
                        return None
                    current = urljoin(current, loc)
                    continue

                resp.raise_for_status()
                ct = resp.headers.get("content-type", "").lower()
                if "pdf" in ct:
                    return None  # caller should upload as file

                chunks = []
                total = 0
                for chunk in resp.iter_content(chunk_size=65536):
                    total += len(chunk)
                    if total > MAX_URL_BYTES:
                        break
                    chunks.append(chunk)

                encoding = resp.encoding or "utf-8"
                raw_html = b"".join(chunks).decode(encoding, errors="replace")
                return _html_to_text(raw_html)
        return None
    except Exception:
        return None


def _fetch_wayback(url: str) -> str | None:
    """
    Wayback Machine CDX API — free, no key.
    Finds the most recent snapshot and fetches it.
    """
    try:
        cdx = requests.get(
            "https://archive.org/wayback/available",
            params={"url": url},
            timeout=8,
        ).json()
        snap = cdx.get("archived_snapshots", {}).get("closest", {})
        snap_url = snap.get("url")
        if snap_url:
            validate_safe_url(snap_url)
            return _fetch_url(snap_url)
    except Exception:
        pass
    return None


def _fetch_google_amp(url: str) -> str | None:
    """
    Google AMP cache — free, no key.
    Works for many news sites that support AMP.
    """
    try:
        domain = re.sub(r"https?://", "", url).split("/")[0].replace(".", "-")
        amp_url = f"https://{domain}.cdn.ampproject.org/v/s/{url.replace('https://','').replace('http://','')}"
        validate_safe_url(amp_url)
        return _fetch_url(amp_url)
    except Exception:
        return None


def _html_to_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "nav", "header", "footer",
                     "aside", "form", "noscript", "iframe", "ads"]):
        tag.decompose()
    for tag in soup.select("[class*='ad-'], [id*='cookie']"):
        tag.decompose()
    body = soup.find("article") or soup.find("main") or soup.body
    return (body or soup).get_text(separator="\n")


# ══════════════════════════════════════════════════════════════════════════════
#  FILE DISPATCH
# ══════════════════════════════════════════════════════════════════════════════

_EXT_MAP = {
    # documents
    ".txt":  "_txt",
    ".pdf":  "_pdf",
    ".docx": "_docx",
    ".doc":  "_docx",
    ".rtf":  "_txt",        # RTF as text — good enough for most content
    ".csv":  "_txt",        # CSVs treated as text — AI reads them fine
    ".json": "_txt",        # JSON treated as text
    ".html": "_html_file",  # HTML file upload
    ".htm":  "_html_file",
    # spreadsheets / presentations — extract as text
    ".xlsx": "_xlsx",
    ".xls":  "_xlsx",
    ".pptx": "_pptx",
    ".epub": "_epub",
    # images
    ".png":  "_image",
    ".jpg":  "_image",
    ".jpeg": "_image",
    ".webp": "_image",
    ".gif":  "_image",
    ".bmp":  "_image",
    ".tiff": "_image",
    ".tif":  "_image",
    ".heic": "_image",      # iPhone photos
    ".heif": "_image",
    # audio (voice messages, podcasts, recordings)
    ".mp3":  "_audio",
    ".wav":  "_audio",
    ".ogg":  "_audio",      # WhatsApp voice messages
    ".m4a":  "_audio",      # Telegram / iPhone voice messages
    ".flac": "_audio",
    ".aac":  "_audio",
    ".opus": "_audio",      # Discord voice, modern compressed audio
    # video (note: .webm is listed here but handled specially below
    #        since .webm can be audio-only — see _dispatch_file)
    ".mp4":  "_video",
    ".mov":  "_video",
    ".avi":  "_video",
    ".mkv":  "_video",
    ".webm": "_webm",       # special: could be audio or video, sniff below
}

def _dispatch_file(data: bytes, filename: str) -> dict:
    ext = Path(filename).suffix.lower() if filename else ""
    handler = _EXT_MAP.get(ext)
    if handler is not None:
        magic_err = _validate_magic_bytes(data, ext)
        if magic_err:
            return _err(magic_err)

    if handler == "_txt":       return _txt(data, filename)
    if handler == "_pdf":       return _pdf(data, filename)
    if handler == "_docx":      return _docx(data, filename)
    if handler == "_image":     return _image(data, filename)
    if handler == "_audio":     return _audio(data, filename)
    if handler == "_video":     return _video_file(data, filename)
    if handler == "_html_file": return _html_file(data, filename)
    if handler == "_xlsx":      return _xlsx(data, filename)
    if handler == "_pptx":      return _pptx(data, filename)
    if handler == "_epub":      return _epub(data, filename)

    # .webm is ambiguous — could be audio-only (browser recorder, WhatsApp web)
    # or a video container. We send it to audio first (Whisper handles it fine);
    # if the file has no audio track Whisper will return empty and we surface
    # a friendly message rather than crashing on ffmpeg.
    if handler == "_webm":
        return _audio(data, filename)

    # unknown extension — sniff: if it decodes as valid UTF-8 text, treat it
    # as text; otherwise give a clear unsupported-type error instead of garbage
    if not ext or handler is None:
        try:
            decoded = data.decode("utf-8")
            if decoded.isprintable() or "\n" in decoded:
                return _txt(data, filename)
        except (UnicodeDecodeError, ValueError):
            pass
        return _err(
            f"Unsupported file type: {ext or '(unknown extension)'}.\n"
            "Supported: PDF, DOCX, TXT, RTF, CSV, JSON, HTML, XLSX, PPTX, EPUB, "
            "PNG/JPG/WEBP/HEIC (images), MP3/WAV/OGG/M4A/OPUS (audio), "
            "MP4/MOV/AVI/MKV/WEBM (video)."
        )

    return _err(f"Unsupported file type: {ext}")


# ══════════════════════════════════════════════════════════════════════════════
#  TXT
# ══════════════════════════════════════════════════════════════════════════════

def _txt(data: bytes, label: str) -> dict:
    text = data.decode("utf-8", errors="replace")
    return _ok(_clean(text), "text", label)


# ══════════════════════════════════════════════════════════════════════════════
#  PDF — text PDF first, image PDF fallback
# ══════════════════════════════════════════════════════════════════════════════

def _pdf(data: bytes, label: str) -> dict:
    pages = []

    # 1. Try pdfplumber
    pdfplumber = _imp("pdfplumber")
    if pdfplumber is not None:
        try:
            with pdfplumber.open(io.BytesIO(data)) as pdf:
                for page in pdf.pages[:MAX_PDF_PAGES]:
                    t = page.extract_text()
                    if t:
                        pages.append(t)
        except Exception:
            pass

    # 2. Try PyPDF2 / pypdf
    if not pages:
        pypdf = _imp("pypdf") or _imp("PyPDF2")
        if pypdf is not None:
            try:
                reader = pypdf.PdfReader(io.BytesIO(data))
                for page in reader.pages[:MAX_PDF_PAGES]:
                    t = page.extract_text()
                    if t:
                        pages.append(t)
            except Exception:
                pass

    if pages:
        return _ok(_clean("\n\n".join(pages)), "pdf", label)

    # ── scanned PDF fallback: convert pages to images → OCR ──────────────────
    #   uses pdf2image (wraps poppler, free) + pytesseract / Groq Vision fallback
    pdf2image = _imp("pdf2image")
    if pdf2image is None:
        return _err(
            "This PDF appears to be scanned (image-only) and could not be read automatically. "
            "Please upload screenshots of the relevant pages or paste the text directly."
        )

    try:
        images = pdf2image.convert_from_bytes(data, dpi=200, last_page=10)
        texts = [_ocr_pil(img) for img in images]
        text = _clean("\n\n".join(t for t in texts if t))
        groq_key = os.getenv("GROQ_API_KEY")
        if not text and groq_key:
            texts = []
            for img in images[:4]:
                buf = io.BytesIO()
                img.convert("RGB").save(buf, format="JPEG", quality=85)
                t = _ocr_groq(buf.getvalue(), "page.jpg", groq_key)
                if t:
                    texts.append(t)
            text = _clean("\n\n".join(texts))
        if not text:
            return _err("PDF is scanned but OCR found no text. Try a clearer image.")
        return _ok(text, "pdf", label)
    except Exception as e:
        return _err(f"Scanned PDF OCR failed: {e}")


# ══════════════════════════════════════════════════════════════════════════════
#  DOCX
# ══════════════════════════════════════════════════════════════════════════════

def _docx(data: bytes, label: str) -> dict:
    docx = _imp("docx")
    if docx is None:
        return _err("Word (.docx) document processing is currently unavailable.")
    zip_err = _validate_zip_archive(data)
    if zip_err:
        return _err(f"DOCX safety check failed: {zip_err}")
    try:
        doc = docx.Document(io.BytesIO(data))
        paras = [p.text for p in doc.paragraphs[:MAX_DOCX_PARAS] if p.text.strip()]
        # also grab text from tables (capped)
        for table in doc.tables:
            if len(paras) >= MAX_DOCX_PARAS:
                break
            for row in table.rows:
                row_text = " | ".join(c.text.strip() for c in row.cells if c.text.strip())
                if row_text:
                    paras.append(row_text)
                    if len(paras) >= MAX_DOCX_PARAS:
                        break
        return _ok(_clean("\n\n".join(paras)), "docx", label)
    except Exception as e:
        return _err(f"DOCX parse error: {e}")


# ══════════════════════════════════════════════════════════════════════════════
#  HTML FILE UPLOAD — strip tags, extract readable text
# ══════════════════════════════════════════════════════════════════════════════

def _html_file(data: bytes, label: str) -> dict:
    try:
        html = data.decode("utf-8", errors="replace")
        text = _html_to_text(html)
        return _ok(_clean(text), "url", label)
    except Exception as e:
        return _err(f"HTML parse error: {e}")


# ══════════════════════════════════════════════════════════════════════════════
#  XLSX — extract all sheets as readable text
# ══════════════════════════════════════════════════════════════════════════════

def _xlsx(data: bytes, label: str) -> dict:
    openpyxl = _imp("openpyxl")
    if openpyxl is None:
        return _err("Spreadsheet (.xlsx) processing is currently unavailable.")
    zip_err = _validate_zip_archive(data)
    if zip_err:
        return _err(f"XLSX safety check failed: {zip_err}")
    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
        parts = []
        row_count = 0
        for sheet in wb.worksheets:
            if row_count >= MAX_XLSX_ROWS:
                break
            parts.append(f"[Sheet: {sheet.title}]")
            for row in sheet.iter_rows(values_only=True):
                if row_count >= MAX_XLSX_ROWS:
                    break
                cells = [str(c) for c in row if c is not None]
                if cells:
                    parts.append(" | ".join(cells))
                    row_count += 1
        wb.close()
        return _ok(_clean("\n".join(parts)), "docx", label)
    except Exception as e:
        return _err(f"XLSX parse error: {e}")


# ══════════════════════════════════════════════════════════════════════════════
#  PPTX — extract all slides as readable text
# ══════════════════════════════════════════════════════════════════════════════

def _pptx(data: bytes, label: str) -> dict:
    pptx = _imp("pptx")
    if pptx is None:
        return _err("Presentation (.pptx) processing is currently unavailable.")
    zip_err = _validate_zip_archive(data)
    if zip_err:
        return _err(f"PPTX safety check failed: {zip_err}")
    try:
        from pptx import Presentation
        prs = Presentation(io.BytesIO(data))
        parts = []
        for i, slide in enumerate(prs.slides, 1):
            parts.append(f"[Slide {i}]")
            for shape in slide.shapes:
                if hasattr(shape, "text") and shape.text.strip():
                    parts.append(shape.text.strip())
        return _ok(_clean("\n".join(parts)), "docx", label)
    except Exception as e:
        return _err(f"PPTX parse error: {e}")


# ══════════════════════════════════════════════════════════════════════════════
#  EPUB — extract chapters as plain text
# ══════════════════════════════════════════════════════════════════════════════

def _epub(data: bytes, label: str) -> dict:
    zip_err = _validate_zip_archive(data)
    if zip_err:
        return _err(f"EPUB safety check failed: {zip_err}")
    try:
        parts = []
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            # EPUB is a ZIP; HTML files inside are the chapters
            html_files = sorted(
                [n for n in zf.namelist() if n.endswith((".html", ".xhtml", ".htm"))],
                key=lambda x: x  # rough reading order by filename
            )
            for name in html_files:
                html = zf.read(name).decode("utf-8", errors="replace")
                text = _html_to_text(html)
                if text.strip():
                    parts.append(text.strip())
        if not parts:
            return _err("EPUB appears empty or uses an unsupported format.")
        return _ok(_clean("\n\n".join(parts)), "docx", label)
    except Exception as e:
        return _err(f"EPUB parse error: {e}")


# ══════════════════════════════════════════════════════════════════════════════
#  IMAGE — OCR via Tesseract (free, local) with cloud fallbacks
# ══════════════════════════════════════════════════════════════════════════════

def _image(data: bytes, label: str) -> dict:
    PIL = _imp("PIL.Image")
    if PIL is None:
        return _err("Image processing is currently unavailable.")

    try:
        PIL.Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
        img = PIL.Image.open(io.BytesIO(data))
        img.verify()
        img = PIL.Image.open(io.BytesIO(data))
    except Exception as e:
        return _err(f"Could not open image: {e}")

    # ── primary: pytesseract (free, local, needs Tesseract binary) ────────────
    text = _ocr_pil(img)
    if text and len(text.strip()) >= 5:
        return _ok(_clean(text), "image", label)

    # ── fallback 1: Groq vision (free, uses your GROQ_API_KEY) ───────────────
    groq_key = os.getenv("GROQ_API_KEY")
    if groq_key:
        text = _ocr_groq(data, label, groq_key)
        if text:
            return _ok(_clean(text), "image", label)

    # ── fallback 2: Google Cloud Vision free tier (1000 calls/month) ─────────
    gcv_key = os.getenv("GOOGLE_CLOUD_VISION_KEY")
    if gcv_key:
        text = _ocr_google_vision(data, gcv_key)
        if text:
            return _ok(_clean(text), "image", label)

    return _err(
        "Could not extract readable text from this image. "
        "Please upload a clearer, high-contrast image or paste the text directly."
    )


def _ocr_pil(img) -> str:
    """Tesseract OCR — free, runs locally."""
    pytesseract = _imp("pytesseract")
    if pytesseract is None:
        return ""
    try:
        # preprocess: convert to grayscale for better accuracy
        gray = img.convert("L")
        return pytesseract.image_to_string(gray, config="--psm 3")
    except Exception:
        return ""


def _ocr_groq(data: bytes, filename: str, api_key: str) -> str:
    """
    Groq vision endpoint — free tier available.
    Converts any image (including HEIC, TIFF, BMP, WebP) to standard JPEG before sending.
    """
    try:
        PIL = _imp("PIL.Image")
        pil_img = getattr(PIL, "Image", PIL) if PIL else None
        if pil_img and hasattr(pil_img, "open"):
            try:
                pil_img.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
                img = pil_img.open(io.BytesIO(data))
                img.thumbnail((1568, 1568))
                if img.mode != "RGB":
                    img = img.convert("RGB")
                buf = io.BytesIO()
                img.save(buf, format="JPEG", quality=90)
                payload_bytes = buf.getvalue()
                mime = "image/jpeg"
            except Exception:
                payload_bytes = data
                mime = "image/jpeg"
        else:
            payload_bytes = data
            mime = "image/jpeg"

        b64 = base64.b64encode(payload_bytes).decode()
        env_vision = os.getenv("GROQ_MODEL_VISION", "").strip()
        vision_models = []
        for candidate in ("qwen/qwen3.8-27b", env_vision):
            if (
                candidate
                and candidate not in vision_models
                and "llama-4-scout" not in candidate
                and "llama-3.2" not in candidate
            ):
                vision_models.append(candidate)
        if not vision_models:
            vision_models = ["qwen/qwen3.8-27b"]

        for vision_model in vision_models:
            try:
                resp = requests.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={"Authorization": f"Bearer {api_key}",
                             "Content-Type": "application/json"},
                    json={
                        "model": vision_model,
                        "messages": [{
                            "role": "user",
                            "content": [
                                {"type": "image_url",
                                 "image_url": {"url": f"data:{mime};base64,{b64}"}},
                                {"type": "text",
                                 "text": (
                                     "Extract ALL visible text from this image exactly as written. "
                                     "Include all text: headlines, body, captions, usernames, dates, "
                                     "engagement counts, labels, watermarks. "
                                     "Preserve reading order. Output raw text only, no commentary."
                                 )}
                            ]
                        }],
                        "max_tokens": 2048,
                    },
                    timeout=30,
                )
                if not resp.ok:
                    continue
                content = resp.json()["choices"][0]["message"].get("content", "") or ""
                content = re.sub(r"<think>[\s\S]*?</think>", "", content, flags=re.IGNORECASE).strip()
                if not content or content.upper() == "NO_TEXT_FOUND":
                    continue
                return content
            except Exception:
                continue
        return ""
    except Exception:
        return ""


def _ocr_google_vision(data: bytes, api_key: str) -> str:
    """
    Google Cloud Vision TEXT_DETECTION — 1000 calls/month free.
    Passes API key in X-Goog-Api-Key header so credentials never appear in URLs or logs.
    """
    try:
        b64 = base64.b64encode(data).decode()
        resp = requests.post(
            "https://vision.googleapis.com/v1/images:annotate",
            headers={"X-Goog-Api-Key": api_key, "Content-Type": "application/json"},
            json={"requests": [{
                "image": {"content": b64},
                "features": [{"type": "TEXT_DETECTION"}]
            }]},
            timeout=20,
        )
        resp.raise_for_status()
        annotations = resp.json()["responses"][0].get("textAnnotations", [])
        return annotations[0]["description"] if annotations else ""
    except Exception:
        return ""


# ══════════════════════════════════════════════════════════════════════════════
#  AUDIO — transcription via Whisper (free, local) or Groq Whisper (free API)
# ══════════════════════════════════════════════════════════════════════════════

def _audio(data: bytes, label: str) -> dict:
    """
    Transcribes voice messages, podcasts, interviews, any audio.

    Primary:  Groq Whisper API (free: 28 hours of audio per day!)
    Fallback: OpenAI Whisper running locally (free, no key, needs GPU or is slow)
    """
    groq_key = os.getenv("GROQ_API_KEY")
    if groq_key:
        try:
            text = _transcribe_groq(data, label, groq_key)
            if text:
                return _ok(_clean(text), "audio", label)
        except ValueError as e:
            # descriptive error from Groq — surface it directly, don't fall
            # through to local Whisper (size/format errors won't be fixed by retry)
            return _err(str(e))

    # local Whisper fallback
    text = _transcribe_whisper_local(data, label)
    if text:
        return _ok(_clean(text), "audio", label)

    return _err("Audio transcription is temporarily unavailable. Please try again or paste a transcript.")


def _transcribe_groq(data: bytes, filename: str, api_key: str) -> str:
    """
    Groq Whisper-large-v3 transcription.
    Free tier: 28 hours audio/day, no credit card needed.
    Get key: console.groq.com → sign up → API Keys
    """
    try:
        ext = _safe_ext(filename, ".mp3")
        mime = f"audio/{ext.strip('.')}"
        # Groq Whisper has a 25MB file size limit
        if len(data) > 24 * 1024 * 1024:
            raise ValueError(
                f"Audio file is {len(data)//1024//1024}MB — Groq Whisper limit is 25MB. "
                "Try a shorter clip (under ~30 minutes at standard quality)."
            )
        audio_model = os.getenv("GROQ_MODEL_AUDIO", "whisper-large-v3")
        safe_name = f"audio{ext}"
        files = {"file": (safe_name, data, mime)}
        resp = requests.post(
            "https://api.groq.com/openai/v1/audio/transcriptions",
            headers={"Authorization": f"Bearer {api_key}"},
            data={"model": audio_model, "response_format": "text"},
            files=files,
            timeout=120,
        )
        if not resp.ok:
            try:
                detail = resp.json().get("error", {}).get("message", resp.text[:200])
            except Exception:
                detail = resp.text[:200]
            raise ValueError(f"Groq Whisper error {resp.status_code}: {detail}")
        return resp.text.strip()
    except ValueError:
        raise   # re-raise our own descriptive errors so _audio can surface them
    except Exception as e:
        raise ValueError(f"Groq Whisper transcription failed: {e}")


def _transcribe_whisper_local(data: bytes, filename: str) -> str:
    """
    Local OpenAI Whisper — free, no key, runs on CPU (slow) or GPU (fast).
    Install: pip install openai-whisper
    """
    whisper = _imp("whisper")
    if whisper is None:
        return ""
    tmp = None
    try:
        ext = _safe_ext(filename, ".mp3")
        with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as f:
            f.write(data)
            tmp = f.name
        model = whisper.load_model("base")   # base = fast, good enough
        result = model.transcribe(tmp)
        return result.get("text", "")
    except Exception:
        return ""
    finally:
        if tmp and os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass


# ══════════════════════════════════════════════════════════════════════════════
#  VIDEO — extract audio → transcribe
# ══════════════════════════════════════════════════════════════════════════════

def _video_file(data: bytes, label: str) -> dict:
    """
    For uploaded video files: extract audio with ffmpeg, then transcribe.
    Always cleans up temporary files in a finally block.
    """
    vid_path = None
    audio_path = None
    try:
        ext = _safe_ext(label, ".mp4")
        with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as f:
            f.write(data)
            vid_path = f.name

        audio_path = vid_path + ".wav"

        result = subprocess.run(
            ["ffmpeg", "-y", "-i", vid_path,
             "-vn", "-acodec", "pcm_s16le",
             "-ar", "16000", "-ac", "1",
             audio_path],
            capture_output=True, timeout=180
        )

        if result.returncode != 0:
            stderr = result.stderr.decode(errors="replace")[:300]
            return _err(
                f"ffmpeg failed to extract audio from video.\n"
                f"Details: {stderr}\n\n"
                "Tip: if the video has no audio track, there's nothing to transcribe.\n"
                "Otherwise reinstall ffmpeg: https://ffmpeg.org/download.html"
            )

        with open(audio_path, "rb") as af:
            audio_data = af.read()

        return _audio(audio_data, Path(label).stem + ".wav")

    except FileNotFoundError:
        return _err(
            "ffmpeg is not installed or not on your PATH.\n\n"
            "To install ffmpeg (free):\n"
            "  Windows : winget install ffmpeg\n"
            "  Mac     : brew install ffmpeg\n"
            "  Linux   : sudo apt install ffmpeg\n\n"
            "Alternative: extract audio from your video using VLC first,\n"
            "then upload the audio file — that path has no ffmpeg requirement."
        )
    except subprocess.TimeoutExpired:
        return _err("Video processing timed out. Try a shorter clip (under 10 minutes).")
    except Exception as e:
        return _err(f"Video processing failed: {e}")
    finally:
        for p in (vid_path, audio_path):
            if p and os.path.exists(p):
                try:
                    os.unlink(p)
                except OSError:
                    pass


# ══════════════════════════════════════════════════════════════════════════════
#  YOUTUBE URL  — yt-dlp (free) + Whisper transcription
# ══════════════════════════════════════════════════════════════════════════════

def ingest_youtube(url: str) -> dict:
    """
    Special handler for YouTube / Vimeo / Twitter video URLs.
    Validates URL safety before invoking yt-dlp and caps download size.
    """
    try:
        url = validate_safe_url(url)
    except ValueError as e:
        return _err(f"Blocked unsafe or invalid video URL: {e}")

    yt_dlp = _imp("yt_dlp")
    if yt_dlp is None:
        return _err("Video link extraction is temporarily unavailable on this server.")

    try:
        with tempfile.TemporaryDirectory() as tmpdir:
            outtmpl = os.path.join(tmpdir, "audio.%(ext)s")

            ydl_opts = {
                "format": "bestaudio[ext=m4a]/bestaudio[ext=opus]/bestaudio/best",
                "outtmpl": outtmpl,
                "max_filesize": 25 * 1024 * 1024,
                "noplaylist": True,
                "socket_timeout": 15,
                "quiet": True,
                "no_warnings": True,
            }

            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                try:
                    info = ydl.extract_info(url, download=True)
                    title = info.get("title", url)
                except Exception as ydl_err:
                    err_str = str(ydl_err).lower()
                    if "private" in err_str:
                        return _err(
                            "This video is private — only the uploader can access it.\n"
                            "Ask the creator to make it public, or paste a transcript instead."
                        )
                    if "age" in err_str and ("restrict" in err_str or "confirm" in err_str):
                        return _err(
                            "This video is age-restricted and cannot be accessed without login.\n"
                            "Try downloading the audio manually and uploading it as a file."
                        )
                    if any(x in err_str for x in ("members only","membership","join","premium","paid")):
                        return _err(
                            "This video requires a paid membership or channel subscription.\n"
                            "If you have access, download the audio and upload it as a file instead."
                        )
                    if "unavailable" in err_str or "removed" in err_str or "deleted" in err_str:
                        return _err(
                            "This video is unavailable — it may have been deleted or removed.\n"
                            "Check the URL is correct and the video still exists."
                        )
                    if "geo" in err_str or "not available in your country" in err_str:
                        return _err(
                            "This video is geo-restricted and not available in your region.\n"
                            "Try downloading the audio via a VPN and uploading it as a file."
                        )
                    if "sign in" in err_str or "login" in err_str:
                        return _err(
                            "This video requires login to access.\n"
                            "Download the audio while logged in and upload it as a file instead."
                        )
                    return _err(f"Could not download video: {ydl_err}")

            downloaded = [
                f for f in os.listdir(tmpdir)
                if f.startswith("audio.")
            ]
            if not downloaded:
                return _err("yt-dlp downloaded but audio file not found.")

            actual = os.path.join(tmpdir, downloaded[0])
            with open(actual, "rb") as f:
                audio_data = f.read()
            native_filename = downloaded[0]

        result = _audio(audio_data, native_filename)
        result["source_label"] = f"YouTube: {title}"
        return result

    except Exception as e:
        return _err(f"YouTube extraction failed: {e}")


# ══════════════════════════════════════════════════════════════════════════════
#  HELPERS
# ══════════════════════════════════════════════════════════════════════════════

def _is_url(s: str) -> bool:
    return bool(re.match(r"^https?://|^www\.", s, re.I))

_VIDEO_HOSTS = {
    "youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com",
    "youtu.be", "youtube-nocookie.com", "www.youtube-nocookie.com",
    "vimeo.com", "www.vimeo.com", "player.vimeo.com",
}


def _is_youtube(s: str) -> bool:
    raw = (s or "").strip()
    if not raw or " " in raw or "\n" in raw:
        return False
    if "://" not in raw:
        raw = "https://" + raw
    try:
        host = (urlparse(raw).hostname or "").lower().rstrip(".")
        return host in _VIDEO_HOSTS
    except Exception:
        return False

def _clean(text: str) -> str:
    lines, out, blanks = text.splitlines(), [], 0
    for line in lines:
        s = line.strip()
        if s:
            blanks = 0
            out.append(s)
        else:
            blanks += 1
            if blanks <= 1:
                out.append("")
    return "\n".join(out).strip()

def _ok(text: str, source_type: str, label: str) -> dict:
    words = len(text.split())
    return {
        "text":         text,
        "source_type":  source_type,
        "source_label": label,
        "char_count":   len(text),
        "word_count":   words,
        "error":        None,
    }

def _err(msg: str) -> dict:
    return {
        "text":         "",
        "source_type":  "error",
        "source_label": "",
        "char_count":   0,
        "word_count":   0,
        "error":        msg,
    }
