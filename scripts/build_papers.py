"""Rebuild the papers section of index.html from Semantic Scholar + arXiv.

Spliced between <!-- name:start/end --> markers:
  selected  — papers.yaml `selected`, in order, as figure-1 covers with a title tooltip
  lists     — one card per papers.yaml `lists` entry: a fanned stack of its covers
  chips     — a filter button per list for the diary
  diary     — every paper on the Semantic Scholar profile, minus `exclude`, dated
              by publication, grouped by year and tagged with the lists it is on

Figure 1 is pulled from the arXiv LaTeX source (first \\includegraphics inside a
figure env) and cached in img/papers/<id>.webp, so each paper is fetched once.

    uv run python scripts/build_papers.py
"""
import gzip
import html
import io
import os
import re
import tarfile
import time
from pathlib import Path, PurePosixPath

import pymupdf
import requests
import yaml
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
ME = "Wurgaft"
THUMB_WIDTH = 480
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
HEADERS = {"User-Agent": "academic-site-builder/0.1"}
VENUES = {
    "Neural Information Processing Systems": "NeurIPS",
    "International Conference on Learning Representations": "ICLR",
    "International Conference on Machine Learning": "ICML",
    "Cognitive Science Society": "CogSci",
    "Trans. Mach. Learn. Res.": "TMLR",
    "Conference on Language Modeling": "COLM",
    "Empirical Methods in Natural Language Processing": "EMNLP",
    "Association for Computational Linguistics": "ACL",
}


# --- Semantic Scholar ----------------------------------------------------------

def get(url, **params):
    for wait in [0, 5, 15, 30, 60]:  # Semantic Scholar rate-limits anonymous clients
        time.sleep(wait)
        r = requests.get(url, params=params, headers=HEADERS, timeout=60)
        if r.status_code != 429:
            break
    r.raise_for_status()
    return r


def fetch_papers(author_id):
    data = get(
        f"https://api.semanticscholar.org/graph/v1/author/{author_id}/papers",
        fields="title,year,venue,externalIds,authors,publicationDate",
        limit=500,
    ).json()["data"]
    papers = [
        {
            "id": p["externalIds"].get("ArXiv") or p["paperId"],
            "arxiv": p["externalIds"].get("ArXiv"),
            "doi": p["externalIds"].get("DOI"),
            "s2": p["paperId"],
            "title": p["title"],
            "venue": short_venue(p["venue"]),
            "year": p["year"],
            "date": p["publicationDate"] or str(p["year"] or ""),
            "authors": [a["name"] for a in p["authors"]],
        }
        for p in data
    ]
    papers = dedupe(papers)
    for p in papers:
        if p["arxiv"]:
            p["date"] = arxiv_month(p["arxiv"])
    return sorted(papers, key=lambda p: p["date"], reverse=True)


def dedupe(papers):
    """Merge entries with the same title (e.g. an arXiv version and a conference version)."""
    by_title = {}
    for p in papers:
        k = re.sub(r"\W", "", p["title"].lower())
        if k not in by_title:
            by_title[k] = p
            continue
        q = by_title[k]
        q["arxiv"] = q["arxiv"] or p["arxiv"]
        q["id"] = q["arxiv"] or q["id"]
        if q["venue"] == "preprint":
            q["venue"], q["year"] = p["venue"], p["year"]
        if len(p["date"]) > len(q["date"]):  # a full date beats a bare year
            q["date"] = p["date"]
    return list(by_title.values())


def arxiv_month(arxiv_id):
    """'YYYY-MM' of the v1 submission, read off a new-style arXiv id (YYMM.NNNNN)."""
    assert re.fullmatch(r"\d{4}\.\d{4,5}", arxiv_id), f"not a new-style arXiv id: {arxiv_id}"
    return f"20{arxiv_id[:2]}-{arxiv_id[2:4]}"


def short_venue(venue):
    if venue in ("", "arXiv.org"):
        return "preprint"
    return next((v for k, v in VENUES.items() if k in venue), venue)


def full_names(authors, names):
    """Replace initialled names (e.g. "E. Lubana") with the full names in papers.yaml `names`."""
    return [names.get(a, a) for a in authors]


def pick(papers, ids):
    """The papers with these ids, in this order."""
    by_id = {p["id"]: p for p in papers}
    return [by_id[i] for i in ids]


def check_config(cfg):
    """Asserts that no paper appears twice in `selected` or in any one list."""
    for name, ids in [("selected", cfg["selected"]), *((l["name"], l["papers"]) for l in cfg["lists"])]:
        assert len(set(ids)) == len(ids), f"{name}: a paper is listed twice"


def topics(cfg):
    """paper id -> every list (config dict) it is on."""
    out = {}
    for lst in cfg["lists"]:
        for i in lst["papers"]:
            out.setdefault(i, []).append(lst)
    return out


