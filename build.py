#!/usr/bin/env python3
"""cv-as-code: one CV source, many tailored versions, every build checked.

    python build.py <role>                 build content/<private|example>/roles/<role>.json
    python build.py <role> --variant all   render every header variant side by side
    python build.py --list                 list roles

A role file extends the master file. Output lands in out/<role>/vN_<date>/
as cv.html, cv.pdf, cv.txt and checks.md. Nothing is overwritten.
"""
import argparse
import base64
import datetime as dt
import html
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parent
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
VARIANTS = ["slide", "band", "quiet"]


# ---------------------------------------------------------------- content

def content_dir():
    """Private content wins; the example content keeps the repo runnable for anyone."""
    private = ROOT / "content" / "private"
    return private if (private / "master.json").exists() else ROOT / "content" / "example"


def merge(base, over):
    """Dicts merge key by key. Lists of dicts with an 'id' merge by id
    (base order kept, new ids appended, {"id": x, "drop": true} removes x).
    Anything else: the override replaces the base."""
    if isinstance(base, dict) and isinstance(over, dict):
        out = dict(base)
        for k, v in over.items():
            out[k] = merge(base[k], v) if k in base else v
        return out
    if (isinstance(base, list) and isinstance(over, list) and over
            and all(isinstance(i, dict) and "id" in i for i in base + over)):
        by_id = {i["id"]: i for i in base}
        order = [i["id"] for i in base]
        for item in over:
            if item["id"] in by_id:
                by_id[item["id"]] = merge(by_id[item["id"]], item)
            else:
                by_id[item["id"]] = item
                order.append(item["id"])
        return [by_id[i] for i in order if not by_id[i].get("drop")]
    return over


def load_role(role):
    cdir = content_dir()
    master = json.loads((cdir / "master.json").read_text())
    if role == "master":
        return master, cdir
    role_file = cdir / "roles" / f"{role}.json"
    if not role_file.exists():
        sys.exit(f"No role file: {role_file}")
    cv = merge(master, json.loads(role_file.read_text()))
    if cv.get("order"):  # role decides block order; blocks not listed are dropped
        by_id = {b["id"]: b for b in cv["blocks"]}
        missing = [i for i in cv["order"] if i not in by_id]
        if missing:
            sys.exit(f"order names unknown blocks: {missing}")
        cv["blocks"] = [by_id[i] for i in cv["order"]]
    return cv, cdir


# ---------------------------------------------------------------- render

TODO = re.compile(r"\{\{(.+?)\}\}")


def rich(s):
    """Content may carry <b>, <i>, <a href>. {{...}} marks an open item:
    shown in pink in the draft, and the check fails until it is gone."""
    return TODO.sub(r'<mark class="todo">[\1]</mark>', s)


def esc(s):
    return html.escape(s, quote=True)


