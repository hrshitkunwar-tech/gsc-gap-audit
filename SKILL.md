---
name: gsc-gap-audit
description: Find the Google Search Console queries a site already ranks for that no page owns. Reads the CSV Search Console exports (no API, no credentials) and reports cannibalisation, striking-distance queries and uncovered topic clusters. Use when someone asks for search console gaps, striking distance keywords, keyword cannibalisation, "queries no page owns", "what should we write next", or an SEO content audit from a GSC export.
license: MIT
---

# gsc-gap-audit

Turns a Search Console export into three lists, in the order worth acting on:

1. **Cannibalisation**: two or more of the site's URLs ranking for the same query.
2. **Striking distance**: queries already inside a movable position with real impressions.
3. **Uncovered**: query clusters with impressions whose words appear in no sitemap URL.

The script is `gsc_gap_audit.py`, next to this file. Python 3.9+, standard library only. The only network call is `--sitemap`, which reads the sitemap.

## Step 1. Get the export

Ask the user for the CSV, or tell them how to get it:

- Search Console → **Performance** → **Queries** tab → **Export** → **Download CSV**. Unzip it. The file you need is `Queries.csv`.
- For cannibalisation, they also need a query-and-page table, one row per `query, page, clicks, impressions, ctr, position`. The Search Console UI cannot export that (its `Pages.csv` lists pages only), so pull it from the Search Console API (dimensions `query` and `page`) or a Looker Studio table with both. Without it, skip `--pages-csv`; the other two sections still run.

The script finds columns by header text (English and common translations) and falls back to position. It reads the comparison export's first period, decimal commas (`6,3`), and a UTF-8 byte order mark. It stops with an error if clicks exceed impressions, which means the columns were not recognised, and warns at exactly 1,000 rows (the UI export cap).

## Step 2. Run it

```
python3 gsc_gap_audit.py Queries.csv
python3 gsc_gap_audit.py Queries.csv --sitemap https://example.com/sitemap.xml
python3 gsc_gap_audit.py Queries.csv --pages-csv QueriesAndPages.csv --sitemap https://example.com/sitemap.xml --brand acme
python3 gsc_gap_audit.py Queries.csv --format md     # paste-ready tables
```

Options:

- `--min-position 3` / `--max-position 20`: striking-distance window
- `--min-impressions 5`: ignore anything below this
- `--brand WORD` (repeatable): drop branded queries, which are not gaps
- `--format text|md|csv|json`: `json` when you need every row to reason over
- `--sitemap` accepts a URL or a local file and follows sitemap index files

## Step 3. Read the output for the user

Report the sections in order, and keep these points straight:

- **Cannibalisation first.** It is the only finding costing a position the site already earned. For each query, name both URLs and their positions.
- **Striking distance** is sorted by impressions. Call out queries at positions 4 to 15 with the most impressions; that is where clicks are being lost.
- **Uncovered** is a path-word proxy: a query counts as covered only when one URL path holds two of its words. A page can cover a topic without those words in its URL. Treat it as a list to check, not a list of pages to write.
- **Filter out noise before recommending anything.** Long, keyword-stuffed queries that string brand names and a month together are usually monitoring bots, not buyers. The tool cannot tell the difference, so say so.

## Limits to state plainly

- Themes group queries by their two most common words across the export. It is crude on purpose and will sometimes put unrelated queries together.
- Search Console samples and truncates. Anonymised queries are missing, and positions are period averages.
- Nothing here measures intent or recommends a fix. Deciding between a new page and a section on an existing one is a judgement call; make it with the user rather than guessing.

## No terminal?

The browser version runs the same checks without uploading the file: https://mindlyft.io/tools/search-console-gap-audit

To try it first, run it on the invented export in `sample/` (`Queries.csv`, `QueriesAndPages.csv`, `sitemap.xml`).

Built by Mindlyft: https://mindlyft.io/r/gh
