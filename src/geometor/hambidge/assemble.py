"""Deterministic source-first Book Codex assembler for Hambidge's 1920 *Greek Vase* treatise.

Assembles 100% of the Book Codex reading tracks and archival plates under
``docsrc/dynamic_symmetry/`` directly from ``resources/dynamic_symmetry/`` on every
``publish assemble`` invocation:

- Book Root ``.. collection::`` container compiled declaratively from
  ``structure_map.json["collections"]`` via ``sync_collection_containers``
- Book Root analytical synopsis compiled from ``summaries/index.rst``
- All 16 canonical sections (``frontmatter``, ``foreword``, ``ch_01``–``ch_12``, ``notes``,
  ``backmatter``) compiled across 3 synchronized tracks:

  - ``index.rst`` (de-paginated 1920 Yale University Press English text compiled directly
    from ``folios/<NNNN>.rst``, healing cross-folio hyphenated breaks, split italics, and
    floating full-page museum plates / top-of-page diagrams, normalizing all 247 graphics
    into canonical ``.. picture::`` directives, inverting all 231 black-and-white line
    diagrams via ``invert_archival_plate`` with ``:class: archival-plate``, preserving all
    16 halftone museum photographs in true tone with ``:class: museum-plate``, and emitting
    transparent ``.. note::`` archival witness notices linking to GitHub scans and audit
    records for every recitation-filtered folio)
  - ``summary.rst`` (analytical synopsis compiled from ``summaries/<slug>.rst``)
  - ``notes.rst`` (critical apparatus compiled from ``notes/<slug>.rst`` plus a compact
    ``.. container:: provenance-colophon`` via ``render_provenance_colophon``)

Usage::

    python -m geometor.hambidge.assemble --check
    python -m geometor.hambidge.assemble
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

try:
    from photon_platform.publish.folio_assemble import (
        FolioRecord,
        assemble_unit_folios,
        audit_edition_structure,
        invert_archival_plate,
        parse_folio_rst,
        render_provenance_colophon,
        sync_collection_containers,
    )
except ModuleNotFoundError:  # Fallback to sibling photon-platform/publish checkout
    _publish_src = Path(__file__).resolve().parents[5] / "photon-platform" / "publish" / "src"
    if _publish_src.is_dir() and str(_publish_src) not in sys.path:
        sys.path.insert(0, str(_publish_src))
    from photon_platform.publish.folio_assemble import (
        FolioRecord,
        assemble_unit_folios,
        audit_edition_structure,
        invert_archival_plate,
        parse_folio_rst,
        render_provenance_colophon,
        sync_collection_containers,
    )

EDITION_SLUG = "dynamic_symmetry"
BOOK_DOCSRC = "dynamic_symmetry"
GH_ORG = "geometor"
GH_REPO = "hambidge"
GH_BRANCH = "main"
IA_BASE_URL = "https://archive.org/details/dynamicsymmetryg00hamb"

# 41 archival folios honestly flagged transcription_blocked=true by automated recitation filters
# (40 inside the 16 canonical sections + rear endleaf tipped-in press clipping 0212).
KNOWN_BLOCKED_FOLIOS: tuple[str, ...] = (
    "0016",
    "0026",
    "0027",
    "0030",
    "0032",
    "0035",
    "0037",
    "0058",
    "0059",
    "0063",
    "0076",
    "0077",
    "0085",
    "0086",
    "0087",
    "0090",
    "0094",
    "0095",
    "0099",
    "0112",
    "0123",
    "0125",
    "0143",
    "0144",
    "0148",
    "0150",
    "0163",
    "0168",
    "0187",
    "0190",
    "0191",
    "0192",
    "0193",
    "0194",
    "0195",
    "0198",
    "0200",
    "0206",
    "0207",
    "0208",
    "0212",
)

# Full-page diagram-only body folios verified by vision to contain zero printed prose.
PURE_DIAGRAM_FOLIOS: frozenset[str] = frozenset({"0046"})

# Compound English prefixes that retain their hyphen when broken at a line/page boundary.
_KEEP_HYPHEN_PAIRS: frozenset[tuple[str, str]] = frozenset(
    {
        ("one", "fourth"),
        ("one", "third"),
        ("one", "fifth"),
        ("one", "half"),
        ("root", "two"),
        ("root", "three"),
        ("root", "four"),
        ("root", "five"),
        ("black", "figured"),
        ("red", "figured"),
        ("white", "ground"),
    }
)

_FOLIO_META_LINE_RE = re.compile(
    r"^:(?:folio|page|section|language|book|title|unit|kind|role|status|witness):(?:\s|$)"
)
_SOURCE_META_LINE_RE = re.compile(r"^:([a-zA-Z0-9_-]+):(?!`)\s*(.*)$")
_DIRECTIVE_START_RE = re.compile(r"^\.\.\s+[a-zA-Z0-9_-]+::")
_FOOTNOTE_DEF_RE = re.compile(r"^\.\.\s+\[#([A-Za-z0-9_]+)\]")
_INLINE_FOLIO_DIRECTIVE_RE = re.compile(r"^\.\.\s+folio::\b")
_ANCHOR_LINE_RE = re.compile(r"^\.\.\s+_([^:]+):\s*$")
_HEADING_UNDERLINE_RE = re.compile(r"^[=\-~^\"+#*`]{3,}$")
_TRANSITION_RE = re.compile(r"^-{4,}$")
_HYPHEN_END_RE = re.compile(r"([A-Za-z\u00C0-\u024F]+)-\s*$")
_TERMINAL_PUNCT_RE = re.compile(r"[.?!:]$")
_TRAILING_CLOSERS_RE = re.compile(
    r"(\s*\\?\s*\[#[A-Za-z0-9_]+\]_|\*|\)|\]|\"|\u201d|\u2019|')+\s*$"
)
_LIST_ITEM_RE = re.compile(r"^(?:[-*+]|\d+[.)])\s+")
_FIGURE_OR_PICTURE_RE = re.compile(r"^\.\.\s+(figure|picture)::\s*(\S+)")

__all__ = [
    "BOOK_DOCSRC",
    "EDITION_SLUG",
    "IA_BASE_URL",
    "KNOWN_BLOCKED_FOLIOS",
    "assemble_all",
    "assemble_edition",
    "audit_dynamic_symmetry_structure",
    "compile_unit_en_body",
    "default_repo_root",
    "main",
]


def default_repo_root() -> Path:
    """Return the root directory of the ``geometor/hambidge`` repository."""
    return Path(__file__).resolve().parents[3]


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_if_changed(path: Path, content: str, *, write: bool) -> bool:
    existing = path.read_text(encoding="utf-8") if path.is_file() else None
    changed = existing != content
    if write and changed:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return changed


def _rst_heading(title: str, char: str) -> str:
    clean = " ".join(title.splitlines()).strip()
    return f"{clean}\n{char * max(len(clean), 4)}"


def _format_frontmatter(fields: list[tuple[str, str]]) -> str:
    return "\n".join(f":{k}: {v}" for k, v in fields if v)


def _split_source_meta_and_body(text: str) -> tuple[dict[str, str], str]:
    """Split leading RST frontmatter field lines from body text."""
    lines = text.splitlines()
    meta: dict[str, str] = {}
    i = 0
    while i < len(lines):
        s = lines[i].strip()
        if not s:
            i += 1
            if meta:
                break
            continue
        m = _SOURCE_META_LINE_RE.match(s)
        if m:
            meta[m.group(1).strip()] = m.group(2).strip()
            i += 1
            continue
        break
    while i < len(lines) and not lines[i].strip():
        i += 1
    return meta, "\n".join(lines[i:]).strip()


def _extract_leading_anchors(body: str) -> tuple[list[str], str]:
    """Extract leading ``.. _anchor:`` lines from ``body``."""
    lines = body.splitlines()
    anchors: list[str] = []
    i = 0
    while i < len(lines):
        s = lines[i].strip()
        if not s:
            i += 1
            continue
        m = _ANCHOR_LINE_RE.match(s)
        if m:
            anchors.append(m.group(1).strip())
            i += 1
            continue
        break
    return anchors, "\n".join(lines[i:]).strip()


def _dedupe_anchors(anchors: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for anc in anchors:
        clean = anc.strip().lstrip("_").rstrip(":")
        key = clean.lower()
        if clean and key not in seen:
            seen.add(key)
            out.append(clean)
    return out


def _strip_inline_folio_directives(body: str) -> str:
    lines = body.splitlines()
    out: list[str] = []
    i = 0
    n = len(lines)
    while i < n:
        if _INLINE_FOLIO_DIRECTIVE_RE.match(lines[i].strip()):
            i += 1
            while i < n:
                nxt = lines[i]
                if not nxt.strip():
                    i += 1
                    break
                if nxt.startswith((" ", "\t")):
                    i += 1
                    continue
                break
            continue
        out.append(lines[i])
        i += 1
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def _split_rst_blocks(lines: list[str]) -> list[str]:
    """Indentation-aware RST block splitter keeping multi-line directives & footnotes intact."""
    blocks: list[str] = []
    n = len(lines)
    i = 0
    while i < n:
        while i < n and not lines[i].strip():
            i += 1
        if i >= n:
            break
        first = lines[i]
        if _DIRECTIVE_START_RE.match(first) or _FOOTNOTE_DEF_RE.match(first):
            start = i
            i += 1
            while i < n:
                if lines[i].strip() and not lines[i].startswith((" ", "\t")):
                    break
                i += 1
            blocks.append("\n".join(lines[start:i]).rstrip())
        else:
            start = i
            i += 1
            while i < n and lines[i].strip():
                if _DIRECTIVE_START_RE.match(lines[i]) or _FOOTNOTE_DEF_RE.match(lines[i]):
                    break
                i += 1
            blocks.append("\n".join(lines[start:i]).rstrip())
    return blocks


def _parse_folio_file(folio_path: Path) -> tuple[dict[str, str], list[str], list[str]]:
    """Parse ``<NNNN>.rst`` into ``(meta, body_blocks, footnote_blocks)``."""
    rec = parse_folio_rst(folio_path)
    meta = dict(rec.frontmatter)
    raw = folio_path.read_text(encoding="utf-8")
    lines = raw.splitlines()
    i = 0
    while i < len(lines):
        s = lines[i].strip()
        if not s:
            i += 1
            if meta and i > 1:
                break
            continue
        if _FOLIO_META_LINE_RE.match(s):
            k, v = s[1:].split(":", 1)
            meta[k.strip()] = v.strip()
            i += 1
            continue
        break
    while i < len(lines) and not lines[i].strip():
        i += 1

    body_lines: list[str] = []
    fn_lines: list[str] = []
    in_fn = False
    for ln in lines[i:]:
        if not in_fn and _FOOTNOTE_DEF_RE.match(ln):
            in_fn = True
        if in_fn:
            fn_lines.append(ln)
        else:
            body_lines.append(ln)

    return meta, _split_rst_blocks(body_lines), _split_rst_blocks(fn_lines)


def _is_heading_block(block: str) -> bool:
    ls = [ln.rstrip() for ln in block.strip().splitlines() if ln.strip()]
    if len(ls) == 2 and _HEADING_UNDERLINE_RE.match(ls[1].strip()):
        return True
    return bool(
        len(ls) == 3
        and _HEADING_UNDERLINE_RE.match(ls[0].strip())
        and _HEADING_UNDERLINE_RE.match(ls[2].strip())
    )


def _heading_text(block: str) -> str:
    ls = [ln.rstrip() for ln in block.strip().splitlines() if ln.strip()]
    if len(ls) == 2:
        return ls[0].strip()
    if len(ls) == 3:
        return ls[1].strip()
    return ""


def _is_picture_block(block: str) -> bool:
    first = block.strip().splitlines()[0].strip() if block.strip() else ""
    return bool(_FIGURE_OR_PICTURE_RE.match(first))


def _is_structural_block(block: str) -> bool:
    s = block.strip()
    if not s or _is_heading_block(s):
        return True
    if _TRANSITION_RE.match(s) or s == "* * *":
        return True
    first_raw = block.splitlines()[0]
    if first_raw.startswith("   "):
        return True
    first = s.splitlines()[0].lstrip()
    if _DIRECTIVE_START_RE.match(first) or first.startswith(("| ", "|", "+-", ".. _", ".. [")):
        return True
    return bool(_LIST_ITEM_RE.match(first))


def _ends_mid_sentence(block: str) -> bool:
    if _is_structural_block(block):
        return False
    if _HYPHEN_END_RE.search(block.rstrip()):
        return True
    tail = _TRAILING_CLOSERS_RE.sub("", block.strip())
    return bool(tail and not _TERMINAL_PUNCT_RE.search(tail))


def _should_merge_prose(prev: str, nxt: str) -> bool:
    if _is_structural_block(prev) or _is_structural_block(nxt):
        return False
    return _ends_mid_sentence(prev)


def _join_prose(prev: str, nxt: str) -> str:
    """Join continuation prose across a folio boundary, healing hyphenated & split-italic spans."""
    p = prev.rstrip()
    n = nxt.strip()
    # Heal split italic across folio boundary (e.g. `*Théorèmes et Problèmes de*` + `*géométrie*`)
    if p.endswith("*") and not p.endswith("**") and n.startswith("*") and not n.startswith("**"):
        return p[:-1] + " " + n[1:]
    m_hyph = _HYPHEN_END_RE.search(p)
    if m_hyph:
        left_word = m_hyph.group(1).lower()
        m_right = re.match(r"([A-Za-z\u00C0-\u024F]+)", n)
        right_word = m_right.group(1).lower() if m_right else ""
        if (left_word, right_word) in _KEEP_HYPHEN_PAIRS:
            return p + n
        return p[:-1] + n
    return p + " " + n


def _normalize_title_key(text: str) -> str:
    cleaned = re.sub(r"\\?\s*\[#[^\]]+\]_", "", text)
    cleaned = re.sub(r"[^a-z0-9]+", " ", cleaned.lower()).strip()
    return cleaned


def _normalize_picture_block(
    block: str,
    gfx_by_file: dict[str, dict[str, Any]],
) -> str:
    """Normalize figure/picture directives into canonical ``.. picture::`` blocks."""
    lines = block.splitlines()
    m = _FIGURE_OR_PICTURE_RE.match(lines[0].strip())
    if not m:
        return block

    fname = Path(m.group(2).strip()).name
    meta = gfx_by_file.get(fname, {})
    invert_png = bool(meta.get("invert_png", True))
    css_class = "archival-plate" if invert_png else "museum-plate"

    opts: dict[str, str] = {}
    body_paras: list[list[str]] = []
    current_para: list[str] = []
    in_opts = True
    for raw in lines[1:]:
        s = raw.strip()
        if in_opts and s.startswith(":") and ":" in s[1:]:
            k, v = s[1:].split(":", 1)
            opts[k.strip().lower()] = v.strip()
            continue
        if not s:
            if in_opts:
                in_opts = False
            elif current_para:
                body_paras.append(current_para)
                current_para = []
            continue
        in_opts = False
        current_para.append(s)
    if current_para:
        body_paras.append(current_para)

    alt = opts.get("alt") or str(meta.get("caption") or meta.get("label") or fname)
    caption = opts.get("caption") or ""
    if not caption and body_paras:
        joined_paras = [" ".join(p) for p in body_paras]
        sep = " — " if len(joined_paras) > 1 and not invert_png else " "
        caption = sep.join(joined_paras)

    out = [f".. picture:: {fname}", f"   :alt: {alt}"]
    if caption:
        out.append(f"   :caption: {caption}")
    out.append(f"   :class: {css_class}")
    return "\n".join(out)


def _render_graphic_picture(gfx: dict[str, Any]) -> str:
    """Render a canonical ``.. picture::`` directive from a ``<NNNN>.json`` graphics entry."""
    fname = str(gfx["file"]).strip()
    invert_png = bool(gfx.get("invert_png", True))
    css_class = "archival-plate" if invert_png else "museum-plate"
    label = str(gfx.get("label") or "").strip()
    caption = str(gfx.get("caption") or label).strip()
    alt = caption or label or fname
    lines = [f".. picture:: {fname}", f"   :alt: {alt}"]
    if caption:
        lines.append(f"   :caption: {caption}")
    lines.append(f"   :class: {css_class}")
    return "\n".join(lines)


def _extract_notes_summary(notes_path: Path) -> str:
    """Extract a concise editorial overview sentence from a blocked folio's ``.notes.rst``."""
    if not notes_path.is_file():
        return ""
    text = notes_path.read_text(encoding="utf-8")
    pattern = re.compile(
        r"^-\s+\*\*(?:Condition & Content|Page Content Overview|Contents summary|Page summary|"
        r"Content summary[^*]*|Contents Overview|Content Overview|Bibliographic Description)"
        r"\*?\*?:?\*?\*?\s*(.*)$",
        re.MULTILINE,
    )
    m = pattern.search(text)
    if not m:
        return ""
    summary = m.group(1).strip()
    if summary:
        return summary

    # Handle indented sub-bullet overviews (e.g. folio 0208 covering Notes VII–X)
    tail_lines = text[m.end() :].splitlines()
    sub_items: list[str] = []
    for ln in tail_lines:
        if not ln.strip():
            if sub_items:
                break
            continue
        if ln.startswith(("  ", "\t")) and ln.lstrip().startswith("- "):
            sub_items.append(ln.lstrip()[2:].strip())
        elif sub_items:
            break
    return " ".join(sub_items)


