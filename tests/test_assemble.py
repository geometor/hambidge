"""Deterministic source-first assembly, folio audit, and cold-rebuild tests for Hambidge (1920)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from pathlib import Path

from PIL import Image

from geometor.hambidge.assemble import (
    BOOK_DOCSRC,
    EDITION_SLUG,
    KNOWN_BLOCKED_FOLIOS,
    assemble_all,
    assemble_edition,
    audit_dynamic_symmetry_structure,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
ED_DIR = REPO_ROOT / "resources" / EDITION_SLUG
DOC_BOOK = REPO_ROOT / "docsrc" / BOOK_DOCSRC


def _sha256_file(path: Path) -> str:
    """Return lowercase hexadecimal SHA-256 digest of ``path``."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _border_luma_median(png_path: Path) -> float:
    """Estimate median border grayscale luminance for polarity verification."""
    with Image.open(png_path) as im:
        gray = im.convert("L")
        w, h = gray.size
        bw = max(1, min(16, w // 12))
        bh = max(1, min(16, h // 12))
        strips = (
            gray.crop((0, 0, w, bh)),
            gray.crop((0, h - bh, w, h)),
            gray.crop((0, 0, bw, h)),
            gray.crop((w - bw, 0, w, h)),
        )
        hist = [0] * 256
        for strip in strips:
            sh = strip.histogram()
            for idx in range(256):
                hist[idx] += sh[idx]
        target = max(1, sum(hist) // 2)
        acc = 0
        for level, count in enumerate(hist):
            acc += count
            if acc >= target:
                return float(level)
        return 255.0


def test_folio_layer_manifests_and_known_blocked_folios() -> None:
    """Verify all 222 scans, 141 transcriptions, 41 honest blocked folios, and 247 graphics."""
    folios_dir = ED_DIR / "folios"
    smap = json.loads((ED_DIR / "structure_map.json").read_text(encoding="utf-8"))
    fmap = json.loads((ED_DIR / "folio_map.json").read_text(encoding="utf-8"))

    disk_scans = sorted(
        p.stem
        for p in folios_dir.glob("[0-9][0-9][0-9][0-9].png")
        if re.fullmatch(r"\d{4}", p.stem)
    )
    assert len(disk_scans) == 222
    assert smap["total_scans"] == 222
    assert set(smap["folios"].keys()) == set(disk_scans)
    assert set(fmap["folios"].keys()) == set(disk_scans)

    blocked_in_smap = sorted(
        fid for fid, info in smap["folios"].items() if info.get("status") == "blocked"
    )
    assert len(KNOWN_BLOCKED_FOLIOS) == 41
    assert blocked_in_smap == list(KNOWN_BLOCKED_FOLIOS)

    for fid in disk_scans:
        assert (folios_dir / f"{fid}.notes.rst").is_file(), f"Missing {fid}.notes.rst"
        assert (folios_dir / f"{fid}.json").is_file(), f"Missing {fid}.json"
        if smap["folios"][fid]["status"] == "transcribed":
            assert (folios_dir / f"{fid}.rst").is_file(), f"Missing {fid}.rst"

    audit = audit_dynamic_symmetry_structure(ED_DIR, smap=smap)
    assert audit["ok"] is True
    assert audit["total_scans"] == 222
    assert audit["transcribed_folios"] == 141
    assert audit["blocked_count"] == 41
    assert audit["blocked_folios"] == list(KNOWN_BLOCKED_FOLIOS)
    assert audit["skipped_folios"] == 40
    assert audit["total_graphics"] == 247
    assert audit["museum_plates"] == 16
    assert audit["inverted_diagrams"] == 231
    assert audit["unmapped_scans"] == []
    assert audit["missing_scans"] == []
    assert audit["missing_rst"] == []
    assert audit["stub_rst"] == []
    assert audit["missing_notes"] == []
    assert audit["missing_crops"] == []


def _copy_or_link_scan(src: str, dst: str) -> str:
    """Symlink large PNG scans in tmp_path while copying all text/JSON sources."""
    if src.endswith(".png"):
        os.symlink(src, dst)
        return dst
    return shutil.copy2(src, dst)


def test_assemble_dry_run_parity_and_invariants() -> None:
    """Dry-run assembly reports zero diffs, clean colophons, and polarity parity."""
    res = assemble_edition(REPO_ROOT, write=False)
    assert res["ok"] is True
    assert res["audit_ok"] is True
    assert res["diffs"] == []
    assert res["collections_count"] == 1
    assert res["units_count"] == 16
    assert res["museum_plates_total"] == 16
    assert res["inverted_diagrams_total"] == 231
    assert res["graphics_total"] == 247
    assert res["blocked_folios"] == list(KNOWN_BLOCKED_FOLIOS)

    res_all = assemble_all(REPO_ROOT, check=True)
    assert res_all["ok"] is True
    assert res_all["diffs"] == []

    # Preserve clean docsrc/sources/ state with zero _stats.rst.inc files
    assert list((REPO_ROOT / "docsrc" / "sources").rglob("_stats.rst.inc")) == []

    # Verify __init__.py stays free of assemble / photon_platform imports for CI safety
    init_txt = (REPO_ROOT / "src" / "geometor" / "hambidge" / "__init__.py").read_text(
        encoding="utf-8"
    )
    assert "assemble" not in init_txt
    assert "photon_platform" not in init_txt

    # Universal Book Root summary and zero inline .. folio:: directives anywhere
    assert (DOC_BOOK / "summary.rst").is_file()
    for rst_file in sorted(DOC_BOOK.rglob("*.rst")):
        txt = rst_file.read_text(encoding="utf-8")
        assert not re.search(r"^\s*\.\.\s+folio::", txt, flags=re.MULTILINE), (
            f"Unexpected inline .. folio:: directive in {rst_file}"
        )
        assert ".. figure::" not in txt, f"Unnormalized .. figure:: directive in {rst_file}"

    # Verify all 16 units have provenance colophons, balanced footnotes, and blocked notices
    smap = json.loads((ED_DIR / "structure_map.json").read_text(encoding="utf-8"))
    total_fn_refs = 0
    for unit in smap["units"]:
        slug = unit["slug"]
        unit_dir = DOC_BOOK / slug
        idx_txt = (unit_dir / "index.rst").read_text(encoding="utf-8")
        sum_txt = (unit_dir / "summary.rst").read_text(encoding="utf-8")
        notes_txt = (unit_dir / "notes.rst").read_text(encoding="utf-8")

        assert sum_txt.strip()
        assert ".. container:: provenance-colophon" in notes_txt
        assert "**Archival Provenance:**" in notes_txt
        assert "resources/dynamic_symmetry/folios" in notes_txt
        assert f"docsrc/{BOOK_DOCSRC}/{slug}" in notes_txt
        assert ".. list-table::" not in notes_txt

        refs = set(re.findall(r"\[#([A-Za-z0-9_]+)\]_", idx_txt))
        defs = set(re.findall(r"^\.\.\s+\[#([A-Za-z0-9_]+)\]", idx_txt, flags=re.MULTILINE))
        assert refs == defs, f"Footnote mismatch in {slug}: {refs ^ defs}"
        total_fn_refs += len(refs)

        # Every blocked folio inside a section emits a transparent archival witness notice
        for fid in unit["folios"]:
            if smap["folios"][fid]["status"] == "blocked":
                assert f"Archival Witness — Folio {fid}" in idx_txt
                assert f"folios/{fid}.png" in idx_txt
                assert f"folios/{fid}.notes.rst" in idx_txt

    assert total_fn_refs == 71

    # Spot-check healed cross-folio prose joins (hyphens, compounds, floating plates, italics)
    assert "the rectangle will be divided" in (DOC_BOOK / "ch_01" / "index.rst").read_text(
        encoding="utf-8"
    )
    assert "one-fourth of a root-four outside" in (DOC_BOOK / "ch_02" / "index.rst").read_text(
        encoding="utf-8"
    )
    assert "overall shape of this composition is a root-two rectangle" in (
        DOC_BOOK / "ch_02" / "index.rst"
    ).read_text(encoding="utf-8")
    assert "1.309 figure in the center of a square" in (
        DOC_BOOK / "ch_08" / "index.rst"
    ).read_text(encoding="utf-8")
    assert "Théorèmes et Problèmes de géométrie élémentaire" in (
        DOC_BOOK / "notes" / "index.rst"
    ).read_text(encoding="utf-8")

    # Verify true-tone museum photographs are NOT inverted, while line diagrams ARE inverted
    for slug, plate_name in (
        ("frontmatter", "0013.g1.png"),
        ("ch_04", "0068.g1.png"),
        ("ch_06", "0096.g1.png"),
    ):
        src_png = ED_DIR / "folios" / plate_name
        dst_png = DOC_BOOK / slug / plate_name
        assert dst_png.is_file()
        assert _sha256_file(dst_png) == _sha256_file(src_png), (
            f"Museum photograph should remain true-tone un-inverted: {dst_png}"
        )

    for slug, diag_name in (
        ("frontmatter", "0014.g1.png"),
        ("ch_01", "0030.g1.png"),
        ("ch_02", "0046.g1.png"),
    ):
        src_png = ED_DIR / "folios" / diag_name
        dst_png = DOC_BOOK / slug / diag_name
        assert dst_png.is_file()
        assert _border_luma_median(dst_png) < 30.0, f"Expected dark ground in {dst_png}"
        assert _border_luma_median(src_png) > 120.0, f"Raw crop should stay un-inverted: {src_png}"


def test_cold_rebuild_byte_for_byte_parity(tmp_path: Path) -> None:
    """Cold-assembling into tmp_path matches committed docsrc/dynamic_symmetry/ byte-for-byte."""
    dst_ed = tmp_path / "resources" / EDITION_SLUG
    shutil.copytree(ED_DIR, dst_ed, copy_function=_copy_or_link_scan)
    (tmp_path / "docsrc").mkdir()

    res = assemble_edition(tmp_path, write=True)
    assert res["ok"] is True
    assert res["audit_ok"] is True
    assert res["diffs"] == []
    assert res["units_count"] == 16
    assert res["graphics_total"] == 247

    rebuilt_codex = tmp_path / "docsrc" / BOOK_DOCSRC
    rebuilt_files = sorted(
        p.relative_to(rebuilt_codex).as_posix() for p in rebuilt_codex.rglob("*") if p.is_file()
    )
    committed_files = sorted(
        p.relative_to(DOC_BOOK).as_posix() for p in DOC_BOOK.rglob("*") if p.is_file()
    )
    assert rebuilt_files == committed_files, (
        f"File inventory mismatch: "
        f"only_rebuilt={sorted(set(rebuilt_files) - set(committed_files))[:10]}, "
        f"only_committed={sorted(set(committed_files) - set(rebuilt_files))[:10]}"
    )

    mismatches = [
        rel
        for rel in rebuilt_files
        if _sha256_file(rebuilt_codex / rel) != _sha256_file(DOC_BOOK / rel)
    ]
    assert mismatches == [], f"Byte-level mismatches on cold rebuild: {mismatches[:10]}"

    chk = assemble_edition(tmp_path, check=True)
    assert chk["ok"] is True
    assert chk["diffs"] == []
