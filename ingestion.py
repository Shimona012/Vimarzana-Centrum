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

import os, re, base64, mimetypes, io, tempfile, subprocess
from pathlib import Path

import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv

load_dotenv()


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
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url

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


def _fetch_url(url: str) -> str | None:
    try:
        resp = requests.get(url, headers=_HEADERS, timeout=12, allow_redirects=True)
        resp.raise_for_status()
        ct = resp.headers.get("content-type", "")
        if "pdf" in ct:
            return None  # caller should upload as file
        return _html_to_text(resp.text)
    except Exception:
        return None


def _fetch_wayback(url: str) -> str | None:
    """
    Wayback Machine CDX API — free, no key.
    Finds the most recent snapshot and fetches it.
    """
    try:
        cdx = requests.get(
            "http://archive.org/wayback/available",
            params={"url": url},
            timeout=8,
        ).json()
        snap = cdx.get("archived_snapshots", {}).get("closest", {})
        snap_url = snap.get("url")
        if snap_url:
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
        path = re.sub(r"https?://[^/]+", "", url)
        amp_url = f"https://{domain}.cdn.ampproject.org/v/s/{url.replace('https://','').replace('http://','')}"
        return _fetch_url(amp_url)
    except Exception:
        return None


def _html_to_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "nav", "header", "footer",
                     "aside", "form", "noscript", "iframe", "ads",
                     "[class*='ad-']", "[id*='cookie']"]):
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
                for page in pdf.pages:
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
                for page in reader.pages:
                    t = page.extract_text()
                    if t:
                        pages.append(t)
            except Exception:
                pass

    if pages:
        return _ok(_clean("\n\n".join(pages)), "pdf", label)

    # ── scanned PDF fallback: convert pages to images → OCR ──────────────────
    #   uses pdf2image (wraps poppler, free) + pytesseract (free)
    pdf2image = _imp("pdf2image")
    if pdf2image is None:
        return _err(
            "This PDF appears to be scanned (image-only).\n"
            "Install pdf2image + poppler for OCR:  pip install pdf2image\n"
            "Or upload a screenshot/photo of the document instead."
        )

    try:
        images = pdf2image.convert_from_bytes(data, dpi=200)
        texts = [_ocr_pil(img) for img in images]
        text = _clean("\n\n".join(t for t in texts if t))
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
        return _err("python-docx not installed.  pip install python-docx")
    try:
        doc = docx.Document(io.BytesIO(data))
        paras = [p.text for p in doc.paragraphs if p.text.strip()]
        # also grab text from tables
        for table in doc.tables:
            for row in table.rows:
                row_text = " | ".join(c.text.strip() for c in row.cells if c.text.strip())
                if row_text:
                    paras.append(row_text)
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
        return _err("openpyxl not installed.  pip install openpyxl")
    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
        parts = []
        for sheet in wb.worksheets:
            parts.append(f"[Sheet: {sheet.title}]")
            for row in sheet.iter_rows(values_only=True):
                cells = [str(c) for c in row if c is not None]
                if cells:
                    parts.append(" | ".join(cells))
        return _ok(_clean("\n".join(parts)), "docx", label)
    except Exception as e:
        return _err(f"XLSX parse error: {e}")


# ══════════════════════════════════════════════════════════════════════════════
#  PPTX — extract all slides as readable text
# ══════════════════════════════════════════════════════════════════════════════