def _render_blocked_folio_blocks(
    fid: str,
    *,
    page: str,
    folios_dir: Path,
    jdata: dict[str, Any],
    unit_slug: str,
) -> list[str]:
    """Emit an archival witness ``.. note::`` and cropped figures for a blocked folio."""
    blocks: list[str] = []
    # Preserve the Front Matter subsection heading on folio 0016
    if unit_slug == "frontmatter" and fid == "0016":
        blocks.append(_rst_heading("The Rutherford Trowbridge Memorial Publication Fund", "-"))

    page_disp = f" (p. {page})" if page and page.lower() != "unnumbered" else ""
    scan_url = f"https://github.com/{GH_ORG}/{GH_REPO}/blob/{GH_BRANCH}/resources/{EDITION_SLUG}/folios/{fid}.png"
    notes_url = f"https://github.com/{GH_ORG}/{GH_REPO}/blob/{GH_BRANCH}/resources/{EDITION_SLUG}/folios/{fid}.notes.rst"

    notice_lines = [
        ".. note::",
        "",
        (
            f"   **Archival Witness — Folio {fid}{page_disp}:** Verbatim prose transcription for "
            "this folio was withheld by automated recitation filters and is preserved honestly "
            f"without reconstruction. Inspect the 300-DPI scan (`{fid}.png <{scan_url}>`_) "
            f"and editorial audit notes (`{fid}.notes.rst <{notes_url}>`_)."
        ),
    ]
    overview = _extract_notes_summary(folios_dir / f"{fid}.notes.rst")
    if overview:
        notice_lines.append("")
        notice_lines.append(f"   *Archival contents:* {overview}")
    blocks.append("\n".join(notice_lines))

    for gfx in jdata.get("graphics") or []:
        blocks.append(_render_graphic_picture(gfx))

    return blocks


