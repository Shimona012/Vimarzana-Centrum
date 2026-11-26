"""
vimarzana_centrum / image_fetcher.py
====================================
Fetches real free images for case file exhibits.

Strategy (all free, no keys):
  1. Wikipedia REST summary API — article lead image (anchored + relevance-checked)
  2. Wikimedia Commons — bitmap file search (anchored + relevance- and filename-filtered)

If all fail, image_url is left as None and the frontend shows the
emoji/icon placeholder card instead (expected, not a bug).
"""

import logging
import math
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote

import requests

log = logging.getLogger("vimarzana.image_fetcher")

HEADERS = {
    "User-Agent": (
        "VimarzanaCentrum/1.0 (https://vimarzana-centrum.embarko.app; "
        "contact: support@vimarzana-centrum.embarko.app) requests/python"
    )
}

_STOP = {
    "the", "a", "an", "of", "in", "on", "at", "to", "for", "with", "by",
    "and", "or", "is", "are", "was", "were", "its", "this", "that",
    "these", "those", "has", "have", "been",
}
_STOPWORDS = _STOP

_META_WORDS = {
    "screenshot", "screenshots", "article", "post", "posts", "tweet",
    "document", "documents", "chart", "graph", "report", "blueprint",
    "listing", "poster", "data", "photo", "image", "record", "evidence",
    "exhibit", "social", "media", "news", "headline", "quote", "statement",
    "website", "homepage", "page", "official", "archival", "map",
}

_BAD_FILE_RE = re.compile(
    r"(logos?|icons?|flag|coat[_ ]of[_ ]arms|seal|signature|symbol|blank|map_of|locator|"
    r"screenshot|collage|montage|homepage|website|banner|infographic)",
    re.I,
)


def _tokens(s: str) -> list[str]:
    """Return lowercase alphanumeric tokens of length >= 3 excluding stopwords."""
    if not s:
        return []
    words = re.findall(r"[a-z0-9]+", s.lower())
    return [w for w in words if len(w) >= 3 and w not in _STOPWORDS]


def _clean_query(q: str) -> str:
    """Strip meta/abstract words (screenshot, article, post, etc.) from a query string."""
    if not q or not isinstance(q, str):
        return ""
    kept = []
    for raw in re.split(r"\s+", q.strip()):
        core = re.sub(r"^[^A-Za-z0-9]+|[^A-Za-z0-9]+$", "", raw)
        if not core:
            continue
        if core.lower() in _META_WORDS:
            continue
        kept.append(raw)
    return " ".join(kept).strip()


def _relevant(query: str, title: str) -> bool:
    """Return True if at least ceil(n/2) query tokens appear in the lowercased title."""
    q_tokens = _tokens(query)
    if not q_tokens:
        return False
    t_lower = (title or "").lower()
    matched = sum(1 for tok in q_tokens if tok in t_lower)
    return matched >= max(1, math.ceil(len(q_tokens) / 2))


def _anchored(text: str, anchors: set[str] | None = None) -> bool:
    """Return True if any case entity/subject anchor token appears in text, or if anchors is empty."""
    if not anchors:
        return True
    t_lower = (text or "").lower()
    return any(tok in t_lower for tok in anchors)


def _has_bad_file_pattern(query: str, title: str) -> bool:
    """Return True when title hits _BAD_FILE_RE unless the query explicitly asks for that term."""
    m = _BAD_FILE_RE.search(title or "")
    if not m:
        return False
    matched_term = m.group(1).lower().replace("_", " ")
    q_lower = (query or "").lower().replace("_", " ")
    return matched_term not in q_lower and m.group(1).lower() not in q_lower


