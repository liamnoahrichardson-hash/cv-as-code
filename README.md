# cv-as-code

One CV source, a tailored version per role, and every build checked before it goes out.

A CV written for one company's problems beats a keyword-stuffed copy of a job ad. But keeping several versions by hand drifts fast: a number gets updated in one and not the others, a link dies, a page spills onto a third sheet. So my CV is built like software.

## How it works

```
content/private/master.json      everything about me, once          (gitignored)
content/private/roles/<role>.json  only what differs for one role   (gitignored)
content/private/facts.json       every figure and where it comes from (gitignored)
content/example/                 fictional content, so anyone can run it
themes/<name>.json               fonts and colours (private themes go in content/private/themes/)
fonts/                           static open-source fonts (OFL)
build.py                         render + check
```

A role file **extends** the master: dicts merge, lists of items merge by `id` (`"drop": true` removes one), and `order` decides which blocks appear and where. `{{...}}` marks an open item: it shows up pink in the draft and the build is not send-ready until it is gone.

```bash
pip install -r requirements.txt
python build.py --list
python build.py demo-se                  # out/demo-se/v1_<date>/cv.html, cv.pdf, cv.txt, checks.md
python build.py demo-se --variant all    # three header designs side by side
```

Nothing is overwritten: every build lands in a new numbered folder, so any earlier version can be compared or sent again.

## The checks

| Check | Why |
|---|---|
| No open `{{items}}` | Drafts never go out by accident |
| No AI-slop words or em dashes | "Passionate, results-driven" is noise to every reader |
| Every figure is in `facts.json` with a source | A number I cannot source is a number I cannot defend in an interview |
| Job-ad keywords present (must / nice) | Screening software reads first; humans read second |
| Exact page count, last page well filled | Two full pages, not two and a half |
| Extracted text starts with name, headline, contact | That is what a parser sees |
| No letter-spaced words | Spaced capitals extract as "E X P E R I E N C E" |
| Theme fonts embedded, no Type3 | Variable web fonts become Type3 glyphs in Chrome PDFs, which some parsers cannot read |
| Every link resolves | A dead GitHub link on a CV is worse than none |

The PDF is rendered by headless Chrome; the plain-text version is generated from the content, not scraped from the PDF, so it pastes cleanly into application forms.

## Design rules

Single column, real text, standard section names, no tables for layout, no boxes. Structure comes from type, spacing and two hairlines. Each employer gets its own theme (for example their public brand fonts and colours), the content stays the same.

Built with Claude Code. MIT licence.
