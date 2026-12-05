#!/usr/bin/env python3
"""Find the Search Console queries you already rank for that no page owns.

Reads the CSV that Search Console exports (Performance -> Queries -> Export)
and, optionally, your sitemap. Reports three things, in the order they are
worth acting on:

  1. CANNIBALISATION  two or more of your URLs ranking for the same query.
     Needs a query+page table too. This is the only one that is costing you
     a position you already earned.
  2. STRIKING DISTANCE  queries at a position close enough to move, with
     enough impressions to be worth moving. Sorted by impressions.
  3. UNCOVERED  queries with real impressions whose words are missing from
     every URL path in your sitemap, grouped into themes. These are the
     pages you have not written.

No credentials, no API, no network unless --sitemap is a URL.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import io
import json
import os
import re
import sys
import urllib.request
from collections import Counter
from dataclasses import asdict, dataclass, field
from urllib.parse import urldefrag, urlsplit

__version__ = "1.1.0"

# GSC's UI export stops at this many rows. Hitting it exactly means the
# export was truncated and the long tail is missing.
UI_ROW_CAP = 1000

# Words that carry no topical signal, so grouping on them would merge
# unrelated queries. Deliberately short: over-filtering merges real themes.
STOP = {
    "the", "a", "an", "and", "or", "vs", "for", "to", "of", "in", "on", "is",
    "are", "with", "your", "you", "what", "how", "why", "when", "which",
    "does", "do", "can", "best", "better", "it", "my", "we", "i", "at", "by",
    "from", "that", "this", "be", "as", "if", "about", "into", "than",
}

# Header fragments, lower-cased, for the columns we need. English plus the
# common translations; anything unrecognised falls back to column position.
HEADER_HINTS = {
    "query": ("quer", "suchanfrage", "requête", "requete", "consulta"),
    "page": ("page", "seite", "url", "página", "pagina"),
    "clicks": ("click", "klick", "clic"),
    "impressions": ("impression", "impresion", "impressõ"),
    "position": ("position", "posición", "posicion", "posição", "posizione"),
}


@dataclass
class Row:
    query: str
    clicks: int
    impressions: int
    position: float


@dataclass
class Theme:
    key: str
    impressions: int = 0
    clicks: int = 0
    rows: list = field(default_factory=list)

    @property
    def avg_position(self) -> float:
        total = sum(r.impressions for r in self.rows) or 1
        return sum(r.position * r.impressions for r in self.rows) / total

    @property
    def example(self) -> str:
        return max(self.rows, key=lambda r: r.impressions).query


def num(value: str) -> float:
    """Parse a Search Console number: '1,234', '3.18%', '7,4' or '1.234,5'.

    A lone comma followed by exactly three digits is a thousands separator;
    any other lone comma is a decimal comma (German, French, Spanish UIs)."""
    s = re.sub(r"[^0-9.,\-]", "", (value or "").strip())
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        if re.fullmatch(r"-?\d{1,3}(,\d{3})+", s):
            s = s.replace(",", "")
        else:
            s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return 0.0


def _open_csv(path: str) -> tuple[list[str], list[list[str]]]:
    try:
        with open(path, newline="", encoding="utf-8-sig") as handle:
            rows = list(csv.reader(handle))
    except FileNotFoundError:
        raise SystemExit(f"error: {path} does not exist") from None
    except UnicodeDecodeError:
        raise SystemExit(f"error: {path} is not UTF-8 text. Re-export it "
                         "from Search Console as CSV.") from None
    if not rows:
        raise SystemExit(f"error: {path} is empty")
    return [h.strip().lower() for h in rows[0]], rows[1:]


def _find(header: list[str], name: str) -> list[int]:
    hints = HEADER_HINTS[name]
    return [i for i, h in enumerate(header) if any(x in h for x in hints)]


def read_queries(path: str, warnings: list[str] | None = None) -> list[Row]:
    """Read a Search Console Queries export.

    Columns are found by header text, so the comparison export ("Last 28
    days Clicks", "Previous 28 days Clicks", ...) reads the current period
    rather than whatever sits in column 3. Unrecognised headers fall back to
    the classic order: query, clicks, impressions, [ctr], position."""
    warnings = warnings if warnings is not None else []
    header, body = _open_csv(path)
    clicks, imps, pos = (_find(header, n) for n in
                         ("clicks", "impressions", "position"))
    if clicks and imps and pos:
        ci, ii, pi = clicks[0], imps[0], pos[0]
        if len(pos) > 1:
            warnings.append(
                "comparison export detected: using the first period's "
                f"columns ({header[ci]!r}, {header[ii]!r}, {header[pi]!r})")
    else:
        ci, ii, pi = 1, 2, -1
    rows: list[Row] = []
    for raw in body:
        if len(raw) < 4 or not raw[0].strip():
            continue
        rows.append(Row(query=raw[0].strip(), clicks=int(num(raw[ci])),
                        impressions=int(num(raw[ii])),
                        position=num(raw[pi])))
    if not rows:
        raise SystemExit(f"error: no data rows in {path}")
    if sum(r.clicks for r in rows) > sum(r.impressions for r in rows):
        raise SystemExit(
            f"error: {path} has more clicks than impressions, so its columns "
            "were not recognised. Expected query, clicks, impressions, ctr, "
            "position.")
    if len(rows) == UI_ROW_CAP:
        warnings.append(
            f"exactly {UI_ROW_CAP} rows: the Search Console UI caps exports "
            "here, so the long tail is missing. Use the API or Looker Studio "
            "for the full list.")
    return rows


def read_pages(path: str) -> dict[str, list[dict]]:
    """Read a query+page table as query -> [{url, position, impressions}].

    Accepts query-first or page-first column order. URL fragments are
    dropped and repeated query+URL rows (an export split by date, device or
    country) are merged, so one page is never reported as two."""
    header, body = _open_csv(path)
    qcol, pcol = _find(header, "query"), _find(header, "page")
    q_i = qcol[0] if qcol else 0
    p_i = next((i for i in pcol if i != q_i), None)
    if p_i is None:
        sample = next((r for r in body if len(r) > 1), [])
        p_i = 0 if sample and sample[0].strip().startswith("http") else 1
        q_i = 1 if p_i == 0 else 0
        if sample and re.fullmatch(r"[\d.,%\s-]*", sample[q_i]):
            q_i = None  # no text column besides the URL: pages-only export
    imps, pos = _find(header, "impressions"), _find(header, "position")
    merged: dict[str, dict[str, dict]] = {}
    for raw in body if q_i is not None else []:
        if len(raw) <= max(q_i, p_i):
            continue
        query, url = raw[q_i].strip(), urldefrag(raw[p_i].strip())[0]
        if not query or not url.startswith("http"):
            continue
        position = num(raw[pos[0]] if pos else raw[-1])
        shown = int(num(raw[imps[0]])) if imps else 0
        slot = merged.setdefault(query, {}).setdefault(
            url, {"url": url, "position": position, "impressions": 0,
                  "_weighted": 0.0})
        slot["impressions"] += shown
        slot["_weighted"] += position * shown
        slot["position"] = (slot["_weighted"] / slot["impressions"]
                            if slot["impressions"] else
                            min(slot["position"], position))
    if body and not merged:
        raise SystemExit(
            f"error: {path} has no query,page rows. --pages-csv needs one row "
            "per query and page. The Pages.csv from the Search Console UI "
            "lists pages only; get the query+page table from the Search "
            "Console API (dimensions query and page) or Looker Studio.")
    return {q: [{k: v for k, v in u.items() if not k.startswith("_")}
                for u in urls.values()] for q, urls in merged.items()}


def _norm(word: str) -> str:
    """Fold simple plurals so 'templates' in a URL covers 'template'."""
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def tokens(text: str) -> list[str]:
    """Topical words in a query: Unicode-aware, stop words dropped."""
    found = (w.strip(".") for w in re.findall(r"[\w.]+", text.lower()))
    return [_norm(w) for w in found if len(w) > 2 and w not in STOP]


def _fetch(source: str) -> bytes:
    if os.path.exists(source):
        with open(source, "rb") as handle:
            data = handle.read()
    else:
        req = urllib.request.Request(
            source, headers={"User-Agent": f"gsc-gap-audit/{__version__}"})
        with urllib.request.urlopen(req, timeout=30) as response:  # noqa: S310
            data = response.read()
    return gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data


def sitemap_urls(source: str, _depth: int = 0) -> list[str]:
    """Every page URL in a sitemap, following sitemap index files."""
    try:
        body = _fetch(source).decode("utf-8", "replace")
    except (OSError, ValueError) as exc:
        raise SystemExit(f"error: could not read sitemap {source}: {exc}") \
            from None
    locs = re.findall(r"<loc>\s*(?:<!\[CDATA\[)?\s*([^<\]]+?)\s*(?:\]\]>)?\s*"
                      r"</loc>", body)
    if "<sitemapindex" in body and _depth < 2:
        pages: list[str] = []
        for child in locs[:200]:
            pages.extend(sitemap_urls(child, _depth + 1))
        return pages
    return locs


def path_words(urls: list[str]) -> list[set[str]]:
    """The words in each URL's path, one set per URL. The host is ignored:
    a domain like invoice-app.com would otherwise cover every invoice
    query."""
    return [set(tokens(re.sub(r"[/\-_.+]", " ", urlsplit(u).path)))
            for u in urls]


def is_covered(query: str, pages: list[set[str]]) -> bool:
    """Covered when one URL path holds at least two of the query's words
    (or its only word). One shared word is not coverage: /invoice does not
    cover 'invoice number format', and words scattered across unrelated
    URLs do not add up to a page."""
    words = set(tokens(query))
    if not words:
        return True
    need = min(2, len(words))
    return any(len(words & page) >= need for page in pages)


def themes(rows: list[Row]) -> list[Theme]:
    """Group queries by their two most frequent words across the export
    (ties alphabetical). Crude on purpose: it surfaces a theme worth a page,
    it is not a taxonomy."""
    freq = Counter(w for r in rows for w in set(tokens(r.query)))
    groups: dict[str, Theme] = {}
    for row in rows:
        words = sorted(set(tokens(row.query)), key=lambda w: (-freq[w], w))
        if not words:
            continue
        key = " ".join(sorted(words[:2]))
        group = groups.setdefault(key, Theme(key))
        group.impressions += row.impressions
        group.clicks += row.clicks
        group.rows.append(row)
    return sorted(groups.values(), key=lambda g: (-g.impressions, g.key))


def is_brand(query: str, brand: list[str]) -> bool:
    low = query.lower()
    return any(b in low for b in brand)


def audit(queries_csv: str, pages_csv: str | None = None,
          sitemap: str | None = None, min_position: float = 3.0,
          max_position: float = 20.0, min_impressions: int = 5,
          brand: list[str] | None = None) -> dict:
    """Run the audit and return plain data (the CLI only formats this)."""
    warnings: list[str] = []
    brand = [b.lower() for b in (brand or []) if b.strip()]
    rows = read_queries(queries_csv, warnings)
    result: dict = {
        "version": __version__,
        "summary": {"queries": len(rows),
                    "impressions": sum(r.impressions for r in rows),
                    "clicks": sum(r.clicks for r in rows)},
        "warnings": warnings,
        "settings": {"min_position": min_position,
                     "max_position": max_position,
                     "min_impressions": min_impressions, "brand": brand},
        "cannibalisation": None, "striking_distance": [], "uncovered": None,
    }
    if pages_csv:
        pages = read_pages(pages_csv)
        found = [{"query": q, "impressions": sum(u["impressions"] for u in us),
                  "urls": sorted(us, key=lambda u: u["position"])}
                 for q, us in pages.items() if len(us) > 1]
        found.sort(key=lambda c: (-c["impressions"],
                                  c["urls"][0]["position"], c["query"]))
        result["cannibalisation"] = found
    near = [r for r in rows
            if min_position <= r.position < max_position
            and r.impressions >= min_impressions
            and not is_brand(r.query, brand)]
    near.sort(key=lambda r: (-r.impressions, r.position))
    result["striking_distance"] = [asdict(r) for r in near]
    if sitemap:
        urls = sitemap_urls(sitemap)
        if not urls:
            warnings.append(f"sitemap {sitemap} listed no URLs")
        covered = path_words(urls)
        gaps = [r for r in rows if r.impressions >= min_impressions
                and not is_brand(r.query, brand)
                and not is_covered(r.query, covered)]
        result["uncovered"] = [
            {"theme": t.key, "impressions": t.impressions, "clicks": t.clicks,
             "avg_position": round(t.avg_position, 1), "example": t.example,
             "queries": [r.query for r in sorted(
                 t.rows, key=lambda r: -r.impressions)]}
            for t in themes(gaps)]
        result["summary"]["sitemap_urls"] = len(urls)
    return result


def render_text(res: dict, limit: int = 40) -> str:
    """The default terminal report."""
    s, cfg, out = res["summary"], res["settings"], []
    out.append(f"{s['queries']} queries, {s['impressions']} impressions, "
               f"{s['clicks']} clicks")
    out.extend(f"note: {w}" for w in res["warnings"])
    out.append("")
    if res["cannibalisation"] is not None:
        found = res["cannibalisation"]
        out.append(f"== CANNIBALISATION ({len(found)}) == two or more of your "
                   "URLs on one query")
        if not found:
            out.append("  none found")
        for c in found[:limit]:
            out.append(f"  {c['query']}")
            for u in c["urls"]:
                out.append(f"      pos {u['position']:5.1f}  "
                           f"{u['impressions']:6d} imp  {u['url']}")
        out.append("")
    near = res["striking_distance"]
    out.append(f"== STRIKING DISTANCE == position {cfg['min_position']:g} to "
               f"{cfg['max_position']:g}, impressions >= "
               f"{cfg['min_impressions']}")
    for r in near[:limit]:
        out.append(f"  {r['impressions']:6d} imp  pos {r['position']:5.1f}  "
                   f"{r['query'][:72]}")
    more = f", top {limit} shown" if len(near) > limit else ""
    out.append(f"  -- {len(near)} queries, "
               f"{sum(r['impressions'] for r in near)} impressions in reach"
               f"{more}\n")
    if res["uncovered"] is not None:
        gaps = res["uncovered"]
        out.append(f"== UNCOVERED ({len(gaps)} themes) == query words missing "
                   f"from all {s.get('sitemap_urls', 0)} sitemap URL paths")
        if not gaps:
            out.append("  none: every query's words appear in some URL path")
        for g in gaps[:limit]:
            n = len(g["queries"])
            out.append(f"  {g['impressions']:6d} imp  pos "
                       f"{g['avg_position']:5.1f}  {g['theme']:<24}  "
                       f"{n:2d}q  e.g. {g['example'][:40]}")
        out.append("")
    return "\n".join(out)


def _md(text: str) -> str:
    return str(text).replace("|", "\\|")


def render_markdown(res: dict, limit: int = 40) -> str:
    """A report to paste into an issue, a doc or a client email."""
    s, cfg = res["summary"], res["settings"]
    out = ["# Search Console gap audit", "",
           f"{s['queries']} queries, {s['impressions']} impressions, "
           f"{s['clicks']} clicks.", ""]
    out.extend(f"> Note: {w}" for w in res["warnings"])
    if res["warnings"]:
        out.append("")
    if res["cannibalisation"] is not None:
        out += [f"## Cannibalisation ({len(res['cannibalisation'])})", ""]
        if not res["cannibalisation"]:
            out += ["None found.", ""]
        else:
            out += ["| Query | URL | Position | Impressions |",
                    "|---|---|---:|---:|"]
            for c in res["cannibalisation"][:limit]:
                for u in c["urls"]:
                    out.append(f"| {_md(c['query'])} | {u['url']} | "
                               f"{u['position']:.1f} | {u['impressions']} |")
            out.append("")
    out += [f"## Striking distance ({len(res['striking_distance'])})", "",
            f"Position {cfg['min_position']:g} to {cfg['max_position']:g}, "
            f"at least {cfg['min_impressions']} impressions.", "",
            "| Query | Impressions | Clicks | Position |",
            "|---|---:|---:|---:|"]
    for r in res["striking_distance"][:limit]:
        out.append(f"| {_md(r['query'])} | {r['impressions']} | "
                   f"{r['clicks']} | {r['position']:.1f} |")
    out.append("")
    if res["uncovered"] is not None:
        out += [f"## Uncovered ({len(res['uncovered'])} themes)", "",
                "| Theme | Impressions | Avg position | Queries | Example |",
                "|---|---:|---:|---:|---|"]
        for g in res["uncovered"][:limit]:
            out.append(f"| {_md(g['theme'])} | {g['impressions']} | "
                       f"{g['avg_position']:.1f} | {len(g['queries'])} | "
                       f"{_md(g['example'])} |")
        out.append("")
    return "\n".join(out)


def render_csv(res: dict) -> str:
    """One flat table, every finding, no row limit."""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["section", "query", "url", "theme", "clicks", "impressions",
                "position"])
    for c in res["cannibalisation"] or []:
        for u in c["urls"]:
            w.writerow(["cannibalisation", c["query"], u["url"], "", "",
                        u["impressions"], f"{u['position']:.1f}"])
    for r in res["striking_distance"]:
        w.writerow(["striking_distance", r["query"], "", "", r["clicks"],
                    r["impressions"], f"{r['position']:.1f}"])
    for g in res["uncovered"] or []:
        w.writerow(["uncovered", g["example"], "", g["theme"], g["clicks"],
                    g["impressions"], f"{g['avg_position']:.1f}"])
    return buf.getvalue()


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point."""
    parser = argparse.ArgumentParser(
        prog="gsc-gap-audit",
        description="Find the Search Console queries you rank for that no "
                    "page owns.")
    parser.add_argument("queries_csv",
                        help="Search Console > Performance > Queries > Export")
    parser.add_argument("--pages-csv", help="a query+page table (API or "
                        "Looker Studio); enables cannibalisation")
    parser.add_argument("--sitemap", help="sitemap URL or file; follows "
                        "sitemap index files and .gz")
    parser.add_argument("--brand", action="append", default=[],
                        metavar="WORD", help="drop queries containing this "
                        "word (repeatable), e.g. your brand name")
    parser.add_argument("--min-position", type=float, default=3.0,
                        help="striking-distance lower bound (default 3)")
    parser.add_argument("--max-position", type=float, default=20.0,
                        help="striking-distance upper bound (default 20)")
    parser.add_argument("--min-impressions", type=int, default=5,
                        help="ignore queries below this (default 5)")
    parser.add_argument("--format", choices=("text", "md", "csv", "json"),
                        default="text", help="output format (default text)")
    parser.add_argument("--limit", type=int, default=40,
                        help="rows per section for text and md (default 40)")
    parser.add_argument("--version", action="version",
                        version=f"%(prog)s {__version__}")
    args = parser.parse_args(argv)

    res = audit(args.queries_csv, pages_csv=args.pages_csv,
                sitemap=args.sitemap, min_position=args.min_position,
                max_position=args.max_position,
                min_impressions=args.min_impressions, brand=args.brand)
    if args.format == "json":
        print(json.dumps(res, indent=2, ensure_ascii=False))
    elif args.format == "csv":
        sys.stdout.write(render_csv(res))
    elif args.format == "md":
        print(render_markdown(res, args.limit))
    else:
        print(render_text(res, args.limit))
    return 0


if __name__ == "__main__":
    sys.exit(main())
