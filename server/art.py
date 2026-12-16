"""A random public-domain artwork from the Art Institute of Chicago.

API docs: https://api.artic.edu/docs/ — open, no key, no rate limit worth
worrying about at one call an hour.

Two quirks worth knowing, both found the hard way:
  * the IIIF image server returns 403 unless you identify yourself with an
    AIC-User-Agent header (their stated policy);
  * only the cached derivatives are fast. 1686px and 843px come back in about
    a second; ask for any other width and the server generates it on demand,
    which outlives our timeout. ("max" is worse — the originals are big enough
    to trip Pillow's decompression-bomb guard.) We take 1686 so that a
    landscape canvas still has pixels to spare after the full-bleed crop.
"""
import random

SEARCH = "https://api.artic.edu/api/v1/artworks/search"
IIIF = "https://www.artic.edu/iiif/2/{image_id}/full/{w},/0/default.jpg"
SIZES = (1686, 843)
HEADERS = {"AIC-User-Agent": "gift-frame (personal e-ink photo frame)"}

FIELDS = ("id,title,artist_title,artist_display,date_display,image_id,"
          "medium_display,place_of_origin,classification_title")

# Elasticsearch caps us at offset 1000, so page*limit must stay <= 1000.
# There are ~1000 public-domain paintings with images, so pages 1-10 at 100
# per page reach essentially the whole pool.
PAGE_LIMIT, MAX_PAGE = 100, 10

# paintings look best on the panel; the rest are the fallback pool
KINDS = ["painting", "drawing", "print"]


class ArtError(Exception):
    """Something went wrong reaching the museum — shown in the web UI."""


def _search(kind, page):
    import requests
    params = {
        "limit": PAGE_LIMIT, "page": page, "fields": FIELDS,
        "query[bool][must][0][term][is_public_domain]": "true",
        "query[bool][must][1][exists][field]": "image_id",
    }
    if kind:
        params["query[bool][must][2][match][classification_title]"] = kind
    try:
        r = requests.get(SEARCH, params=params, timeout=25, headers=HEADERS)
    except requests.RequestException:
        raise ArtError("couldn't reach the museum — will try again later")
    if not r.ok:
        raise ArtError(f"the museum's API answered {r.status_code}")
    try:
        return r.json().get("data") or []
    except ValueError:
        raise ArtError("the museum sent something we couldn't read")


def pick(exclude=(), kind="painting"):
    """Metadata for one random public-domain artwork.

    `exclude` is a collection of recently-shown ids, so the frame doesn't
    repeat itself two hours running.
    """
    exclude = set(exclude or ())
    pools = [kind] + [k for k in KINDS if k != kind] + [None]
    for pool in pools:
        for _ in range(3):
            rows = _search(pool, random.randint(1, MAX_PAGE))
            rows = [a for a in rows if a.get("image_id") and a.get("title")]
            fresh = [a for a in rows if a["id"] not in exclude] or rows
            if fresh:
                return _clean(random.choice(fresh))
    raise ArtError("the museum had nothing to show just now")


def _clean(a):
    artist = (a.get("artist_title") or "").strip()
    # artist_display carries dates/nationality over several lines; keep line 1
    if not artist:
        artist = (a.get("artist_display") or "").split("\n")[0].strip()
    return {
        "id": a.get("id"),
        "title": (a.get("title") or "Untitled").strip(),
        "artist": artist or "Unknown artist",
        "date": (a.get("date_display") or "").strip(),
        "medium": (a.get("medium_display") or "").strip(),
        "place": (a.get("place_of_origin") or "").strip(),
        "kind": (a.get("classification_title") or "").strip(),
        "image_id": a.get("image_id"),
        "credit": "Art Institute of Chicago · public domain",
    }



def fetch_image(image_id):
    import requests
    last = "couldn't download the artwork"
    for width in SIZES:
        try:
            r = requests.get(IIIF.format(image_id=image_id, w=width),
                             timeout=45, headers=HEADERS)
        except requests.RequestException:
            continue
        if r.ok and r.headers.get("content-type", "").startswith("image"):
            return r.content
        last = f"the image server answered {r.status_code}"
    raise ArtError(last)