def _load_folio_page(fid: str, folios_dir: Path, smap_folio: dict[str, Any]) -> str:
    pg = str(smap_folio.get("printed_page") or "").strip()
    if pg:
        return pg
    jpath = folios_dir / f"{fid}.json"
    if jpath.is_file():
        jd = json.loads(jpath.read_text(encoding="utf-8"))
        pg = str(jd.get("printed_page") or jd.get("page") or "").strip()
    return pg


def compile_unit_en_body(
    unit: dict[str, Any],
    folios_dir: Path,
    smap_folios: dict[str, Any],
) -> str:
    """Compile de-paginated 1920 Yale English RST body for one canonical unit."""
    slug = str(unit["slug"])
    unit_title = str(unit["title"])
    unit_title_key = _normalize_title_key(unit_title)
    fids: list[str] = [str(f) for f in unit.get("folios") or []]

    # Single-folio pure-text units (e.g. Colophon 0211) delegate directly to assemble_unit_folios
    if (
        slug == "backmatter"
        and len(fids) == 1
        and (smap_folios.get(fids[0]) or {}).get("status") == "transcribed"
    ):
        rec = parse_folio_rst(folios_dir / f"{fids[0]}.rst")
        raw_assembled = assemble_unit_folios(
            [rec],
            edition_slug=EDITION_SLUG,
            heading=unit_title,
            canonical_id=str(unit.get("canonical_id") or slug),
            order=int(unit.get("order") or 16),
            track_type="",
            rst_class="",
            skip_leading_headings=True,
            emit_inline_folios=False,
        )
        _, body_only = _split_source_meta_and_body(raw_assembled)
        # Drop the H1 rendered by assemble_unit_folios since the unit renderer adds it with rubric
        blocks = [b for b in _split_rst_blocks(body_only.splitlines()) if not _is_heading_block(b)]
        return "\n\n".join(blocks).strip()

    assembled: list[str] = []
    fn_defs: dict[str, str] = {}
    pending_floating: list[str] = []
    after_blocked = False
    is_frontmatter = slug == "frontmatter"

    for fid in fids:
        finfo = smap_folios.get(fid) or {}
        status = str(finfo.get("status") or "transcribed")
        kind = str(finfo.get("kind") or "body")
        jpath = folios_dir / f"{fid}.json"
        jdata: dict[str, Any] = (
            json.loads(jpath.read_text(encoding="utf-8")) if jpath.is_file() else {}
        )
        gfx_list: list[dict[str, Any]] = list(jdata.get("graphics") or [])
        gfx_by_file: dict[str, dict[str, Any]] = {
            str(g["file"]): g for g in gfx_list if g.get("file")
        }
        page = _load_folio_page(fid, folios_dir, finfo)

        if status == "blocked":
            if pending_floating:
                assembled.extend(pending_floating)
                pending_floating.clear()
            if is_frontmatter and assembled:
                assembled.append("----")
            assembled.extend(
                _render_blocked_folio_blocks(
                    fid,
                    page=page,
                    folios_dir=folios_dir,
                    jdata=jdata,
                    unit_slug=slug,
                )
            )
            after_blocked = True
            continue

        folio_path = folios_dir / f"{fid}.rst"
        _fmeta, body_blocks, fn_blocks = _parse_folio_file(folio_path)

        for fblk in fn_blocks:
            m_fn = _FOOTNOTE_DEF_RE.match(fblk.strip())
            if m_fn:
                fn_defs[m_fn.group(1)] = fblk.strip()

        normalized: list[str] = []
        for blk in body_blocks:
            s = blk.strip()
            if not s:
                continue
            if _is_heading_block(s):
                htxt = _heading_text(s)
                if _normalize_title_key(htxt) == unit_title_key:
                    continue
                # Promote lone '~' subsection underline in ch_02 to '-' for clean hierarchy
                ls = [ln.rstrip() for ln in s.splitlines() if ln.strip()]
                if len(ls) == 2 and ls[1].strip().startswith("~"):
                    normalized.append(_rst_heading(htxt, "-"))
                else:
                    normalized.append(s)
                continue
            if _is_picture_block(s):
                normalized.append(_normalize_picture_block(s, gfx_by_file))
                continue
            normalized.append(blk)

        if not normalized:
            continue

        if is_frontmatter:
            if assembled and not _is_heading_block(normalized[0]):
                assembled.append("----")
            assembled.extend(normalized)
            after_blocked = False
            continue

        # Hold floating full-page museum plates & pure-diagram sheets while a paragraph is open
        is_all_pictures = all(_is_picture_block(b) for b in normalized)
        if (
            (kind == "plate" or is_all_pictures)
            and assembled
            and not after_blocked
            and _ends_mid_sentence(assembled[-1])
        ):
            pending_floating.extend(normalized)
            continue

        # Hold top-of-page diagrams when a previous paragraph continues underneath them
        if assembled and not after_blocked and _ends_mid_sentence(assembled[-1]):
            lead_pics: list[str] = []
            idx_first = 0
            while idx_first < len(normalized) and _is_picture_block(normalized[idx_first]):
                lead_pics.append(normalized[idx_first])
                idx_first += 1
            if (
                lead_pics
                and idx_first < len(normalized)
                and not _is_structural_block(normalized[idx_first])
            ):
                pending_floating.extend(lead_pics)
                normalized = normalized[idx_first:]

        merged_first = False
        if assembled and not after_blocked and _should_merge_prose(assembled[-1], normalized[0]):
            assembled[-1] = _join_prose(assembled[-1], normalized[0])
            normalized = normalized[1:]
            merged_first = True

        if pending_floating:
            assembled.extend(pending_floating)
            pending_floating.clear()

        if merged_first and not normalized:
            after_blocked = False
            continue

        assembled.extend(normalized)
        after_blocked = False

    if pending_floating:
        assembled.extend(pending_floating)
        pending_floating.clear()

    body_text = "\n\n".join(assembled).strip()

    # Collect referenced footnotes in appearance order across headings and body
    ref_order: list[str] = []
    for fn_id in re.findall(r"\[#([A-Za-z0-9_]+)\]_", body_text):
        if fn_id not in ref_order:
            ref_order.append(fn_id)

    if ref_order:
        fn_out = [".. rubric:: Footnotes"]
        for fn_id in ref_order:
            if fn_id in fn_defs:
                fn_out.append(fn_defs[fn_id])
        body_text = f"{body_text}\n\n" + "\n\n".join(fn_out)

    return body_text.strip()


