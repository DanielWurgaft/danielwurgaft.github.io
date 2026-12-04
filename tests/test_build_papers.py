import io
import tarfile

import pytest
from PIL import Image

import build_papers as bp


# --- figure 1 discovery in LaTeX source ---------------------------------------

def test_finds_first_includegraphics_inside_a_figure_env():
    tex = {
        "main.tex": r"""
\documentclass{article}
\begin{document}
\includegraphics{logo}  % not in a figure, ignore
\begin{figure*}[t]
  \centering
  \includegraphics[width=\linewidth]{figs/fig1.pdf}
  \caption{Overview}
\end{figure*}
\begin{figure}\includegraphics{figs/fig2}\end{figure}
\end{document}
"""
    }
    assert bp.find_figure1(tex) == "figs/fig1.pdf"


def test_follows_input_into_section_files_and_skips_comments():
    tex = {
        "paper.tex": r"\documentclass{article}\begin{document}\input{sections/intro}\end{document}",
        "sections/intro.tex": "% \\begin{figure}\\includegraphics{old}\\end{figure}\n"
                              "\\begin{figure}\\includegraphics{new.png}\\end{figure}",
    }
    assert bp.find_figure1(tex) == "new.png"


def test_no_figure_returns_none():
    assert bp.find_figure1({"a.tex": r"\documentclass{article} hello"}) is None


def test_resolve_graphic_tries_extensions_and_graphicspath():
    files = {"figures/overview.pdf", "main.tex"}
    tex = {"main.tex": r"\graphicspath{{figures/}}"}
    assert bp.resolve_graphic("overview", files, tex) == "figures/overview.pdf"


def test_extract_figure1_from_tarball(tmp_path):
    buf = io.BytesIO()
    png = io.BytesIO()
    Image.new("RGB", (1200, 600), "red").save(png, "PNG")
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, data in {
            "main.tex": rb"\documentclass{article}\begin{figure}\includegraphics{f1}\end{figure}",
            "f1.png": png.getvalue(),
        }.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    out = tmp_path / "x.webp"
    bp.extract_figure1(buf.getvalue(), out)
    img = Image.open(out)
    assert img.width == bp.THUMB_WIDTH and img.height == bp.THUMB_WIDTH // 2


# --- formatting ----------------------------------------------------------------

def test_dedupe_keeps_the_more_specific_date_not_the_larger_string():
    """Semantic Scholar dates conference versions by year only: "2026" must not beat "2025-11-03"."""
    base = {"title": "Priors in time", "venue": "preprint", "year": 2025}
    papers = [{**base, "id": "a", "arxiv": None, "date": "2026"},
              {**base, "id": "b", "arxiv": "2511.01836", "date": "2025-11-03"}]
    assert bp.dedupe(papers)[0]["date"] == "2025-11-03"


def test_arxiv_month_is_the_v1_submission_month_from_the_id():
    assert bp.arxiv_month("2511.01836") == "2025-11"
    assert bp.arxiv_month("2306.09479") == "2023-06"
    with pytest.raises(AssertionError):
        bp.arxiv_month("cs/0601001")


def test_short_venue():
    assert bp.short_venue("Neural Information Processing Systems") == "NeurIPS"
    assert bp.short_venue("arXiv.org") == "preprint"
    assert bp.short_venue("") == "preprint"
    assert bp.short_venue("Some Workshop") == "Some Workshop"


def test_format_authors_bolds_me_and_elides_lists_of_15_or_more():
    names = [f"A{i}" for i in range(14)]
    names[6] = "Daniel Wurgaft"
    out = bp.format_authors(names + ["Noah D. Goodman"])
    assert out == "A0, A1, A2, …, <b>Daniel Wurgaft</b>, …, Noah D. Goodman"
    assert bp.format_authors(names) == ", ".join(
        f"<b>{n}</b>" if n == "Daniel Wurgaft" else n for n in names)


def test_format_authors_marks_equal_contribution():
    names = ["A", "Daniel Wurgaft", "C"]
    assert bp.format_authors(names, equal=[0, 1]) == "A*, <b>Daniel Wurgaft*</b>, C"


def test_full_names_expands_only_listed_names():
    names = {"E. Lubana": "Ekdeep Singh Lubana"}
    assert bp.full_names(["E. Lubana", "Daniel Wurgaft", "C. Park"], names) == \
        ["Ekdeep Singh Lubana", "Daniel Wurgaft", "C. Park"]


def test_full_list_is_everything_minus_exclude():
    papers = [{"id": "1"}, {"id": "2"}, {"id": "3"}]
    assert [p["id"] for p in bp.full_list(papers, {"exclude": ["2"]})] == ["1", "3"]


