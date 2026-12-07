"""Publication-grade 1920 Yale title parity, heading hygiene, and legacy anchor tests."""

from __future__ import annotations

import json
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DOCSRC = REPO_ROOT / "docsrc"
DOC_BOOK = DOCSRC / "dynamic_symmetry"
STRUCTURE_MAP = REPO_ROOT / "resources" / "dynamic_symmetry" / "structure_map.json"

# Verbatim headings from Jay Hambidge, *Dynamic Symmetry: The Greek Vase*
# (New Haven: Yale University Press, 1920; Contents folio 0022 & chapter openers).
EXPECTED_1920_TITLES: dict[str, str] = {
    "frontmatter": "Front Matter",
    "foreword": "Foreword",
    "ch_01": "Chapter One: The Basis of Design in Nature",
    "ch_02": "Chapter Two: The Root Rectangles",
    "ch_03": "Chapter Three: The Leaf",
    "ch_04": "Chapter Four: Root Rectangles and Some Vase Forms",
    "ch_05": "Chapter Five: Plato's Most Beautiful Shape",
    "ch_06": (
        "Chapter Six: A Brygos Kantharos and Other Pottery Examples of Similar Rectangle Shapes"
    ),
    "ch_07": "Chapter Seven: A Hydria, a Stamnos, a Pyxis and Other Vase Forms",
    "ch_08": "Chapter Eight: Further Analyses of Vase Forms",
    "ch_09": "Chapter Nine: Skyphoi",
    "ch_10": "Chapter Ten: Kylikes",
    "ch_11": "Chapter Eleven: Vase Analyses, Continued",
    "ch_12": "Chapter Twelve: Static Symmetry",
    "notes": "Appendix: Notes",
    "backmatter": "Colophon",
}

RETIRED_STUB_DIRS = (
    "static_and_dynamic",
    "plant_phyllotaxis",
    "whirling_squares",
    "root_rectangles",
)

_FORBIDDEN_H1_RE = re.compile(
    r":math:"
    r"|\(pp?\.\s*[IVXLCDM0-9–\-]+\)"
    r"|\(\d{4}\s*/\s*\d{4}"
    r"|\bQuadrance\b"
    r"|^(?:AI\s+SUMMARY|TRANSLATION\s+NOTES|CHAPTER\s+(?:ONE|TWO|THREE|FOUR|FIVE|SIX|SEVEN|EIGHT|NINE|TEN|ELEVEN|TWELVE))\b"
)

_UNDERLINE_CHARS = set("=-~^\"'`+#*")


def _extract_meta_and_h1(rst_path: Path) -> tuple[dict[str, str], str]:
    """Return ``(frontmatter_dict, top_h1_title)`` from an RST document."""
    lines = rst_path.read_text(encoding="utf-8").splitlines()
    meta: dict[str, str] = {}
    for ln in lines[:40]:
        s = ln.strip()
        if not s:
            if meta:
                break
            continue
        m = re.match(r"^:([a-zA-Z0-9_-]+):\s*(.*)$", s)
        if m:
            meta[m.group(1)] = m.group(2).strip()
        elif meta:
            break

    h1 = ""
    for i in range(len(lines) - 1):
        s = lines[i].strip()
        nxt = lines[i + 1].strip()
        if s and not s.startswith((":", "..")) and nxt and len(nxt) >= 3 and set(nxt) == {"="}:
            h1 = s
            break
    return meta, h1