def full_list(papers, cfg):
    return [p for p in papers if p["id"] not in cfg["exclude"]]


# --- figure 1 ------------------------------------------------------------------

def strip_comments(s):
    return re.sub(r"(?<!\\)%.*", "", s)


def expand(name, tex, seen=()):
    body = strip_comments(tex[name])
    def sub(m):
        child = m.group(1).strip()
        child = child if child.endswith(".tex") else child + ".tex"
        return expand(child, tex, seen + (name,)) if child in tex and child not in seen else ""
    return re.sub(r"\\(?:input|include)\{([^}]+)\}", sub, body)


def find_figure1(tex):
    mains = [n for n, s in tex.items() if r"\documentclass" in strip_comments(s)]
    mains.sort(key=lambda n: r"\begin{document}" not in tex[n])
    for main in mains:
        body = expand(main, tex)
        for fig in re.finditer(r"\\begin\{figure\*?\}(.*?)\\end\{figure\*?\}", body, re.S):
            g = re.search(r"\\includegraphics\s*(?:\[[^\]]*\])?\s*\{([^}]+)\}", fig.group(1))
            if g:
                return g.group(1).strip()
    return None


def resolve_graphic(name, files, tex):
    dirs = [""] + [d for s in tex.values() for gp in re.findall(r"\\graphicspath\{((?:\{[^}]*\})+)\}", s)
                   for d in re.findall(r"\{([^}]*)\}", gp)]
    for d in dirs:
        for ext in ["", ".pdf", ".png", ".jpg", ".jpeg"]:
            path = str(PurePosixPath(d) / (name + ext)).removeprefix("./")
            if path in files:
                return path
    return None


def to_image(name, data):
    if name.lower().endswith(".pdf"):
        page = pymupdf.open(stream=data, filetype="pdf")[0]
        pix = page.get_pixmap(dpi=round(2 * THUMB_WIDTH * 72 / page.rect.width))  # render at 2x thumb width
        return Image.open(io.BytesIO(pix.tobytes("png")))
    return Image.open(io.BytesIO(data))


def extract_figure1(source, out):
    """`source` is the raw arXiv e-print (a .tar.gz of the LaTeX project)."""
    with tarfile.open(fileobj=io.BytesIO(source), mode="r:*") as tar:
        members = {m.name.removeprefix("./"): m for m in tar.getmembers() if m.isfile()}
        tex = {n: tar.extractfile(m).read().decode("utf-8", "replace")
               for n, m in members.items() if n.endswith(".tex")}
        name = find_figure1(tex)
        assert name, "no \\includegraphics inside a figure environment"
        path = resolve_graphic(name, set(members), tex)
        assert path, f"figure 1 '{name}' not found in source"
        img = to_image(path, tar.extractfile(members[path]).read())
    img = img.convert("RGBA")
    flat = Image.new("RGB", img.size, "white")
    flat.paste(img, mask=img)
    flat = flat.resize((THUMB_WIDTH, round(THUMB_WIDTH * img.height / img.width)), Image.LANCZOS)
    out.parent.mkdir(parents=True, exist_ok=True)
    flat.save(out, "WEBP", quality=85)


def arxiv_source(arxiv_id):
    time.sleep(3)  # arXiv asks for <1 request / 3s
    data = get(f"https://arxiv.org/e-print/{arxiv_id}").content
    if data[:2] == b"\x1f\x8b" and not tarfile.is_tarfile(io.BytesIO(data)):
        data = gzip.decompress(data)  # tar wrapped in gzip is handled by tarfile; this is the bare-gzip case
    return data


# --- rendering -----------------------------------------------------------------

def format_authors(names, equal=()):
    me = next((i for i, n in enumerate(names) if ME in n), None)
    shown = sorted({i for i in [0, 1, 2, me, len(names) - 1] if i is not None and i < len(names)})
    if len(names) < 15:
        shown = range(len(names))
    parts, prev = [], -1
    for i in shown:
        if i > prev + 1:
            parts.append("…")
        name = html.escape(names[i]) + ("*" if i in equal else "")
        parts.append(f"<b>{name}</b>" if i == me else name)
        prev = i
    return ", ".join(parts)


def url_of(p):
    return p.get("url") or (f"https://arxiv.org/abs/{p['arxiv']}" if p["arxiv"]
                            else f"https://doi.org/{p['doi']}" if p["doi"]
                            else f"https://www.semanticscholar.org/paper/{p['s2']}")


def slug(name):
    return re.sub(r"\W+", "-", name.lower()).strip("-")


