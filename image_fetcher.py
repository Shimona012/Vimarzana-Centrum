"""
vimarzana_centrum / image_fetcher.py
====================================
Fetches real free images for case file exhibits.

Strategy (all free, no keys):
  1. Wikimedia Commons — structured depictsearch (most accurate, uses Wikidata Q-items)
  2. Wikimedia Commons — keyword search (broader, good fallback)
  3. Wikipedia REST summary API — article lead image

If all three fail, image_url is left as None and the frontend shows the
emoji/icon placeholder card instead (expected, not a bug).

Key fix: queries are now SHORT (2-4 words), not the full verbose subject sentence.
Long queries confuse Wikimedia's search and return tangentially related images
(e.g. "zebra shark" when searching for "zebra stripes research evidence").
"""

import re, logging, requests
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote

log = logging.getLogger("vimarzana.image_fetcher")

HEADERS = {
    "User-Agent": (
        "VimarzanaCentrum/1.0 (https://vimarzanacentrum.example; "
        "contact: contact@vimarzanacentrum.example) requests/python"
    )
}


def fetch_exhibit_images(
    photos: list[dict],
    dominant_topic: str,
    subject: str = "",
    entities: list[str] | None = None,
) -> list[dict]:
    """
    Fetch a real relevant image for each exhibit.
    Each exhibit gets a different angle on the topic so photos don't all look the same.
    """
    entities = entities or []

    # Build a shortlist of progressively more specific queries per exhibit
    # SHORT = better. 2-4 words only. Wikimedia is a filename/description search,
    # not a semantic search engine — long queries hurt more than they help.
    queries_per_exhibit = _build_queries(dominant_topic, subject, entities)

    def _fetch_one(args):
        idx, photo = args
        photo_q = str(photo.get("search_query", "") or "").strip()
        label_raw = str(photo.get("label", "") or "")
        label_clean = re.sub(r"^Exhibit\s+[A-Z]\s*[-—:]\s*", "", label_raw, flags=re.I).strip()

        query_list = []
        if photo_q and len(photo_q.split()) <= 5:
            query_list.append(photo_q)
        if label_clean and len(label_clean.split()) <= 4 and label_clean not in query_list:
            query_list.append(label_clean)
        for q in queries_per_exhibit[idx % len(queries_per_exhibit)]:
            if q and q not in query_list:
                query_list.append(q)

        url = None
        used_query = query_list[0] if query_list else dominant_topic

        for q in query_list:
            candidate = _fetch_wikipedia_lead_image(q) or _fetch_wikimedia(q)
            if candidate and re.match(r"^https?://", candidate, re.I):
                url = candidate
                used_query = q
                break

        if not url:
            log.info(
                "No image found for exhibit %s (tried: %s) — showing placeholder",
                photo.get("exhibit", ""), ", ".join(repr(q) for q in query_list)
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
    # Extract the core 2-3 word topic (strip filler words)
    _STOP = {"the","a","an","of","in","on","at","to","for","with","by","and","or","is","are","was","were","its","this","that","these","those","has","have","been"}
    topic_words = [w for w in re.sub(r'[^\w\s]', ' ', topic).split() if w.lower() not in _STOP]
    core = " ".join(topic_words[:3])  # max 3 words from topic

    # Top entity (person, org, place)
    top_entity = entities[0] if entities else ""
    second_entity = entities[1] if len(entities) > 1 else ""

    # Subject — take first 4 non-stop words as a short phrase
    subj_words = [w for w in re.sub(r'[^\w\s]', ' ', subject).split() if w.lower() not in _STOP]
    short_subject = " ".join(subj_words[:3])

    return [
        # Exhibit A — the main subject / entity
        [q for q in [top_entity, core, short_subject] if q],

        # Exhibit B — secondary entity or topic + entity combo
        [q for q in [
            f"{top_entity} {core}".strip() if top_entity and core else "",
            second_entity,
            core,
        ] if q],

        # Exhibit C — the topic itself as a concept
        [q for q in [core, short_subject, topic_words[0] if topic_words else ""] if q],

        # Exhibit D — secondary context angle
        [q for q in [
            f"{second_entity}" if second_entity else "",
            f"{core} data" if core else "",
            short_subject,
            core,
        ] if q],
    ]


def _fetch_wikimedia(query: str) -> str | None:
    """
    Wikimedia Commons image search — free, no key, CC-licensed.
    Uses bitmap file search; prefers landscape images over 400x250.
    """
    if not query or len(query.strip()) < 2:
        return None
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
            info = page.get("imageinfo", [{}])[0]
            url  = info.get("thumburl") or info.get("url", "")
            mime = info.get("mime", "")
            w    = info.get("thumbwidth", 0)
            h    = info.get("thumbheight", 0)

            # skip SVG, GIF, TIFF — JPEG/PNG/WEBP only
            if any(x in mime for x in ("svg", "gif", "tiff")):
                continue
            # skip tiny or portrait-only images
            if w < 400 or h < 200:
                continue
            # prefer landscape (w > h) — portrait images look bad in the exhibit slots
            aspect_score = w / max(h, 1)
            if url:
                # score by landscape-ness * resolution
                candidates.append((aspect_score * w, url))

        if candidates:
            candidates.sort(reverse=True)
            return candidates[0][1]

    except Exception as e:
        log.debug("Wikimedia fetch failed for %r: %s", query, e)
    return None


def _fetch_wikipedia_lead_image(query: str) -> str | None:
    """
    Wikipedia REST summary API — returns the article's lead image.
    Good for named entities (people, places, organisations).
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
                "srlimit":  1,
                "format":   "json",
                "origin":   "*",
            },
            headers=HEADERS,
            timeout=6,
        )
        if not search_resp.ok:
            return None

        results = search_resp.json().get("query", {}).get("search", [])
        if not results:
            return None

        title = results[0]["title"]
        summary_resp = requests.get(
            f"https://en.wikipedia.org/api/rest_v1/page/summary/{quote(title)}",
            headers=HEADERS,
            timeout=6,
        )
        if not summary_resp.ok:
            return None

        data = summary_resp.json()
        # prefer original (full res) over thumbnail
        original = data.get("originalimage", {}).get("source")
        thumb    = data.get("thumbnail", {}).get("source")
        img_url  = original or thumb
        if not img_url:
            return None

        # skip portraits / very small thumbnails
        tw = data.get("thumbnail", {}).get("width", 999)
        th = data.get("thumbnail", {}).get("height", 999)
        if tw < 200 or (th > tw * 1.5):   # skip very portrait-heavy images
            return thumb  # still use thumb if no better option
        return img_url

    except Exception as e:
        log.debug("Wikipedia lead image failed for %r: %s", query, e)
        return None