def block_html(b):
    t, title = b["type"], b.get("title")
    h = [f'<section class="blk blk-{t}" id="{esc(b["id"])}">']
    if title:
        h.append(f"<h2>{esc(title)}</h2>")
    if t == "pitch":
        h.append('<ol class="pitch">')
        for i in b["items"]:
            h.append(f'<li><strong>{rich(i["lead"])}</strong> {rich(i["text"])}</li>')
        h.append("</ol>")
    elif t == "proof":
        h.append('<ul class="proof">')
        for i in b["items"]:
            name = f'<a href="{esc(i["href"])}">{esc(i["name"])}</a>' if i.get("href") else esc(i["name"])
            link = f' <span class="url">{esc(i["href"].replace("https://", ""))}</span>' if i.get("href") else ""
            h.append(f'<li><strong>{name}</strong>{link}. {rich(i["text"])}</li>')
        h.append("</ul>")
    elif t == "figures":
        # one line of text, so screening software reads value and caption together
        cells = " <span class=\"sep\">·</span> ".join(
            f'<span class="fig"><b>{rich(i["v"])}</b> {rich(i["c"])}</span>' for i in b["items"])
        h.append(f'<p class="figures">{cells}</p>')
    elif t == "list":
        h.append('<ul class="b">' + "".join(f"<li>{rich(i)}</li>" for i in b["items"]) + "</ul>")
    elif t == "cases":
        for i in b["items"]:
            h.append(f'<div class="case"><h3>{rich(i["title"])} <span>| {rich(i["ctx"])}</span></h3>'
                     f'<p>{rich(i["text"])}</p></div>')
    elif t == "text":
        h += [f"<p>{rich(p)}</p>" for p in b["paragraphs"]]
    elif t == "jobs":
        for j in b["items"]:
            head = esc(j["org"]) + (f' | {rich(j["ctx"])}' if j.get("ctx") else "")
            h.append('<div class="job">')
            h.append(f'<h3>{head}<span class="dates"> · {esc(j["dates"])}</span></h3>')
            if j.get("titles"):
                h.append('<p class="titles">' + "<br>".join(rich(x) for x in j["titles"]) + "</p>")
            if j.get("bullets"):
                h.append('<ul class="b">' + "".join(f"<li>{rich(x)}</li>" for x in j["bullets"]) + "</ul>")
            if j.get("text"):
                h.append(f'<p>{rich(j["text"])}</p>')
            h.append("</div>")
    elif t == "receipts":
        # claim, the evidence behind it, and how much of it was mine
        h.append('<table class="receipts"><thead><tr><th>Claim</th><th>Receipt</th><th>My part</th></tr></thead><tbody>')
        for i in b["items"]:
            h.append(f'<tr><td>{rich(i["claim"])}</td><td>{rich(i["receipt"])}</td><td class="role">{rich(i["role"])}</td></tr>')
        h.append("</tbody></table>")
    elif t == "decisions":
        for i in b["items"]:
            h.append(f'<div class="decision"><h3>{rich(i["title"])} <span>| {rich(i["ctx"])}</span></h3>')
            for k in ("situation", "call", "tradeoff", "result"):
                if i.get(k):
                    h.append(f'<p><span class="dl">{DECISION_LABELS[k]}</span> {rich(i[k])}</p>')
            h.append("</div>")
    elif t == "skills":
        h += [f'<p class="skill"><b>{esc(i["k"])}:</b> {rich(i["v"])}</p>' for i in b["items"]]
    else:
        raise ValueError(f"Unknown block type {t}")
    h.append("</section>")
    return "\n".join(h)


DECISION_LABELS = {"situation": "Situation", "call": "My call", "tradeoff": "What it cost", "result": "Result"}


def header_html(cv, variant):
    # each item stays on one line, so a URL is never split for the text extractor
    # the separator travels with the item after it, so a line never ends on a bare "|"
    contact = " ".join(
        ("<br>" if c.get("br") else "") + '<span class="ci">' + ("| " if n and not c.get("br") else "") + (f'<a href="{esc(c["href"])}">{esc(c["text"])}</a>' if c.get("href") else esc(c["text"])) + "</span>"
        for n, c in enumerate(cv["contact"]))
    lede = f'{rich(cv["lede"]["main"])} <em>{rich(cv["lede"]["tail"])}</em>'
    return f"""<header class="hd hd-{variant}">
  <h1>{esc(cv["name"])}</h1>
  <p class="headline">{rich(cv["headline"])}</p>
  <p class="contact">{contact}</p>
</header>
<p class="lede">{lede}</p>"""


def font_faces(th):
    """Static font files from fonts/, inlined. Variable web fonts become Type3
    glyphs in Chrome PDFs, which some screening software cannot read."""
    out = []
    for fam in {th["display"], th["body"], th["label"]}:
        slug = fam.lower().replace(" ", "-")
        for f in sorted((ROOT / "fonts").glob(f"{slug}-latin-*-normal.woff2")):
            w = f.name.split("-latin-")[1].split("-")[0]
            b64 = base64.b64encode(f.read_bytes()).decode()
            out.append(f'@font-face{{font-family:"{fam}";font-weight:{w};font-style:normal;'
                       f'src:url(data:font/woff2;base64,{b64}) format("woff2");}}')
    return "\n".join(out)


EDITORIAL = """
h2 { font-family:var(--display); font-weight:600; font-size:12pt; text-transform:none; color:var(--ink);
  border-top:0.8pt solid var(--ink); padding-top:4pt; margin:11pt 0 5pt; }
.lede em { color:var(--soft); }
"""


