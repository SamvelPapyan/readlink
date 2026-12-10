import hashlib
import json
import re
import time
from urllib.parse import quote, urljoin, urlsplit

import requests
from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.files import File

from .services import MAX_PDF

OPEN_LIBRARY = "https://openlibrary.org"
ARCHIVE = "https://archive.org"
DEFAULT_TITLES = ("Pride and Prejudice", "The Time Machine", "The Adventures of Sherlock Holmes")
PDF_FORMATS = {"pdf", "text pdf", "image pdf", "additional pdf"}
ARCHIVE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}")
WORK_ID = re.compile(r"(?:/works/)?(OL\d+W)")


def api_json(url, params=None, response_limit=3_000_000):
    email = settings.LIBRARY_CONTACT_EMAIL
    agent = f"ReadLink/1.0 ({email})" if email else "ReadLink/1.0"
    try:
        with requests.get(url, params=params, headers={"User-Agent": agent},
                          timeout=(8, 12), stream=True, allow_redirects=False) as response:
            if response.status_code != 200:
                raise ValueError
            raw = bytearray()
            for chunk in response.iter_content(65536):
                raw.extend(chunk)
                if len(raw) > response_limit:
                    raise ValueError
            value = json.loads(raw)
            if not isinstance(value, dict):
                raise ValueError
            return value
    except (requests.RequestException, ValueError) as error:
        raise ValidationError("Արտաքին գրադարանը ժամանակավորապես հասանելի չէ։ Փորձիր ավելի ուշ։") from error


def author_list(value):
    if isinstance(value, list):
        return ", ".join(name for name in value if isinstance(name, str))[:180]
    return value[:180] if isinstance(value, str) else ""


def print_books(query, genre):
    params = {"q": query or " OR ".join(f'"{title}"' for title in DEFAULT_TITLES), "fields": "key,title,author_name,cover_i,number_of_pages_median",
              "limit": 20, "lang": "en"}
    if genre:
        params["subject"] = genre
    for doc in api_json(f"{OPEN_LIBRARY}/search.json", params).get("docs", []):
        match = WORK_ID.fullmatch(str(doc.get("key", "")))
        if not match or not isinstance(doc.get("title"), str):
            continue
        work_id = match[1]
        cover = doc.get("cover_i")
        total = doc.get("number_of_pages_median")
        yield {
            "id": f"ol:{work_id}", "title": doc["title"][:220], "author": author_list(doc.get("author_name")),
            "genre": genre, "format": "print", "total": total if type(total) is int and 0 < total <= 100000 else None,
            "cover": f"https://covers.openlibrary.org/b/id/{cover}-M.jpg" if type(cover) is int and cover > 0 else "",
            "url": f"{OPEN_LIBRARY}/works/{work_id}", "source": "Open Library",
        }


def archived_books(query, genre):
    if query:
        phrase = re.sub(r'[\x00-\x1f"\\]', " ", query).strip()
        conditions = ["(" + " OR ".join(f'{field}:"{phrase}"' for field in ("title", "creator", "subject")) + ")"]
    elif not genre:
        conditions = ["(" + " OR ".join(f'title:"{title}"' for title in DEFAULT_TITLES) + ")"]
    else:
        conditions = []
    if genre:
        conditions.append(f'subject:"{genre}"')
    match = " AND ".join(conditions)
    query = ('mediatype:texts AND collection:americana AND date:[* TO 1928-12-31] '
             'AND NOT access-restricted-item:true AND (format:"Text PDF" OR format:"Image PDF" OR format:PDF) '
             f'AND {match}')
    data = api_json(f"{ARCHIVE}/advancedsearch.php", {
        "q": query, "fl[]": ["identifier", "title", "creator"], "rows": 20, "output": "json",
    })
    for doc in data.get("response", {}).get("docs", []):
        identifier = doc.get("identifier", "")
        if not ARCHIVE_ID.fullmatch(str(identifier)) or not isinstance(doc.get("title"), str):
            continue
        yield {
            "id": f"ia:{identifier}", "title": doc["title"][:220], "author": author_list(doc.get("creator")),
            "genre": genre, "format": "pdf", "total": None,
            "cover": f"{ARCHIVE}/services/img/{identifier}", "url": f"{ARCHIVE}/details/{identifier}",
            "source": "Internet Archive",
        }


def search_books(query, genre, kind):
    key = "external-library:" + hashlib.sha256(repr((kind, query, genre)).encode()).hexdigest()
    records = cache.get(key)
    if records is None:
        provider = archived_books if kind == "pdf" else print_books
        records = list(provider(query, genre))
        cache.set(key, records, 900)
    return records


def public_pdf(identifier):
    if not ARCHIVE_ID.fullmatch(identifier):
        raise ValidationError("Արտաքին գրքի նույնացուցիչը սխալ է։")
    metadata = api_json(f"{ARCHIVE}/metadata/{identifier}", response_limit=6_000_000)
    flags = metadata.get("metadata", {})
    if any(str(flags.get(key, "")).lower() in {"true", "1", "yes"}
           for key in ("access-restricted-item", "is_dark")) or metadata.get("is_dark"):
        raise ValidationError("Այս PDF-ի ներբեռնումը սահմանափակված է։")
    files = []
    for item in metadata.get("files", []):
        name = item.get("name", "")
        kind = str(item.get("format", "")).lower()
        try:
            size = int(item.get("size", 0))
        except (TypeError, ValueError):
            continue
        if (isinstance(name, str) and "/" not in name and "\\" not in name and name.lower().endswith(".pdf")
                and kind in PDF_FORMATS and 0 < size <= MAX_PDF
                and str(item.get("private", "")).lower() not in {"1", "true", "yes"}):
            files.append((kind != "text pdf", size, name))
    if not files:
        raise ValidationError("Այս գրքի համար բաց ներբեռնման PDF մինչև 35 ՄԲ չի գտնվել։")
    name = min(files)[2]
    return f"{ARCHIVE}/download/{identifier}/{quote(name, safe='')}"


def is_archive_download(url):
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    return (parsed.scheme == "https" and (host == "archive.org" or host.endswith(".archive.org"))
            and not parsed.username and not parsed.password and parsed.port in {None, 443})


def download_pdf(identifier, temporary):
    url = public_pdf(identifier)
    try:
        for _ in range(5):
            if not is_archive_download(url):
                raise ValueError
            with requests.get(url, stream=True, timeout=(8, 12), allow_redirects=False) as response:
                if response.is_redirect:
                    url = urljoin(url, response.headers["Location"])
                    continue
                if response.status_code != 200 or "html" in response.headers.get("content-type", "").lower():
                    raise ValueError
                size = 0
                deadline = time.monotonic() + 45
                for chunk in response.iter_content(64 * 1024):
                    size += len(chunk)
                    if size > MAX_PDF or time.monotonic() > deadline:
                        raise ValueError
                    temporary.write(chunk)
                temporary.seek(0)
                if b"%PDF-" not in temporary.read(1024):
                    raise ValueError
                temporary.seek(0)
                result = File(temporary, name="archive.pdf")
                result.size = size
                return result
        raise ValueError
    except (requests.RequestException, KeyError, ValueError) as error:
        raise ValidationError("Չհաջողվեց ներբեռնել բաց PDF-ը Internet Archive-ից։") from error
