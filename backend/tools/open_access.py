import re
import time
import requests
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from langchain_core.tools import tool

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; Research.io/1.0)"}


def _get_semantic_scholar(query: str) -> list[dict]:
    params = {
        "query": query,
        "limit": 8,
        "fields": "title,openAccessPdf",
    }
    for attempt in range(2):
        try:
            r = requests.get(
                "https://api.semanticscholar.org/graph/v1/paper/search",
                params=params,
                headers=HEADERS,
                timeout=15,
            )
            if r.status_code == 429 and attempt == 0:
                time.sleep(1.0)
                continue
            r.raise_for_status()
            papers = []
            for p in r.json().get("data", []):
                pdf = p.get("openAccessPdf")
                if pdf and pdf.get("url"):
                    papers.append({"title": p["title"], "pdf_link": pdf["url"]})
            return papers
        except Exception:
            if attempt == 0:
                time.sleep(0.5)
                continue
            return []
    return []


def _build_arxiv_query(query: str) -> str:
    """Build an arXiv search_query favoring exact title matches plus AND-ed terms."""
    words = re.findall(r"[A-Za-z0-9\-]+", query)
    if len(words) <= 1:
        return f"all:{query}"
    and_terms = " AND ".join(f"all:{w}" for w in words[:6])
    clean_phrase = " ".join(words)
    return f'ti:"{clean_phrase}" OR ({and_terms})'


def _get_arxiv(query: str) -> list[dict]:
    try:
        params = {
            "search_query": _build_arxiv_query(query),
            "start": 0,
            "max_results": 8,
            "sortBy": "relevance",
            "sortOrder": "descending",
        }
        r = requests.get(
            "https://export.arxiv.org/api/query",
            params=params,
            headers=HEADERS,
            timeout=15,
        )
        r.raise_for_status()
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        root = ET.fromstring(r.text)
        papers = []
        for entry in root.findall("atom:entry", ns):
            title = entry.find("atom:title", ns)
            title = title.text.strip().replace("\n", " ") if title is not None else ""
            pdf_link = ""
            for link in entry.findall("atom:link", ns):
                if link.get("type") == "application/pdf":
                    pdf_link = link.get("href", "")
                    break
                if link.get("title") == "pdf":
                    pdf_link = link.get("href", "").replace("/abs/", "/pdf/")
                    break
            if title and pdf_link:
                papers.append({"title": title, "pdf_link": pdf_link})
        return papers
    except Exception:
        return []


def _get_springer(query: str) -> list[dict]:
    try:
        url = f"https://link.springer.com/search?query={requests.utils.quote(query)}&openAccess=true"
        r = requests.get(url, headers=HEADERS, timeout=15)
        r.raise_for_status()
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(r.text, "html.parser")
        cards = (
            soup.select("h3.app-card-open__heading a")
            or soup.select("h2.c-card__title a")
            or soup.select("a[href*='/article/']")
        )
        papers = []
        seen_hrefs = set()
        for card in cards:
            title = card.get_text(strip=True)
            href = card.get("href", "")
            if not title or not href or href in seen_hrefs:
                continue
            seen_hrefs.add(href)
            pdf_link = f"https://link.springer.com{href}" if href.startswith("/") else href
            if "/article/" in pdf_link:
                pdf_link = pdf_link.replace("/article/", "/content/pdf/").rstrip("/") + ".pdf"
            papers.append({"title": title, "pdf_link": pdf_link})
            if len(papers) >= 8:
                break
        return papers
    except Exception:
        return []


@tool
def open_access_scraper(query: str) -> dict:
    """Search multiple open-access databases (arXiv, Semantic Scholar, Springer) for research paper PDFs in parallel."""
    scrapers = [_get_semantic_scholar, _get_arxiv, _get_springer]
    all_papers: list[dict] = []

    with ThreadPoolExecutor(max_workers=3) as executor:
        futures = {executor.submit(fn, query): fn.__name__ for fn in scrapers}
        for future in as_completed(futures):
            try:
                all_papers.extend(future.result())
            except Exception:
                pass

    if not all_papers:
        return {"status": "error", "message": "No open-access papers found", "data": []}

    return {"status": "success", "message": f"Found {len(all_papers)} papers", "data": all_papers}
