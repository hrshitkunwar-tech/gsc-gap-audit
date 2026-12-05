# gsc-gap-audit

[![tests](https://github.com/hrshitkunwar-tech/gsc-gap-audit/actions/workflows/test.yml/badge.svg)](https://github.com/hrshitkunwar-tech/gsc-gap-audit/actions/workflows/test.yml) [![secret scan](https://github.com/hrshitkunwar-tech/gsc-gap-audit/actions/workflows/secret-scan.yml/badge.svg)](https://github.com/hrshitkunwar-tech/gsc-gap-audit/actions/workflows/secret-scan.yml) [![release](https://img.shields.io/github/v/release/hrshitkunwar-tech/gsc-gap-audit)](https://github.com/hrshitkunwar-tech/gsc-gap-audit/releases) [![licence: MIT](https://img.shields.io/badge/licence-MIT-blue)](LICENSE) [![python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue)](pyproject.toml) [![dependencies: none](https://img.shields.io/badge/dependencies-none-brightgreen)](pyproject.toml)

Find the Search Console queries you already rank for that no page owns.

No credentials, no API, no dependencies. It reads the CSV that Search Console
already exports, so it runs on someone else's site as easily as your own.

## Quickstart

In Search Console: **Performance → Queries → Export → Download CSV**, unzip,
then:

```
uvx --from git+https://github.com/hrshitkunwar-tech/gsc-gap-audit gsc-gap-audit Queries.csv
```

Or clone it and run the single file. Python 3.9+, standard library only:

```
python3 gsc_gap_audit.py Queries.csv --sitemap https://example.com/sitemap.xml --brand yourbrand
```

## What it reports, in the order worth acting on

**1. Cannibalisation.** Two or more of your own URLs ranking for the same
query. This is the only finding that is costing you a position you already
earned. The usual case is a blog post and a feature page written a year apart
on the same topic: Google holds both and ranks neither well.

**2. Striking distance.** Queries sitting between position 3 and 20 with real
impressions, sorted by impressions. Search Console can show you this with a
filter; it is here so the three lists come out of one run.

**3. Uncovered.** Queries with impressions where no single URL in your sitemap
carries at least two of the query's words, grouped into themes. These are
usually the pages you have not written.

## Example

Run on the invented sample in [`sample/`](sample/) (a staff-scheduling company
that does not exist), so you can reproduce it:

```
python3 gsc_gap_audit.py sample/Queries.csv --pages-csv sample/QueriesAndPages.csv \
  --sitemap sample/sitemap.xml --brand larkspur
```

```
38 queries, 45228 impressions, 1196 clicks

== CANNIBALISATION (2) == two or more of your URLs on one query
  employee scheduling software
      pos   5.9    2900 imp  https://larkspur.example/features/employee-scheduling-software
      pos   9.0    1220 imp  https://larkspur.example/blog/best-employee-scheduling-software
  shift swap policy template
      pos   6.1     510 imp  https://larkspur.example/features/shift-swap
      pos   6.8     374 imp  https://larkspur.example/templates/shift-swap-policy

== STRIKING DISTANCE == position 3 to 20, impressions >= 5
    4120 imp  pos   6.8  employee scheduling software
    1905 imp  pos  13.1  predictive scheduling laws
    1310 imp  pos  17.5  overtime calculator california
  ...
  -- 21 queries, 19158 impressions in reach

== UNCOVERED (19 themes) == query words missing from all 10 sitemap URL paths
    5230 imp  pos  44.0  app clock                  1q  e.g. time clock app
    2374 imp  pos  28.6  accrual pto                3q  e.g. pto accrual calculator
    2105 imp  pos  52.7  rota staff                 1q  e.g. staff rota
  ...
```

The full run is in [`example-output.txt`](example-output.txt).

## Options

| Flag | Default | What it does |
|---|---|---|
| `--pages-csv FILE` | off | A query+page table. Turns on the cannibalisation section. |
| `--sitemap URL_OR_FILE` | off | Turns on the uncovered section. Follows sitemap index files and `.gz`. |
| `--brand WORD` | none | Drops queries containing this word. Repeat it for several. |
| `--min-position` / `--max-position` | 3 / 20 | Striking-distance window. |
| `--min-impressions` | 5 | Ignore anything below this. |
| `--format text\|md\|csv\|json` | text | `md` pastes into a doc or issue; `csv` and `json` carry every row. |
| `--limit` | 40 | Rows per section for `text` and `md`. |

## Getting the query+page table

The Search Console UI cannot export it: its `Pages.csv` lists pages only, and
the tool refuses that file rather than guess. Pull it from the Search Console
API (dimensions `query` and `page`) or a Looker Studio table with both. Either
column order works, and repeated rows for the same query and URL (an export
split by date or device) are merged. URL fragments such as `#faq` are dropped,
so a jump link is never reported as a second page.

## Use it from code

```python
from gsc_gap_audit import audit
result = audit("Queries.csv", sitemap="sitemap.xml", brand=["acme"])
result["striking_distance"][:5]
```

## Use it as an agent skill

The repo ships a [`SKILL.md`](SKILL.md), so Claude Code and other agents that
read skills can run the audit and explain the output:

```
npx skills add hrshitkunwar-tech/gsc-gap-audit
```

## Exports it understands

- The standard Queries export, with or without the UTF-8 byte order mark.
- The comparison export ("Last 28 days Clicks", "Previous 28 days Clicks",
  ...). It reads the first period and says so.
- Translated headers, and decimal commas (`7,4`) from German, French or
  Spanish UIs.
- Queries in any language. Words are split on Unicode letters, so `über` stays
  `über`.

## What it won't do

- **Measure intent.** A query you rank third for may belong to a student, a
  job seeker or a monitoring robot. Read the queries before acting.
- **Suggest a fix.** Whether a theme deserves a new page or a section on an
  existing one is a judgement call. Guessing it is how sites end up
  cannibalising themselves.
- **See past the export.** Search Console samples, drops anonymised queries
  and caps the UI export at 1,000 rows. The tool warns when it sees exactly
  1,000. Positions are period averages.
- **Read your pages.** Coverage is judged from URL path words. A page can
  cover a topic without the words in its URL, and sites with opaque URLs
  (`/p/12345`) will show everything as uncovered. Treat that section as a list
  to check.
- **Group queries well.** Themes are keyed on each query's two most common
  words across the export. It is crude on purpose and will sometimes group
  badly.

## Tests

```
python3 -m unittest discover -s tests
```

## No terminal?

<https://mindlyft.io/tools/search-console-gap-audit> runs the same checks in
your browser on the files Search Console exports. The file is never uploaded.

## Licence

MIT, see [LICENSE](LICENSE). The Mindlyft name and logo are not covered by
the licence grant.

---

Built by Mindlyft. We get paid for the fixing, not the finding, and the
finding is yours to keep either way: <https://mindlyft.io/r/gh>