def audit_dynamic_symmetry_structure(
    ed_dir: Path,
    *,
    smap: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Audit all 222 archival scans, 141 transcriptions, 41 blocked folios, and 247 graphics."""
    ed_dir = ed_dir.resolve()
    smap_path = ed_dir / "structure_map.json"
    if smap is None:
        smap = json.loads(smap_path.read_text(encoding="utf-8")) if smap_path.is_file() else {}
    folios_dir = ed_dir / "folios"

    base = audit_edition_structure(ed_dir)
    raw_folios = smap.get("folios")
    mapped_folios: dict[str, Any] = raw_folios if isinstance(raw_folios, dict) else {}

    blocked_folios = sorted(
        fid for fid, info in mapped_folios.items() if str(info.get("status") or "") == "blocked"
    )
    transcribed_folios = sorted(
        fid for fid, info in mapped_folios.items() if str(info.get("status") or "") == "transcribed"
    )
    skipped_folios = sorted(
        fid for fid, info in mapped_folios.items() if str(info.get("status") or "") == "skipped"
    )

    known_blocked_set = set(KNOWN_BLOCKED_FOLIOS)
    unexpected_missing_rst = sorted(
        fid for fid in base["missing_rst"] if fid not in known_blocked_set
    )
    unexpected_stub_rst = sorted(
        fid for fid in base["stub_rst"] if fid not in PURE_DIAGRAM_FOLIOS
    )
    missing_transcribed_rst = sorted(
        fid for fid in transcribed_folios if not (folios_dir / f"{fid}.rst").is_file()
    )

    museum_plates = 0
    inverted_diagrams = 0
    for fid in sorted(mapped_folios.keys()):
        jpath = folios_dir / f"{fid}.json"
        if not jpath.is_file():
            continue
        jd = json.loads(jpath.read_text(encoding="utf-8"))
        for g in jd.get("graphics") or []:
            if bool(g.get("invert_png", True)):
                inverted_diagrams += 1
            else:
                museum_plates += 1

    audit_ok = (
        bool(base["has_structure_map"])
        and base["total_scans"] == 222
        and not base["unmapped_scans"]
        and not base["missing_scans"]
        and not base["missing_notes"]
        and not base["missing_graphic_json"]
        and not base["missing_crops"]
        and not unexpected_missing_rst
        and not unexpected_stub_rst
        and not missing_transcribed_rst
        and blocked_folios == list(KNOWN_BLOCKED_FOLIOS)
    )

    return {
        "edition": EDITION_SLUG,
        "has_structure_map": bool(base["has_structure_map"]),
        "total_scans": base["total_scans"],
        "content_folios": len(transcribed_folios) + len(blocked_folios),
        "transcribed_folios": len(transcribed_folios),
        "blocked_folios": blocked_folios,
        "blocked_count": len(blocked_folios),
        "skipped_folios": len(skipped_folios),
        "unmapped_scans": base["unmapped_scans"],
        "missing_scans": base["missing_scans"],
        "missing_rst": unexpected_missing_rst,
        "stub_rst": unexpected_stub_rst,
        "pure_diagram_folios": sorted(PURE_DIAGRAM_FOLIOS),
        "base_missing_rst_count": len(base["missing_rst"]),
        "missing_notes": base["missing_notes"],
        "missing_graphic_json": base["missing_graphic_json"],
        "total_graphics": base["total_graphics"],
        "museum_plates": museum_plates,
        "inverted_diagrams": inverted_diagrams,
        "missing_crops": base["missing_crops"],
        "ok": audit_ok,
    }


def _sync_unit_graphics_deterministic(
    folios: list[str],
    folios_dir: Path,
    unit_dir: Path,
    *,
    write: bool,
) -> tuple[list[str], int, int]:
    """Sync all cropped graphics for ``folios`` into ``unit_dir`` deterministically.

    Museum photographs (``invert_png: false``) are copied verbatim in true tone;
    black-and-white ink diagrams (``invert_png: true``) are inverted white-on-black
    via ``invert_archival_plate`` for nocturnal readability.
    """
    changed: list[str] = []
    plates_count = 0
    diagrams_count = 0

    jobs: list[tuple[Path, Path, str, bool]] = []
    for fid in folios:
        jpath = folios_dir / f"{fid}.json"
        if not jpath.is_file():
            continue
        jd = json.loads(jpath.read_text(encoding="utf-8"))
        for g in jd.get("graphics") or []:
            fname = str(g.get("file") or "").strip()
            if not fname:
                continue
            invert = bool(g.get("invert_png", True))
            if invert:
                diagrams_count += 1
            else:
                plates_count += 1
            jobs.append((folios_dir / fname, unit_dir / fname, fname, invert))

    if not jobs:
        return changed, plates_count, diagrams_count

    with tempfile.TemporaryDirectory(prefix="hambidge_plates_") as tmp_str:
        tmp_dir = Path(tmp_str)
        for idx, (src_png, dst_png, fname, invert) in enumerate(jobs):
            if not src_png.is_file():
                raise FileNotFoundError(f"Missing archival graphic crop: {src_png}")
            if invert:
                staged = tmp_dir / f"{idx:04d}_{fname}"
                invert_archival_plate(src_png, staged)
                new_bytes = staged.read_bytes()
            else:
                new_bytes = src_png.read_bytes()

            same = dst_png.is_file() and _sha256_file(dst_png) == _sha256_bytes(new_bytes)
            if not same:
                changed.append(fname)
                if write:
                    dst_png.parent.mkdir(parents=True, exist_ok=True)
                    dst_png.write_bytes(new_bytes)

    return changed, plates_count, diagrams_count


def _render_provenance_block(
    folios: list[str],
    smap_folios: dict[str, Any],
    *,
    folios_dir: Path,
    repo_root: Path,
    unit_slug: str,
) -> str:
    """Render primary witness attribution and compact ``provenance-colophon`` for ``notes.rst``."""
    folio_records = [
        FolioRecord(
            folio_id=fid,
            rst_path=(folios_dir / f"{fid}.rst") if (folios_dir / f"{fid}.rst").is_file() else None,
            png_path=folios_dir / f"{fid}.png",
            notes_path=folios_dir / f"{fid}.notes.rst",
            json_path=folios_dir / f"{fid}.json",
            page=_load_folio_page(fid, folios_dir, smap_folios.get(fid) or {}),
        )
        for fid in folios
    ]
    witness = (
        "Primary witness: Jay Hambidge, *Dynamic Symmetry: The Greek Vase* "
        "(New Haven: Yale University Press, 1920; Internet Archive "
        f"`dynamicsymmetryg00hamb <{IA_BASE_URL}>`__, New York Public Library copy)."
    )
    colophon = render_provenance_colophon(
        folio_records,
        repo_root=repo_root,
        gh_org=GH_ORG,
        gh_repo=GH_REPO,
        gh_branch=GH_BRANCH,
        unit_rel_docsrc=f"{BOOK_DOCSRC}/{unit_slug}",
    ).strip()
    return f"{witness}\n\n{colophon}\n" if colophon else f"{witness}\n"


def _render_summary_file(
    src_path: Path,
    *,
    title: str = "",
    folio_first: str = "",
    folios_csv: str = "",
) -> str:
    """Compile a summary track from ``resources/dynamic_symmetry/summaries/``."""
    meta, raw_body = _split_source_meta_and_body(src_path.read_text(encoding="utf-8"))
    anchors, body = _extract_leading_anchors(raw_body)
    body = _strip_inline_folio_directives(body)

    fm_fields: list[tuple[str, str]] = [("layout", meta.get("layout", "book"))]
    if meta.get("type"):
        fm_fields.append(("type", meta["type"]))
    resolved_title = title or meta.get("title") or ""
    if resolved_title:
        fm_fields.append(("title", resolved_title))
    for opt_k in ("canonical_id", "breadcrumb_title", "order", "tracks", "excerpt"):
        if meta.get(opt_k):
            fm_fields.append((opt_k, meta[opt_k]))
    if folio_first:
        fm_fields.append(("folio", folio_first))
    if folios_csv:
        fm_fields.append(("folios", folios_csv))

    parts = [_format_frontmatter(fm_fields)]
    if anchors:
        parts.append("\n".join(f".. _{a}:" for a in _dedupe_anchors(anchors)))
    parts.append(body)
    return "\n\n".join(p for p in parts if p).rstrip() + "\n"


def _render_notes_file(
    src_path: Path,
    *,
    title: str = "",
    folios: list[str],
    smap_folios: dict[str, Any],
    folios_dir: Path,
    repo_root: Path,
    unit_slug: str,
) -> str:
    """Compile a unit ``notes.rst`` with critical apparatus and provenance colophon."""
    meta, raw_body = _split_source_meta_and_body(src_path.read_text(encoding="utf-8"))
    anchors, body = _extract_leading_anchors(raw_body)
    body = _strip_inline_folio_directives(body)
    body = re.split(
        r"\n+(?:Archival Folio Provenance|Primary witness:"
        r"|\.\.\s+container::\s+provenance-colophon)",
        body,
    )[0].strip()

    fm_fields: list[tuple[str, str]] = [("layout", meta.get("layout", "book"))]
    if meta.get("type"):
        fm_fields.append(("type", meta["type"]))
    resolved_title = title or meta.get("title") or ""
    if resolved_title:
        fm_fields.append(("title", resolved_title))
    for opt_k in ("canonical_id", "breadcrumb_title", "order", "tracks"):
        if meta.get(opt_k):
            fm_fields.append((opt_k, meta[opt_k]))
    if folios:
        fm_fields.append(("folio", folios[0]))
        fm_fields.append(("folios", ", ".join(folios)))

    prov = _render_provenance_block(
        folios,
        smap_folios,
        folios_dir=folios_dir,
        repo_root=repo_root,
        unit_slug=unit_slug,
    )
    parts = [_format_frontmatter(fm_fields)]
    if anchors:
        parts.append("\n".join(f".. _{a}:" for a in _dedupe_anchors(anchors)))
    parts.append(body)
    parts.append(prov.strip())
    return "\n\n".join(p for p in parts if p).rstrip() + "\n"


def assemble_edition(
    repo_root: Path | str | None = None,
    *,
    write: bool = True,
    check: bool = False,
) -> dict[str, Any]:
    """Deterministically assemble ``docsrc/dynamic_symmetry/`` from archival folios."""
    do_write = bool(write) and not bool(check)
    root = Path(repo_root).expanduser().resolve() if repo_root else default_repo_root()
    ed_dir = root / "resources" / EDITION_SLUG
    folios_dir = ed_dir / "folios"
    book_docsrc = root / "docsrc" / BOOK_DOCSRC

    smap = json.loads((ed_dir / "structure_map.json").read_text(encoding="utf-8"))
    smap_folios: dict[str, Any] = smap.get("folios") or {}
    containers: list[dict[str, Any]] = list(smap.get("collections") or [])
    smap_units: list[dict[str, Any]] = list(smap.get("units") or [])

    audit = audit_dynamic_symmetry_structure(ed_dir, smap=smap)

    diffs: list[str] = []
    written_files: list[str] = []

    # 1. Sync Book Root .. collection:: container
    coll_results = sync_collection_containers(book_docsrc, containers, write=do_write)
    for cr in coll_results:
        if cr.get("changed"):
            rel_c = str(cr.get("path") or "index.rst")
            diffs.append(rel_c)
            if do_write:
                written_files.append(rel_c)

    # 2. Sync Book Root analytical summary
    root_sum_src = ed_dir / "summaries" / "index.rst"
    if root_sum_src.is_file():
        root_meta = (containers[0].get("meta") or {}) if containers else {}
        rendered_root_sum = _render_summary_file(
            root_sum_src,
            folio_first=str(root_meta.get("folio") or ""),
            folios_csv=str(root_meta.get("folios") or ""),
        )
        if _write_if_changed(book_docsrc / "summary.rst", rendered_root_sum, write=do_write):
            diffs.append("summary.rst")
            if do_write:
                written_files.append("summary.rst")

    # 3. Compile all 16 canonical sections in book order
    units_out: list[dict[str, Any]] = []
    total_plates = 0
    total_diagrams = 0

    for umeta in smap_units:
        slug = str(umeta["slug"])
        unit_dir = book_docsrc / slug
        folios: list[str] = [str(f) for f in umeta.get("folios") or []]
        folios_csv = ", ".join(folios)
        folio_first = folios[0] if folios else ""
        pages_str = str(umeta.get("pages") or "")
        order_val = int(umeta.get("order") or 1)
        canon_id = str(umeta.get("canonical_id") or slug)
        title = str(umeta.get("title") or canon_id)
        nav_title = str(umeta.get("nav_title") or title)
        bc_title = str(umeta.get("breadcrumb_title") or title)
        rubric = str(umeta.get("rubric") or "")
        excerpt = str(umeta.get("excerpt") or "")
        card_image = str(umeta.get("card_image") or "")
        media_style = str(umeta.get("media_style") or "")
        featured = umeta.get("featured")
        anchors = _dedupe_anchors(list(umeta.get("anchors") or []))

        changed_files: list[str] = []

        # Sync true-tone museum plates & inverted line diagrams into unit_dir
        gfx_changed, n_plates, n_diags = _sync_unit_graphics_deterministic(
            folios, folios_dir, unit_dir, write=do_write
        )
        total_plates += n_plates
        total_diagrams += n_diags
        changed_files.extend(gfx_changed)

        # Track 1: Primary 1920 Yale English text compiled from folios/ -> index.rst
        en_body = compile_unit_en_body(umeta, folios_dir, smap_folios)
        fm_rows: list[tuple[str, str]] = [
            ("layout", "book"),
            ("title", title),
            ("nav_title", nav_title),
            ("breadcrumb_title", bc_title),
            ("canonical_id", canon_id),
            ("order", str(order_val)),
            ("folio", folio_first),
            ("folios", folios_csv),
            ("tracks", "English: index | Summary: summary | Notes: notes"),
            ("excerpt", excerpt),
        ]
        if card_image:
            fm_rows.append(("card_image", card_image))
        if media_style:
            fm_rows.append(("media_style", media_style))
        if featured not in (None, "", False):
            feat_val = str(featured).lower() if isinstance(featured, bool) else str(featured)
            fm_rows.append(("featured", feat_val))

        en_parts: list[str] = [_format_frontmatter(fm_rows)]
        if anchors:
            en_parts.append("\n".join(f".. _{a}:" for a in anchors))
        en_parts.append(_rst_heading(title, "="))
        if rubric:
            en_parts.append(f".. rubric:: {rubric}")
        en_parts.append(en_body)
        rendered_en = "\n\n".join(p for p in en_parts if p).rstrip() + "\n"
        if _write_if_changed(unit_dir / "index.rst", rendered_en, write=do_write):
            changed_files.append("index.rst")

        # Track 2: Analytical Summary -> summary.rst
        sum_src = ed_dir / "summaries" / f"{slug}.rst"
        if sum_src.is_file():
            rendered_sum = _render_summary_file(
                sum_src,
                title=f"{title} — Summary",
                folio_first=folio_first,
                folios_csv=folios_csv,
            )
            if _write_if_changed(unit_dir / "summary.rst", rendered_sum, write=do_write):
                changed_files.append("summary.rst")

        # Track 3: Critical Notes & Archival Provenance Colophon -> notes.rst
        not_src = ed_dir / "notes" / f"{slug}.rst"
        if not_src.is_file():
            rendered_not = _render_notes_file(
                not_src,
                title=f"{title} — Notes & Concordance",
                folios=folios,
                smap_folios=smap_folios,
                folios_dir=folios_dir,
                repo_root=root,
                unit_slug=slug,
            )
            if _write_if_changed(unit_dir / "notes.rst", rendered_not, write=do_write):
                changed_files.append("notes.rst")

        for cf in changed_files:
            rel_u = f"{slug}/{cf}"
            diffs.append(rel_u)
            if do_write:
                written_files.append(rel_u)

        units_out.append(
            {
                "unit": slug,
                "canonical_id": canon_id,
                "folios": folios,
                "pages": pages_str,
                "museum_plates": n_plates,
                "inverted_diagrams": n_diags,
                "changed_files": changed_files,
            }
        )

    audit_ok = bool(audit.get("ok"))
    return {
        "edition": EDITION_SLUG,
        "audit": audit,
        "audit_ok": audit_ok,
        "ok": audit_ok and (do_write or not diffs),
        "collections": coll_results,
        "collections_count": len(coll_results),
        "units": units_out,
        "units_count": len(units_out),
        "museum_plates_total": total_plates,
        "inverted_diagrams_total": total_diagrams,
        "graphics_total": total_plates + total_diagrams,
        "blocked_folios": list(KNOWN_BLOCKED_FOLIOS),
        "diffs": [] if do_write else diffs,
        "written": written_files,
    }


def assemble_all(
    repo_root: Path | str | None = None,
    *,
    write: bool = True,
    check: bool = False,
) -> dict[str, Any]:
    """Assemble all source-backed editions in ``geometor/hambidge``."""
    return assemble_edition(repo_root=repo_root, write=write, check=check)


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for ``python -m geometor.hambidge.assemble``."""
    parser = argparse.ArgumentParser(
        description="Assemble docsrc/dynamic_symmetry/ from 1920 Yale archival folios.",
    )
    parser.add_argument(
        "--repo",
        default=None,
        help="Path to repository root (default: auto-detected).",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Dry-run audit and check for diffs without writing files.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Emit compact JSON assembly report.",
    )
    args = parser.parse_args(argv)
    res = assemble_edition(args.repo, write=not args.check, check=args.check)
    if args.as_json:
        print(json.dumps(res, indent=2, default=str))
    else:
        mode = "CHECK" if args.check else "ASSEMBLED"
        audit = res["audit"]
        print(
            f"[{mode}] hambidge:{EDITION_SLUG}: "
            f"{audit['transcribed_folios']} transcribed / {audit['blocked_count']} blocked / "
            f"{audit['total_scans']} total scans, "
            f"units={res['units_count']}, graphics={res['graphics_total']} "
            f"({res['museum_plates_total']} plates + {res['inverted_diagrams_total']} diagrams), "
            f"diffs={len(res['diffs'])}, audit_ok={res['audit_ok']}"
        )
        for d in res["diffs"][:15]:
            print(f"  ! diff -> {d}")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
