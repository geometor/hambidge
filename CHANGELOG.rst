=========
changelog
=========

0.2.0 (2026-12-07)
------------------

- **Complete 1920 Yale Archival Scan Corpus & Deterministic Assembly (``geometor.hambidge.assemble``)**: Ingested all 222 archival 300-DPI scans of Jay Hambidge's *Dynamic Symmetry: The Greek Vase* (New Haven: Yale University Press, 1920; ``ia:dynamicsymmetryg00hamb``), vision-transcribed 141/182 content folios (honestly flagging 41 recitation-blocked folios with archival witness notices), normalized all 247 cropped figures (16 museum halftone vase photographs preserved in true tone ``invert_png: false`` + 231 black-and-white geometric diagrams dark-inverted via ``invert_archival_plate``), and deterministically assembled all 16 canonical sections (``frontmatter``, ``foreword``, ``ch_01``–``ch_12``, ``notes``, ``backmatter`` — 3 synchronized tracks with universal ``summary.rst``, compact ``provenance-colophon`` notes, and ``.. collection::`` navigation) directly from ``resources/dynamic_symmetry/``.
- Enforced verbatim 1920 Yale primary-source title parity (including full Chapter Six title *A Brygos Kantharos and Other Pottery Examples of Similar Rectangle Shapes*), retired the 4 legacy thematic stub pages while preserving all Sphinx cross-reference anchors, cleaned ``docsrc/sources/`` (zero ``_stats.rst.inc``), and added full cold-rebuild byte-for-byte parity & title-parity tests (``tests/test_assemble.py``, ``tests/test_title_parity.py``).

0.1.0 (2026-11-15)
------------------

- Initialize ``geometor.hambidge`` (codex archetype): the theorist of design whose Dynamic Symmetry uncovered root rectangles, whirling squares, and commensurable area proportions in Greek art and phyllotaxis.
