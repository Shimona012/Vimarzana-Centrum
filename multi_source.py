"""
multi_source.py
================
Multi-source investigation — combine up to 5 sources into one case file.

When a user provides multiple URLs or pastes multiple texts separated
by a divider, this module:
  1. Ingests each source independently
  2. Combines the text with clear source attribution
  3. Passes the combined text to case_generator as a single investigation
  4. Adds source comparison notes to sticky notes and corkboard

Supported dividers (user can separate sources with any of these):
  ---
  ===
  [SOURCE 2]
  blank line + new URL

Returns: combined ingestion result ready for case_generator
"""

import re
from ingestion import ingest, ingest_youtube, _is_youtube

# Dividers the user can type between sources
_DIVIDERS = [
    r"^-{3,}$",           # ---
    r"^={3,}$",           # ===
    r"^\[SOURCE\s*\d*\]", # [SOURCE 2]
    r"^#{3,}$",           # ###
]
_DIVIDER_RE = re.compile("|".join(_DIVIDERS), re.MULTILINE | re.IGNORECASE)

MAX_SOURCES = 5


def detect_multi_source(text: str) -> bool:
    """Return True if the input looks like multiple sources."""
    # check for explicit dividers
    if _DIVIDER_RE.search(text):
        return True
    # check for multiple URLs on separate lines
    urls = [line.strip() for line in text.splitlines()
            if re.match(r"https?://", line.strip())]
    return len(urls) >= 2


def ingest_multi(raw_input: str) -> dict:
    """
    Parse and ingest multiple sources from a single input string.

    Returns a combined ingestion dict:
    {
      text:         combined text with [SOURCE N] headers
      source_type:  "multi"
      source_label: "N sources"
      char_count:   int
      word_count:   int
      sources:      list of individual ingestion results
      error:        str | None
    }
    """
    # split by dividers first
    parts = _DIVIDER_RE.split(raw_input)
    parts = [p.strip() for p in parts if p.strip()]

    # if no dividers, check for multiple URLs on separate lines
    if len(parts) <= 1:
        lines = [l.strip() for l in raw_input.splitlines() if l.strip()]
        url_lines = [l for l in lines if re.match(r"https?://", l)]
        text_lines = [l for l in lines if not re.match(r"https?://", l)]
        if len(url_lines) >= 2:
            parts = url_lines + (["\n".join(text_lines)] if text_lines else [])
        else:
            # single source — shouldn't be called but handle gracefully
            parts = [raw_input]

    parts = parts[:MAX_SOURCES]

    def _ingest_part(part_str: str) -> dict:
        p = part_str.strip()
        if _is_youtube(p):
            return ingest_youtube(p)
        if re.match(r"https?://", p, re.I):
            return ingest(p, source_type="url")
        return ingest(p, source_type="text")

    clean_parts = [p.strip() for p in parts if p.strip()]
    if len(clean_parts) > 1:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=min(MAX_SOURCES, len(clean_parts))) as pool:
            sources = list(pool.map(_ingest_part, clean_parts))
    else:
        sources = [_ingest_part(p) for p in clean_parts]

    combined_parts = []
    for i, result in enumerate(sources):
        if result["error"]:
            combined_parts.append(
                f"[SOURCE {i+1} — ERROR: {result['error']}]"
            )
        else:
            header = f"[SOURCE {i+1}: {result['source_label'][:80]}]"
            combined_parts.append(f"{header}\n{result['text']}")

    combined_text = "\n\n".join(combined_parts)
    total_chars   = sum(s.get("char_count", 0) for s in sources)
    total_words   = sum(s.get("word_count", 0) for s in sources)
    errors        = [s["error"] for s in sources if s.get("error")]
    any_success   = any(not s.get("error") for s in sources)

    return {
        "text":         combined_text,
        "source_type":  "multi",
        "source_label": f"{len(sources)} sources",
        "char_count":   total_chars,
        "word_count":   total_words,
        "sources":      sources,
        # None if at least one source succeeded; error string if ALL failed
        "error":        None if any_success else "; ".join(errors),
    }