def css(th, variant):
    up = "uppercase" if th.get("label_upper") else "none"
    return f"""
@page {{ size:A4; margin:12mm 15mm 11mm 15mm; }}
:root {{ --ink:{th["ink"]}; --text:{th["text"]}; --soft:{th["soft"]}; --line:{th["line"]};
  --accent:{th["accent"]}; --paper:{th["paper"]}; --panel:{th["panel"]}; --band:{th["band"]};
  --display:"{th["display"]}",Inter,sans-serif; --body:"{th["body"]}","Helvetica Neue",Arial,sans-serif;
  --label:"{th["label"]}",Inter,monospace; }}
* {{ box-sizing:border-box; }}
html {{ background:var(--paper); }}
body {{ margin:24px auto; max-width:794px; padding:34px 40px; background:#fff; color:var(--text);
  font-family:var(--body); font-size:8.9pt; line-height:1.42; -webkit-font-smoothing:antialiased; }}
/* letter-spacing stays 0 everywhere: spaced letters break text extraction */
h1 {{ font-family:var(--display); font-weight:500; font-size:27pt; line-height:1; margin:0; color:var(--ink); letter-spacing:0; }}
.headline {{ font-family:var(--label); font-size:8.2pt; color:var(--accent); margin:6pt 0 2pt; }}
.contact {{ color:var(--soft); font-size:8.5pt; margin:0; }}
.ci {{ white-space:nowrap; }}
.contact a {{ color:inherit; text-decoration:none; }}
.lede {{ font-family:var(--display); font-weight:400; font-size:14.5pt; line-height:1.24; color:var(--ink); margin:10pt 0 4pt; }}
.lede em {{ font-style:normal; color:var(--accent); }}
.hd {{ padding-bottom:8pt; border-bottom:0.8pt solid var(--line); }}
.hd-band {{ background:var(--band); color:#fff; padding:14pt 16pt 12pt; border:0; }}
.hd-band h1 {{ color:#fff; }} .hd-band .headline {{ color:#C9CFC4; }} .hd-band .contact {{ color:#DADDD6; }}
.hd-quiet h1 {{ font-size:21pt; font-weight:600; }}
.hd-quiet + .lede {{ font-size:11.5pt; }}
h2 {{ font-family:var(--label); font-weight:500; font-size:8pt; text-transform:{up}; letter-spacing:0;
  color:var(--accent); margin:10pt 0 4pt; }}
h3 {{ font-family:var(--display); font-weight:600; font-size:9.8pt; margin:0 0 1pt; color:var(--ink); }}
h3 span, .dates {{ font-weight:400; color:var(--soft); font-size:8.7pt; }}
p {{ margin:0 0 4pt; }}
strong, b {{ color:var(--ink); font-weight:600; }}
a {{ color:var(--accent); text-decoration:none; }}
.pitch {{ margin:0; padding:0 0 0 15pt; }}
.pitch li {{ margin:0 0 3.5pt; padding-left:1pt; }}
.pitch li::marker {{ font-family:var(--label); color:var(--accent); }}
.pitch strong {{ font-family:var(--display); }}
.proof {{ margin:0; padding-left:11pt; }}
.proof li {{ margin:0 0 2.5pt; }}
.proof .url {{ color:var(--soft); font-size:8.2pt; }}
.figures {{ border-top:0.8pt solid var(--ink); border-bottom:0.8pt solid var(--line); padding:5pt 0 4pt; font-size:8.9pt; margin:0; }}
.figures b {{ font-family:var(--display); font-size:10pt; }}
.fig {{ white-space:nowrap; }}
.figures .sep {{ color:var(--soft); }}
.case {{ margin:0 0 4.5pt; }}
.job {{ margin:0 0 5.5pt; break-inside:avoid; }}
.titles {{ font-weight:600; color:var(--ink); margin:1pt 0 2pt; }}
ul.b {{ margin:0; padding-left:11pt; }}
ul.b li {{ margin:0 0 1.6pt; }}
ul.b li::marker, .proof li::marker {{ color:var(--accent); }}
.skill {{ margin:0 0 2.5pt; }}
table.receipts {{ width:100%; border-collapse:collapse; font-size:8.5pt; margin:1pt 0 2pt; }}
.receipts th {{ text-align:left; font-weight:600; color:var(--soft); font-size:7.8pt; border-bottom:0.8pt solid var(--ink); padding:0 6pt 2pt 0; }}
.receipts td {{ vertical-align:top; border-bottom:0.5pt solid var(--line); padding:2.6pt 6pt 2.6pt 0; }}
.receipts td:first-child {{ color:var(--ink); font-weight:600; width:34%; }}
.receipts td.role {{ color:var(--accent); white-space:nowrap; width:11%; }}
.decision {{ margin:0 0 5pt; break-inside:avoid; }}
.decision p {{ margin:0 0 1.2pt; }}
.dl {{ font-weight:600; color:var(--accent); }}
.pagebreak {{ break-before:page; }}
.dense {{ font-size:8.3pt; line-height:1.34; }}
mark.todo {{ background:#FFE3EA; color:#B4234F; padding:0 2pt; }}
{EDITORIAL if th.get("h2_serif") else ""}
@media print {{
  html, body {{ background:#fff; }}
  body {{ margin:0; max-width:none; padding:0; }}
  * {{ -webkit-print-color-adjust:exact; print-color-adjust:exact; }}
}}
"""