def fetch_exhibit_images(
    photos: list[dict],
    dominant_topic: str,
    subject: str = "",
    entities: list[str] | None = None,
) -> list[dict]:
    """
    Fetch a real relevant image for each exhibit.
    Anchors queries to case entities/subject and deduplicates URLs across exhibits.
    """
    entities = entities or []
    anchors = set(_tokens(" ".join(entities + [subject, dominant_topic])))
    queries_per_exhibit = _build_queries(dominant_topic, subject, entities)
    used_urls: set[str] = set()
    url_lock = threading.Lock()

    def _try_claim(candidate: str | None) -> str | None:
        if not candidate or not re.match(r"^https?://", candidate, re.I):
            return None
        with url_lock:
            if candidate in used_urls:
                return None
            used_urls.add(candidate)
            return candidate

    def _fetch_one(args):
        idx, photo = args
        photo_q = str(photo.get("search_query", "") or "").strip()
        label_raw = str(photo.get("label", "") or "")
        label_clean = re.sub(r"^Exhibit\s+[A-Z]\s*[-—:]\s*", "", label_raw, flags=re.I).strip()

        raw_candidates = [
            _clean_query(photo_q),
            _clean_query(label_clean),
        ] + queries_per_exhibit[idx % len(queries_per_exhibit)]

        query_list = []
        seen_q = set()
        for q in raw_candidates:
            q_s = (q or "").strip()
            if not q_s or q_s.lower() in seen_q:
                continue
            if not _anchored(q_s, anchors):
                continue
            seen_q.add(q_s.lower())
            query_list.append(q_s)

        url = None
        used_query = query_list[0] if query_list else (_clean_query(photo_q) or dominant_topic)

        for q in query_list:
            with url_lock:
                skip = set(used_urls)

            wp_cand = _fetch_wikipedia_lead_image(q, anchors=anchors)
            if wp_cand and wp_cand not in skip:
                claimed = _try_claim(wp_cand)
                if claimed:
                    url = claimed
                    used_query = q
                    break

            with url_lock:
                skip = set(used_urls)
            wm_cand = _fetch_wikimedia(q, exclude_urls=skip, anchors=anchors)
            if wm_cand:
                claimed = _try_claim(wm_cand)
                if claimed:
                    url = claimed
                    used_query = q
                    break

        if not url:
            log.info(
                "No image found for exhibit %s (tried: %s) — showing placeholder",
                photo.get("exhibit", ""), ", ".join(repr(q) for q in query_list),
            )

        return {**photo, "image_url": url, "image_query": used_query}

    if not photos:
        return []
    with ThreadPoolExecutor(max_workers=min(4, len(photos))) as pool:
        results = list(pool.map(_fetch_one, enumerate(photos)))

    return results


def _build_queries(topic: str, subject: str, entities: list[str]) -> list[list[str]]:
    """
    Build 4 sets of queries (one per exhibit slot), each with 2-3 fallback options.
    Queries go from most specific to most general within each set.
    All queries are 2-4 words max.
    """
    topic_words = [w for w in re.sub(r"[^\w\s]", " ", topic).split() if w.lower() not in _STOPWORDS]
    core = " ".join(topic_words[:3])

    top_entity = entities[0] if entities else ""
    second_entity = entities[1] if len(entities) > 1 else ""

    subj_words = [w for w in re.sub(r"[^\w\s]", " ", subject).split() if w.lower() not in _STOPWORDS]
    short_subject = " ".join(subj_words[:3])

    return [
        # Exhibit A — main subject / entity
        [q for q in [top_entity, core, short_subject] if q],
        # Exhibit B — secondary entity or topic + entity combo
        [q for q in [
            f"{top_entity} {core}".strip() if top_entity and core else "",
            second_entity,
            core,
        ] if q],
        # Exhibit C — topic itself as a concept
        [q for q in [core, short_subject, topic_words[0] if topic_words else ""] if q],
        # Exhibit D — secondary context angle
        [q for q in [
            f"{second_entity}" if second_entity else "",
            short_subject,
            core,
        ] if q],
    ]