def _pptx(data: bytes, label: str) -> dict:
    pptx = _imp("pptx")
    if pptx is None:
        return _err("python-pptx not installed.  pip install python-pptx")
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
    try:
        import zipfile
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
        return _err("Pillow not installed.  pip install Pillow")

    try:
        img = PIL.Image.open(io.BytesIO(data))
    except Exception as e:
        return _err(f"Could not open image: {e}")

    # ── primary: pytesseract (free, local, needs Tesseract binary) ────────────
    text = _ocr_pil(img)
    if text and len(text.strip()) > 20:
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
        "Could not extract text from image.\n"
        "Make sure Tesseract is installed: https://github.com/UB-Mannheim/tesseract/wiki\n"
        "Or set GROQ_API_KEY in your .env for cloud OCR (free, no extra setup)."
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
    https://console.groq.com  →  sign up free  →  API Keys
    """
    ext = Path(filename).suffix.lower().strip(".") or "png"
    mime = {"jpg": "image/jpeg", "jpeg": "image/jpeg",
            "png": "image/png", "webp": "image/webp"}.get(ext, "image/png")
    b64 = base64.b64encode(data).decode()

    try:
        resp = requests.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {api_key}",
                     "Content-Type": "application/json"},
            json={
                "model": "meta-llama/llama-4-scout-17b-16e-instruct",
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
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"]
    except Exception:
        return ""


def _ocr_google_vision(data: bytes, api_key: str) -> str:
    """
    Google Cloud Vision TEXT_DETECTION — 1000 calls/month free.
    https://console.cloud.google.com  →  Vision API  →  create key
    """
    try:
        b64 = base64.b64encode(data).decode()
        resp = requests.post(
            f"https://vision.googleapis.com/v1/images:annotate?key={api_key}",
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

    return _err(
        "Could not transcribe audio.\n"
        "Best free option: get a free Groq API key at console.groq.com\n"
        "and add GROQ_API_KEY to your .env file.\n"
        "Groq Whisper is free: 28 hours of audio per day."
    )


def _transcribe_groq(data: bytes, filename: str, api_key: str) -> str:
    """
    Groq Whisper-large-v3 transcription.
    Free tier: 28 hours audio/day, no credit card needed.
    Get key: console.groq.com → sign up → API Keys
    """
    try:
        ext = Path(filename).suffix.lower() or ".mp3"
        mime = f"audio/{ext.strip('.')}"
        # Groq Whisper has a 25MB file size limit
        if len(data) > 24 * 1024 * 1024:
            raise ValueError(
                f"Audio file is {len(data)//1024//1024}MB — Groq Whisper limit is 25MB. "
                "Try a shorter clip (under ~30 minutes at standard quality)."
            )
        files = {"file": (filename or f"audio{ext}", data, mime)}
        resp = requests.post(
            "https://api.groq.com/openai/v1/audio/transcriptions",
            headers={"Authorization": f"Bearer {api_key}"},
            data={"model": "whisper-large-v3", "response_format": "text"},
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
    try:
        import tempfile, os
        ext = Path(filename).suffix or ".mp3"
        with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as f:
            f.write(data)
            tmp = f.name
        model = whisper.load_model("base")   # base = fast, good enough
        result = model.transcribe(tmp)
        os.unlink(tmp)
        return result.get("text", "")
    except Exception:
        return ""


# ══════════════════════════════════════════════════════════════════════════════
#  VIDEO — extract audio → transcribe
# ══════════════════════════════════════════════════════════════════════════════

def _video_file(data: bytes, label: str) -> dict:
    """
    For uploaded video files: extract audio with ffmpeg, then transcribe.

    ffmpeg IS required for local video files (unlike YouTube where yt-dlp
    handles the download natively). If ffmpeg isn't installed, we surface
    a clear message with install instructions rather than crashing.

    Free install:
      Windows : winget install ffmpeg   OR   https://ffmpeg.org/download.html
      Mac     : brew install ffmpeg
      Linux   : sudo apt install ffmpeg

    Tip: if you can't install ffmpeg, extract the audio from your video
    first (VLC → Media → Convert/Save → Audio only) and upload the audio
    file directly — that path has no ffmpeg dependency.
    """
    try:
        ext = Path(label).suffix or ".mp4"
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

        os.unlink(vid_path)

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
        os.unlink(audio_path)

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


# ══════════════════════════════════════════════════════════════════════════════
#  YOUTUBE URL  — yt-dlp (free) + Whisper transcription
# ══════════════════════════════════════════════════════════════════════════════

def ingest_youtube(url: str) -> dict:
    """
    Special handler for YouTube / Vimeo / Twitter video URLs.
    Call this directly when you detect a video URL.

    Uses yt-dlp (free, no key) to download audio,
    then Groq Whisper or local Whisper to transcribe.

    NOTE: deliberately does NOT use yt-dlp's FFmpegExtractAudio
    postprocessor — that requires ffmpeg/ffprobe to be installed and on
    PATH, which most users won't have. Instead this downloads whatever
    native audio format yt-dlp grabs (webm/m4a/etc.) and feeds it
    straight to Whisper, which accepts those formats directly. This
    removes the external binary dependency entirely — no install step,
    works the same on Windows/Mac/Linux.

    Install: pip install yt-dlp
    """
    yt_dlp = _imp("yt_dlp")
    if yt_dlp is None:
        return _err(
            "yt-dlp not installed.  pip install yt-dlp\n"
            "yt-dlp works with YouTube, Vimeo, Twitter/X, TikTok, and 1000+ sites."
        )

    try:
        with tempfile.TemporaryDirectory() as tmpdir:
            # no fixed extension — let yt-dlp name the file according to
            # whatever native container the best audio stream comes in
            outtmpl = os.path.join(tmpdir, "audio.%(ext)s")

            ydl_opts = {
                # prefer m4a → opus → webm, in that order
                # m4a and opus are pure audio containers Whisper handles best
                # webm from YouTube often contains a video stream which confuses Whisper
                "format": "bestaudio[ext=m4a]/bestaudio[ext=opus]/bestaudio/best",
                "outtmpl": outtmpl,
                # no postprocessors — avoids the ffmpeg/ffprobe dependency
                "quiet": True,
                "no_warnings": True,
            }

            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                try:
                    info = ydl.extract_info(url, download=True)
                    title = info.get("title", url)
                except Exception as ydl_err:
                    err_str = str(ydl_err).lower()
                    # give specific, actionable messages for common failures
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
                    # generic fallback with the real error
                    return _err(f"Could not download video: {ydl_err}")

            # find whatever file yt-dlp actually wrote (extension varies:
            # .webm, .m4a, .opus, etc. depending on the source video)
            downloaded = [
                f for f in os.listdir(tmpdir)
                if f.startswith("audio.")
            ]
            if not downloaded:
                return _err("yt-dlp downloaded but audio file not found.")

            actual = os.path.join(tmpdir, downloaded[0])
            with open(actual, "rb") as f:
                audio_data = f.read()
            native_filename = downloaded[0]  # e.g. "audio.webm"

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

def _is_youtube(s: str) -> bool:
    return bool(re.search(r"(youtube\.com/watch|youtu\.be/|vimeo\.com/)", s, re.I))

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