def render_selected(p, thumb):
    """One selected paper: its figure-1 cover, with title and venue in a hover tooltip."""
    title = html.escape(p["title"])
    img = f'<img src="{thumb}" alt="" loading="lazy">' if thumb else ""
    return f"""<li class="selected">
  <a class="cover" href="{url_of(p)}" aria-label="{title}">{img}</a>
  <span class="tip">{title} <span>{html.escape(p["venue"])} {p["year"] or ""}</span></span>
</li>"""


def render_list(lst, thumbs):
    """A list card: its first five covers fanned out, then its name. Clicking filters the diary."""
    imgs = [f'<img src="{t}" alt="" loading="lazy">' if t else "" for t in thumbs[:5]]
    covers = "".join(f'<span style="--i: {k}">{img}</span>' for k, img in enumerate(imgs))
    return f"""<button type="button" class="list" data-topic="{slug(lst["name"])}">
  <span class="stack" style="--n: {len(imgs)}">{covers}</span>
  <span class="name">{html.escape(lst["name"])}</span>
</button>"""


def render_entry(p, thumb, lists):
    """One diary entry: publication month, small cover and credits, tagged with the lists it is on."""
    url = url_of(p)
    d = p["date"].split("-")
    month = MONTHS[int(d[1]) - 1] if len(d) > 1 else ""
    mini = f'<img src="{thumb}" alt="" loading="lazy">' if thumb else ""
    venue = f'{p["venue"]} {p["year"] or ""}'.strip() + (f' · {p["note"]}' if "note" in p else "")
    return f"""<li class="entry" data-topics="{" ".join(slug(s["name"]) for s in lists)}">
  <span class="date">{month}</span>
  <a class="mini" href="{url}" tabindex="-1" aria-hidden="true">{mini}</a>
  <span class="credits"><a class="title" href="{url}">{html.escape(p["title"])}</a>
  <span class="authors">{format_authors(p["authors"], p.get("equal", ()))}</span>
  <span class="venue">{html.escape(venue)}</span></span>
</li>"""


def render_diary(entries):
    """`entries` is [(year, entry html)] newest first; one block per year."""
    years = {}
    for year, e in entries:
        years.setdefault(year, []).append(e)
    return "\n".join(f'<div class="year"><h3>{y}</h3>\n<ol>\n{chr(10).join(es)}\n</ol></div>'
                     for y, es in years.items())


def render_chips(cfg):
    chips = [f'<button type="button" data-topic="{slug(s["name"])}">'
             f'{html.escape(s["name"])}</button>' for s in cfg["lists"]]
    return "\n".join(['<button type="button" data-topic="" aria-pressed="true">All</button>', *chips])


def splice(page, name, inner):
    start, end = f"<!-- {name}:start -->", f"<!-- {name}:end -->"
    return re.sub(f"{start}.*?{end}", lambda _: f"{start}\n{inner}\n{end}", page, flags=re.S)


def thumbnail(p, img_dir, page_path):
    """Relative path to the paper's figure-1 image, or None. A paper whose figure
    can't be extracted gets no thumbnail rather than failing the whole build."""
    fig = p.get("figure")
    if fig is None and p["arxiv"]:
        out = img_dir / f"{p['id']}.webp"
        if not out.exists():
            print(f"figure 1 ← arXiv {p['arxiv']}  {p['title'][:60]}")
            try:
                extract_figure1(arxiv_source(p["arxiv"]), out)
            except Exception as e:
                print(f"  ! no thumbnail: {e}")
                return None
        fig = os.path.relpath(out, page_path.parent)
    return None if fig in (None, "none") else fig


def build(cfg, page_path, img_dir):
    papers = fetch_papers(cfg["author_id"])
    for p in papers:
        p["authors"] = full_names(p["authors"], cfg.get("names", {}))
        p.update(cfg["overrides"].get(p["id"], {}))
    thumb = lambda p: thumbnail(p, img_dir, page_path)
    selected = [render_selected(p, thumb(p)) for p in pick(papers, cfg["selected"])]
    lists = [render_list(lst, [thumb(p) for p in pick(papers, lst["papers"])]) for lst in cfg["lists"]]
    tags = topics(cfg)
    everything = full_list(papers, cfg)
    diary = [(p["date"][:4], render_entry(p, thumb(p), tags.get(p["id"], []))) for p in everything]
    page = page_path.read_text()
    for name, inner in [("selected", "\n".join(selected)),
                        ("lists", "\n".join(lists)), ("chips", render_chips(cfg)), ("diary", render_diary(diary))]:
        page = splice(page, name, inner)
    page_path.write_text(page)
    print(f"wrote {len(selected)} selected, {len(lists)} lists, {len(diary)} diary entries to {page_path}")


if __name__ == "__main__":
    cfg = yaml.safe_load((ROOT / "papers.yaml").read_text())
    check_config(cfg)
    build(cfg, ROOT / "index.html", ROOT / "img" / "papers")