def _is_all_caps(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    return len(letters) >= 12 and all(c.isupper() for c in letters)


def test_book_root_and_summary_title_parity() -> None:
    """Book Root and Book Summary match the 1920 Yale University Press title page verbatim."""
    root_meta, root_h1 = _extract_meta_and_h1(DOC_BOOK / "index.rst")
    assert root_h1 == "Dynamic Symmetry: The Greek Vase"
    assert root_meta.get("title") == root_h1
    assert root_meta.get("book_title") == root_h1
    assert root_meta.get("book_subtitle") == "Yale University Press (1920)"
    assert root_meta.get("breadcrumb_title") == root_h1
    assert ".. collection::" in (DOC_BOOK / "index.rst").read_text(encoding="utf-8")

    sum_meta, sum_h1 = _extract_meta_and_h1(DOC_BOOK / "summary.rst")
    assert sum_h1 == "Dynamic Symmetry: The Greek Vase — Book Summary"
    assert sum_meta.get("title") == sum_h1
    assert not _is_all_caps(sum_h1)


def test_all_16_units_exact_1920_title_parity_and_retired_stubs() -> None:
    """Every unit index, summary, and notes track matches the 1920 Yale headings verbatim."""
    for stub in RETIRED_STUB_DIRS:
        assert not (DOC_BOOK / stub).exists(), f"Legacy stub directory still exists: {stub}"

    smap = json.loads(STRUCTURE_MAP.read_text(encoding="utf-8"))
    smap_titles = {u["slug"]: u["title"] for u in smap["units"]}
    section_titles = {s["slug"]: s["title"] for s in smap["sections"]}
    assert smap_titles == EXPECTED_1920_TITLES
    assert section_titles == EXPECTED_1920_TITLES

    for slug, expected_title in EXPECTED_1920_TITLES.items():
        unit_dir = DOC_BOOK / slug

        en_meta, en_h1 = _extract_meta_and_h1(unit_dir / "index.rst")
        assert en_h1 == expected_title, f"{slug}/index.rst H1={en_h1!r}"
        assert en_meta.get("title") == expected_title
        assert en_meta.get("breadcrumb_title") == expected_title
        assert en_meta.get("nav_title")
        assert en_meta.get("excerpt")
        assert not _FORBIDDEN_H1_RE.search(en_h1)
        assert not _is_all_caps(en_h1)

        sum_meta, sum_h1 = _extract_meta_and_h1(unit_dir / "summary.rst")
        expected_sum = f"{expected_title} — Summary"
        assert sum_h1 == expected_sum, f"{slug}/summary.rst H1={sum_h1!r}"
        assert sum_meta.get("title") == expected_sum
        assert not _FORBIDDEN_H1_RE.search(sum_h1)
        assert not _is_all_caps(sum_h1)

        not_meta, not_h1 = _extract_meta_and_h1(unit_dir / "notes.rst")
        expected_not = f"{expected_title} — Notes & Concordance"
        assert not_h1 == expected_not, f"{slug}/notes.rst H1={not_h1!r}"
        assert not_meta.get("title") == expected_not
        assert not _FORBIDDEN_H1_RE.search(not_h1)
        assert not _is_all_caps(not_h1)

    # Confirm legacy Sphinx cross-reference labels remain preserved on canonical chapters
    expected_anchors = {
        "foreword/index.rst": (".. _static-and-dynamic-en:", ".. _hambidge-foreword:"),
        "foreword/summary.rst": (".. _static-and-dynamic-summary:",),
        "foreword/notes.rst": (".. _static-and-dynamic-notes:",),
        "ch_01/index.rst": (".. _plant-phyllotaxis-en:", ".. _hambidge-plant:"),
        "ch_01/summary.rst": (".. _plant-phyllotaxis-summary:",),
        "ch_01/notes.rst": (".. _plant-phyllotaxis-notes:",),
        "ch_02/index.rst": (
            ".. _root-rectangles-en:",
            ".. _hambidge-root-rectangles:",
            ".. _hambidge-reciprocals:",
        ),
        "ch_02/summary.rst": (".. _root-rectangles-summary:",),
        "ch_02/notes.rst": (".. _root-rectangles-notes:",),
        "ch_03/index.rst": (
            ".. _whirling-squares-en:",
            ".. _hambidge-root-five:",
            ".. _hambidge-whirling-squares:",
        ),
        "ch_03/summary.rst": (".. _whirling-squares-summary:",),
        "ch_03/notes.rst": (".. _whirling-squares-notes:",),
    }
    for rel, labels in expected_anchors.items():
        txt = (DOC_BOOK / rel).read_text(encoding="utf-8")
        for lbl in labels:
            assert lbl in txt, f"Missing preserved legacy anchor {lbl} in {rel}"


def test_all_docsrc_rst_heading_underlines_and_purity() -> None:
    """Every RST heading underline across docsrc/ matches length and contains zero math markup."""
    short_underlines: list[str] = []
    math_headings: list[str] = []
    for rst in sorted(DOCSRC.rglob("*.rst")):
        lines = rst.read_text(encoding="utf-8").splitlines()
        in_code_block = False
        for i in range(len(lines) - 1):
            line = lines[i]
            nxt = lines[i + 1]
            if line.lstrip().startswith(".. code-block::"):
                in_code_block = True
                continue
            if in_code_block and line and not line.startswith(" "):
                in_code_block = False
            if in_code_block:
                continue
            if (
                line.strip()
                and not line.startswith((" ", "\t", "..", ":", "|", "*", "-", "+"))
                and nxt
                and len(nxt) >= 3
                and len(set(nxt)) == 1
                and nxt[0] in _UNDERLINE_CHARS
                and nxt != "----"
            ):
                rel = rst.relative_to(DOCSRC).as_posix()
                if len(nxt) < len(line):
                    short_underlines.append(
                        f"{rel}:{i + 1}: underline {len(nxt)} < heading {len(line)} ({line!r})"
                    )
                if ":math:" in line or "$" in line:
                    math_headings.append(f"{rel}:{i + 1}: math in heading ({line!r})")
    assert short_underlines == [], short_underlines[:15]
    assert math_headings == [], math_headings[:15]