def render_html(cv, th, variant):
    blocks, broke = [], False
    dense_from = cv.get("layout", {}).get("page_two_starts_at")
    for b in cv["blocks"]:
        if b.get("hidden"):
            continue
        if b["id"] == dense_from and not broke:
            blocks.append('<div class="pagebreak dense">')
            broke = True
        blocks.append(block_html(b))
    if broke:
        blocks.append("</div>")
    m = cv["meta"]
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>{esc(m["title"])}</title>
<meta name="author" content="{esc(cv["name"])}">
<meta name="description" content="{esc(m["description"])}">
<meta name="keywords" content="{esc(", ".join(m["keywords"]))}">
<style>{font_faces(th)}\n{css(th, variant)}</style></head>
<body>
{header_html(cv, variant)}
{chr(10).join(blocks)}
</body></html>"""


def strip_tags(s):
    s = re.sub(r'<a href="([^"]+)">(.*?)</a>', r"\2 (\1)", s)
    s = TODO.sub(r"[\1]", s)
    return html.unescape(re.sub(r"<[^>]+>", "", s))


def render_txt(cv):
    """Plain text from the content itself: paste-ready for application forms."""
    L = [cv["name"], strip_tags(cv["headline"]),
         " | ".join(c["text"] for c in cv["contact"]), "",
         strip_tags(cv["lede"]["main"] + " " + cv["lede"]["tail"]), ""]
    for b in cv["blocks"]:
        if b.get("hidden"):
            continue
        if b.get("title"):
            L += [b["title"].upper(), ""]
        t = b["type"]
        if t == "pitch":
            L += [f"{n}. {strip_tags(i['lead'])} {strip_tags(i['text'])}" for n, i in enumerate(b["items"], 1)]
        elif t == "proof":
            L += [f"- {i['name']}" + (f" ({i['href']})" if i.get("href") else "") + f": {strip_tags(i['text'])}"
                  for i in b["items"]]
        elif t == "figures":
            L += [f"- {strip_tags(i['v'])} {strip_tags(i['c'])}" for i in b["items"]]
        elif t == "list":
            L += [f"- {strip_tags(i)}" for i in b["items"]]
        elif t == "cases":
            for i in b["items"]:
                L += [f"{strip_tags(i['title'])} | {strip_tags(i['ctx'])}", strip_tags(i["text"]), ""]
        elif t == "text":
            L += [strip_tags(p) for p in b["paragraphs"]]
        elif t == "jobs":
            for j in b["items"]:
                L.append(f"{j['org']}" + (f" | {strip_tags(j['ctx'])}" if j.get("ctx") else "") + f" | {j['dates']}")
                L += [strip_tags(x) for x in j.get("titles", [])]
                L += [f"- {strip_tags(x)}" for x in j.get("bullets", [])]
                if j.get("text"):
                    L.append(strip_tags(j["text"]))
                L.append("")
        elif t == "receipts":
            L += [f"- {strip_tags(i['claim'])}. Receipt: {strip_tags(i['receipt'])}. My part: {strip_tags(i['role'])}"
                  for i in b["items"]]
        elif t == "decisions":
            for i in b["items"]:
                L.append(f"{strip_tags(i['title'])} | {strip_tags(i['ctx'])}")
                L += [f"{DECISION_LABELS[k]}: {strip_tags(i[k])}" for k in ("situation", "call", "tradeoff", "result") if i.get(k)]
                L.append("")
        elif t == "skills":
            L += [f"{i['k']}: {strip_tags(i['v'])}" for i in b["items"]]
        L.append("")
    return "\n".join(L).strip() + "\n"


def to_pdf(html_path, pdf_path):
    subprocess.run([CHROME, "--headless", "--disable-gpu", "--no-pdf-header-footer",
                    "--virtual-time-budget=8000", f"--print-to-pdf={pdf_path}",
                    f"file://{html_path}"], check=True, capture_output=True)


# ---------------------------------------------------------------- checks

SLOP = ["passionate", "results-driven", "leverage", "synergy", "seamless", "cutting-edge",
        "dynamic", "spearheaded", "proven track record", "thrive", "fast-paced", "innovative",
        "journey", "unlock", "empower", "robust", "delve", "game-changer", "world-class",
        "best-in-class", "transformative", "rockstar ninja", "go-getter", "detail-oriented",
        "team player", "hit the ground running", "—"]
FIGURE = re.compile(r"(?<![\w-])[€$]?\d[\d.,]*(?:[ ]?(?:M|B|k)\b)?[%+]?")


def norm(tok):
    return tok.replace(" ", "").rstrip(".,")


def check_figures(txt, facts):
    """Every figure on the CV must be in facts.json with a source. Years,
    month counts in dates and small counting words are allowed."""
    allowed = {norm(f["fig"]) for f in facts}
    unknown = []
    for m in FIGURE.finditer(txt):
        tok = norm(m.group(0)).rstrip(".")
        bare = tok.strip("€$+%")
        if not tok or re.fullmatch(r"(19|20)\d\d", bare) or re.fullmatch(r"\d", bare):
            continue
        if tok not in allowed:
            unknown.append(tok)
    return sorted(set(unknown))


def run_checks(cv, cdir, txt, pdf_path, variant):
    res = []  # (ok, name, detail)
    # 1. open items
    todos = TODO.findall(json.dumps(cv))
    res.append((not todos, "No open items", "; ".join(todos) if todos else "none"))
    # 2. slop words
    low = txt.lower()
    for proper in cv.get("slop_allow", []):
        low = low.replace(proper.lower(), "")
    hits = [w for w in SLOP if w in low]
    res.append((not hits, "No AI-slop words or em dashes", ", ".join(hits) or "none"))
    # 3. figures traced to sources
    facts_file = cdir / "facts.json"
    facts = json.loads(facts_file.read_text()) if facts_file.exists() else []
    fig_txt = re.sub(r"\(https?://[^)]+\)", "", txt)
    for c in cv["contact"]:
        fig_txt = fig_txt.replace(c["text"], "")
    unknown = check_figures(fig_txt, facts)
    res.append((not unknown, "Every figure has a source in facts.json",
                "untraced: " + ", ".join(unknown) if unknown else f"{len(facts)} facts on file"))
    # 4. keywords from the job ad
    kw = cv.get("target", {}).get("keywords", {})
    for level in ("must", "nice"):
        words = kw.get(level, [])
        if words:
            miss = [w for w in words if w.lower() not in low]
            res.append((not miss if level == "must" else True,
                        f"Job-ad keywords ({level})",
                        f"{len(words) - len(miss)}/{len(words)} present" + (f"; missing: {', '.join(miss)}" if miss else "")))
    # 5-8. PDF checks (need PyMuPDF)
    try:
        import pymupdf
    except ImportError:
        res.append((False, "PDF checks", "PyMuPDF not installed: pip install pymupdf"))
        return res
    doc = pymupdf.open(pdf_path)
    want = cv.get("layout", {}).get("pages", 2)
    res.append((doc.page_count == want, f"Exactly {want} pages", f"{doc.page_count} pages"))
    last = doc[-1]
    bottom = max((b[3] for b in last.get_text("blocks")), default=0) / last.rect.height
    fill = cv.get("layout", {}).get("min_fill", 0.55)
    res.append((bottom > fill, "Last page is well filled", f"content ends at {bottom:.0%} of the page"))
    ext = doc[0].get_text()
    first = [l.strip() for l in ext.splitlines() if l.strip()][:5]
    order_ok = first[:1] == [cv["name"]] and any("@" in l for l in first)
    res.append((order_ok, "Extracted text starts name, headline, contact", " / ".join(first)))
    spaced = re.findall(r"\b(?:[A-Z] ){4,}[A-Z]\b", "".join(p.get_text() for p in doc))
    res.append((not spaced, "No letter-spaced words in extracted text", ", ".join(spaced[:3]) or "none"))
    fonts = {f[3].split("+")[-1] for p in doc for f in p.get_fonts()}
    th_fonts = [cv["_theme"]["display"].replace(" ", ""), cv["_theme"]["body"].replace(" ", "")]
    missing = [f for f in th_fonts if not any(f.lower() in x.lower().replace("-", "") for x in fonts)]
    res.append((not missing, "Theme fonts embedded (no silent fallback)",
                ", ".join(sorted(fonts)) if not missing else f"missing {missing}; got {sorted(fonts)}"))
    links = sorted({l["uri"] for p in doc for l in p.get_links() if l.get("uri")})
    dead = [u for u in links if u.startswith("http") and link_status(u) in (0, 404)]
    res.append((not dead, "Every link resolves", f"dead: {', '.join(dead)}" if dead else f"{len(links)} links ok"))
    return res


def link_status(url):
    """HTTP status via curl (python's own SSL certificates are often missing on macOS).
    404 is dead. 0 means the check could not run, which also fails: unknown is not ok.
    LinkedIn answers bots with 999, which counts as alive."""
    r = subprocess.run(["curl", "-s", "-o", "/dev/null", "-w", "%{http_code}", "-L", "--max-time", "10",
                        "-A", "Mozilla/5.0 cv-link-check", url], capture_output=True, text=True)
    return int(r.stdout or 0)


# ---------------------------------------------------------------- main

def next_dir(role, label):
    base = ROOT / "out" / role
    base.mkdir(parents=True, exist_ok=True)
    n = 1 + max([int(m.group(1)) for p in base.iterdir() if (m := re.match(r"v(\d+)_", p.name))] or [0])
    d = base / (f"v{n}_{dt.date.today()}" + (f"_{label}" if label else ""))
    d.mkdir()
    return d


def build_one(cv, cdir, th, variant, outdir):
    cv["_theme"] = th
    (outdir / "cv.html").write_text(render_html(cv, th, variant))
    txt = render_txt(cv)
    (outdir / "cv.txt").write_text(txt)
    to_pdf(outdir / "cv.html", outdir / "cv.pdf")
    res = run_checks(cv, cdir, txt, outdir / "cv.pdf", variant)
    ok = all(r[0] for r in res)
    lines = [f"# Checks: {outdir.parent.name}/{outdir.name} ({variant})", "",
             f"**{'SEND-READY' if ok else 'NOT SEND-READY'}**", ""]
    lines += [f"- {'PASS' if r[0] else 'FAIL'}  {r[1]}: {r[2]}" for r in res]
    (outdir / "checks.md").write_text("\n".join(lines) + "\n")
    return ok, res


def snapshot(pdf, png):
    import pymupdf
    pymupdf.open(pdf)[0].get_pixmap(dpi=110).save(png)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("role", nargs="?")
    ap.add_argument("--variant", default=None, help=f"{', '.join(VARIANTS)} or all")
    ap.add_argument("--label", default="")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    if a.list or not a.role:
        cdir = content_dir()
        print("content:", cdir.relative_to(ROOT))
        print("roles: master", *[p.stem for p in sorted((cdir / "roles").glob("*.json"))])
        return
    cv, cdir = load_role(a.role)
    name = cv.get("theme", "default")
    # employer themes live with the private content, so a public repo shows no applications
    th_file = next(p for p in [cdir / "themes" / f"{name}.json", ROOT / "themes" / f"{name}.json"] if p.exists())
    th = json.loads(th_file.read_text())
    variants = VARIANTS if a.variant == "all" else [a.variant or cv.get("layout", {}).get("header", "slide")]
    outdir = next_dir(a.role, a.label or ("variants" if len(variants) > 1 else ""))
    for v in variants:
        d = outdir / v if len(variants) > 1 else outdir
        d.mkdir(exist_ok=True)
        ok, res = build_one(json.loads(json.dumps(cv)), cdir, th, v, d)
        if len(variants) > 1:
            snapshot(d / "cv.pdf", outdir / f"{v}.png")
        print(f"\n{d.relative_to(ROOT)}  {'SEND-READY' if ok else 'NOT SEND-READY'}")
        for r in res:
            print(f"  {'PASS' if r[0] else 'FAIL'}  {r[1]}: {r[2]}")


if __name__ == "__main__":
    main()