def test_thumbnail_failure_is_not_fatal(tmp_path, monkeypatch):
    monkeypatch.setattr(bp, "arxiv_source", lambda _: b"not a tarball")
    p = {"id": "9", "arxiv": "9", "title": "Broken"}
    assert bp.thumbnail(p, tmp_path / "img", tmp_path / "index.html") is None


def test_pick_is_exactly_the_given_ids_in_order():
    papers = [{"id": "1"}, {"id": "2"}, {"id": "3"}]
    assert [p["id"] for p in bp.pick(papers, ["3", "1"])] == ["3", "1"]


def test_check_config_rejects_a_paper_listed_twice():
    bp.check_config({"selected": ["1", "2"], "lists": [{"name": "A", "papers": ["1", "2"]}]})
    with pytest.raises(AssertionError, match="A"):
        bp.check_config({"selected": ["1"], "lists": [{"name": "A", "papers": ["2", "2"]}]})
    with pytest.raises(AssertionError, match="selected"):
        bp.check_config({"selected": ["1", "1"], "lists": []})


def test_topics_collects_every_list_a_paper_is_on():
    a, b = {"name": "A", "papers": ["1", "2"]}, {"name": "B", "papers": ["2"]}
    assert bp.topics({"lists": [a, b]}) == {"1": [a], "2": [a, b]}


PAPER = {"id": "1", "arxiv": None, "doi": None, "s2": "x", "title": "T", "venue": "COLM",
         "year": 2026, "date": "2025-06-22", "authors": ["Daniel Wurgaft"]}
LISTS = [{"name": "In-context learning"}, {"name": "Scaling & automating cognitive science"}]


def test_selected_is_a_cover_with_a_title_tooltip():
    card = bp.render_selected(PAPER, "img/papers/1.webp")
    assert '<img src="img/papers/1.webp"' in card and 'aria-label="T"' in card
    assert '<span class="tip">T <span>COLM 2026</span></span>' in card
    assert "<img" not in bp.render_selected(PAPER, None)


def test_list_stacks_at_most_five_covers():
    card = bp.render_list(LISTS[0], [f"{k}.webp" for k in range(6)])
    assert card.count("<img") == 5 and "--i: 4" in card and "--i: 5" not in card
    assert '<span class="stack" style="--n: 5">' in card
    assert '<span class="stack" style="--n: 2">' in bp.render_list(LISTS[0], ["0.webp", "1.webp"])
    assert 'data-topic="in-context-learning"' in card


def test_entry_is_dated_and_tagged_with_its_lists():
    e = bp.render_entry(PAPER, None, LISTS)
    assert '<span class="date">Jun</span>' in e
    assert 'data-topics="in-context-learning scaling-automating-cognitive-science"' in e
    assert '<span class="date"></span>' in bp.render_entry({**PAPER, "date": "2025"}, None, [])


def test_diary_groups_entries_into_one_block_per_year_keeping_order():
    out = bp.render_diary([("2026", "<li>a</li>"), ("2026", "<li>b</li>"), ("2025", "<li>c</li>")])
    assert out.count('<div class="year">') == 2
    assert out.index("<h3>2026</h3>") < out.index("<li>a</li>") < out.index("<li>b</li>") \
        < out.index("<h3>2025</h3>") < out.index("<li>c</li>")


def test_render_replaces_only_between_markers():
    page = "top\n<!-- all:start -->\nold\n<!-- all:end -->\nbottom"
    out = bp.splice(page, "all", "NEW")
    assert out == "top\n<!-- all:start -->\nNEW\n<!-- all:end -->\nbottom"


# --- integration -----------------------------------------------------------------

@pytest.mark.network
def test_build_end_to_end(tmp_path):
    """Real Semantic Scholar + arXiv: builds the page with the ICL paper and its figure 1."""
    page = tmp_path / "index.html"
    markers = ["selected", "lists", "chips", "diary"]
    page.write_text("".join(f"<!-- {m}:start -->\n<!-- {m}:end -->\n" for m in markers))
    cfg = {"author_id": "2387864918", "selected": ["2506.17859"],
           "lists": [{"name": "ICL", "papers": ["2506.17859"]}],
           "exclude": [], "overrides": {}}
    bp.build(cfg, page, tmp_path / "img")
    html = page.read_text()
    assert "In-Context Learning Strategies Emerge Rationally" in html
    assert "NeurIPS" in html
    assert (tmp_path / "img" / "2506.17859.webp").exists()
    assert (tmp_path / "img" / "2505.23931.webp").exists()  # the diary gets covers too
    diary = html.split("<!-- diary:start -->")[1]
    assert "Scaling up the think-aloud method" in diary and 'data-topics="icl"' in diary
    assert "<h3>2025</h3>" in diary
    assert 'data-topic="icl"' in html.split("<!-- chips:start -->")[1]