def _fetch_wikimedia(
    query: str,
    exclude_urls: set[str] | None = None,
    anchors: set[str] | None = None,
) -> str | None:
    """
    Wikimedia Commons image search — free, no key, CC-licensed.
    Filters out irrelevant titles, unanchored files, and non-photographic symbols/logos/screenshots.
    """
    if not query or len(query.strip()) < 2:
        return None
    exclude_urls = exclude_urls or set()
    try:
        resp = requests.get(
            "https://commons.wikimedia.org/w/api.php",
            params={
                "action":       "query",
                "generator":    "search",
                "gsrnamespace": 6,
                "gsrsearch":    f"filetype:bitmap {query}",
                "gsrlimit":     10,
                "prop":         "imageinfo",
                "iiprop":       "url|size|mime",
                "iiurlwidth":   900,
                "format":       "json",
                "origin":       "*",
            },
            headers=HEADERS,
            timeout=6,
        )
        if not resp.ok:
            return None

        pages = resp.json().get("query", {}).get("pages", {})
        candidates = []
        for page in pages.values():
            title = page.get("title", "")
            if _has_bad_file_pattern(query, title):
                continue
            if not _relevant(query, title):
                continue
            if not _anchored(title, anchors):
                continue

            info = page.get("imageinfo", [{}])[0]
            url = info.get("thumburl") or info.get("url", "")
            mime = info.get("mime", "")
            w = info.get("thumbwidth", 0)
            h = info.get("thumbheight", 0)

            if not url or url in exclude_urls or _has_bad_file_pattern(query, url):
                continue
            if any(x in mime for x in ("svg", "gif", "tiff")):
                continue
            if w < 400 or h < 200:
                continue
            aspect_score = w / max(h, 1)
            candidates.append((aspect_score * w, url))

        if candidates:
            candidates.sort(reverse=True)
            return candidates[0][1]

    except Exception as e:
        log.debug("Wikimedia fetch failed for %r: %s", query, e)
    return None


def _fetch_wikipedia_lead_image(query: str, anchors: set[str] | None = None) -> str | None:
    """
    Wikipedia REST summary API — returns a relevance- and anchor-verified article lead image.
    Prefers 300px+ thumbnail over full-res originalimage for fast UI & PDF rendering.
    """
    if not query or len(query.strip()) < 2:
        return None
    try:
        search_resp = requests.get(
            "https://en.wikipedia.org/w/api.php",
            params={
                "action":   "query",
                "list":     "search",
                "srsearch": query,
                "srlimit":  3,
                "format":   "json",
                "origin":   "*",
            },
            headers=HEADERS,
            timeout=6,
        )
        if not search_resp.ok:
            return None

        results = search_resp.json().get("query", {}).get("search", [])
        chosen_title = None
        for item in results:
            t = item.get("title", "")
            if _relevant(query, t) and _anchored(t, anchors) and not _has_bad_file_pattern(query, t):
                chosen_title = t
                break
        if not chosen_title:
            return None

        summary_resp = requests.get(
            f"https://en.wikipedia.org/api/rest_v1/page/summary/{quote(chosen_title)}",
            headers=HEADERS,
            timeout=6,
        )
        if not summary_resp.ok:
            return None

        data = summary_resp.json()
        original = data.get("originalimage", {}).get("source")
        thumb = data.get("thumbnail", {}).get("source")
        tw = data.get("thumbnail", {}).get("width", 0) or 0
        th = data.get("thumbnail", {}).get("height", 0) or 0

        if thumb and tw >= 300:
            img_url = thumb
        else:
            img_url = original or thumb

        if not img_url or _has_bad_file_pattern(query, img_url):
            return None
        if tw and tw < 200:
            return None
        if th and tw and (th > tw * 1.5):
            return thumb if (thumb and not _has_bad_file_pattern(query, thumb)) else None
        return img_url

    except Exception as e:
        log.debug("Wikipedia lead image failed for %r: %s", query, e)
        return None
