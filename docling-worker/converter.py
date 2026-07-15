#!/usr/bin/env python3
"""Batch document parser built on Docling.

Usage:
    python3 converter.py <folder> [--out DIR] [--audio] [--no-ocr]

Recursively finds every Docling-supported document in <folder> (mixed formats
are fine) and converts each one. Produces a single, self-contained output
folder (default: outputs/<source-folder-name>/):

    README.md   one section per input document, in folder order
    assets/     every extracted image from every document (shared)

Programmatic use (used by app.py in the pipeline):
    from converter import convert_to_markdown
    markdown_text = convert_to_markdown("downloaded_2104049_1.pdf")
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from docling.datamodel.base_models import FormatToExtensions, InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions
from docling.document_converter import (
    DocumentConverter,
    ImageFormatOption,
    PdfFormatOption,
)
from docling_core.types.doc import ImageRefMode


@contextmanager
def _chdir(path: Path):
    prev = Path.cwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(prev)


@dataclass
class ParsedItem:
    name: str
    kind: str
    markdown: str = ""
    parsed_text: str = ""
    image_refs: list[str] = field(default_factory=list)
    error: str = ""


@dataclass
class Summary:
    out_root: Path
    ok: int = 0
    fail: int = 0
    items: list[ParsedItem] = field(default_factory=list)


class DoclingBatchParser:
    AUDIO_FORMATS = {InputFormat.AUDIO}

    EXT_TO_FORMAT: dict[str, InputFormat] = {}
    for _fmt, _exts in FormatToExtensions.items():
        for _ext in _exts:
            EXT_TO_FORMAT.setdefault(_ext.lower(), _fmt)
    del _fmt, _exts, _ext

    def __init__(self, out_root: str | Path, *, do_ocr: bool = False,
                 include_audio: bool = False, images_scale: float = 2.0):
        # NOTE: do_ocr defaults to False here -- the OCR engine is unreliable
        # in this minimal Docker container (missing onnxruntime setup).
        # Flip to True locally if you have a working OCR install.
        self.out_root = Path(out_root).resolve()
        self.do_ocr = do_ocr
        self.include_audio = include_audio
        self.images_scale = images_scale
        self._converter: DocumentConverter | None = None

    @classmethod
    def format_of(cls, path: Path) -> InputFormat | None:
        name = path.name.lower()
        ext = next((e for e in cls.EXT_TO_FORMAT if name.endswith("." + e)), None)
        return cls.EXT_TO_FORMAT[ext] if ext else None

    @staticmethod
    def markdown_text_only(md: str) -> str:
        lines = []
        for line in md.splitlines():
            s = line.strip()
            if not s:
                continue
            if s.startswith("![") and s.endswith(")"):
                continue
            lines.append(s)
        return "\n".join(lines).strip()

    @staticmethod
    def image_refs(md: str) -> list[str]:
        return re.findall(r"!\[[^\]]*\]\(([^)]+)\)", md)

    @property
    def converter(self) -> DocumentConverter:
        if self._converter is None:
            self._converter = self._build_converter()
        return self._converter

    def _build_converter(self) -> DocumentConverter:
        pdf_opts = PdfPipelineOptions()
        pdf_opts.images_scale = self.images_scale
        pdf_opts.generate_page_images = True
        pdf_opts.generate_picture_images = True
        pdf_opts.do_ocr = self.do_ocr
        pdf_opts.do_table_structure = True

        fmt_options = {
            InputFormat.PDF: PdfFormatOption(pipeline_options=pdf_opts),
            InputFormat.IMAGE: ImageFormatOption(pipeline_options=pdf_opts),
        }
        allowed = [f for f in InputFormat
                   if f not in self.AUDIO_FORMATS or self.include_audio]
        return DocumentConverter(allowed_formats=allowed, format_options=fmt_options)

    def discover(self, folder: Path) -> list[Path]:
        files: list[Path] = []
        for p in sorted(folder.rglob("*")):
            if not p.is_file():
                continue
            fmt = self.format_of(p)
            if fmt is None:
                continue
            if fmt in self.AUDIO_FORMATS and not self.include_audio:
                continue
            files.append(p)
        return files

    def _render_markdown(self, doc, index: int,
                          image_mode: ImageRefMode = ImageRefMode.REFERENCED) -> str:
        """image_mode controls how pictures show up in the returned markdown:
        - REFERENCED (default, used by the CLI/batch folder mode): pictures
          are saved as separate files under assets/ and linked by relative
          path. Good for a local README you'll browse on disk.
        - EMBEDDED (used by the web pipeline, see convert_to_markdown below):
          pictures are inlined as base64 data URIs directly in the markdown
          string, so they render immediately in a browser with no separate
          file server needed.

        IMPORTANT: artifacts_dir must only be passed in REFERENCED mode.
        Passing it alongside image_mode=EMBEDDED confuses Docling's image
        resolution (it tries to reconcile "write to disk" and "inline as
        base64" at once) and results in picture items being rendered as a
        bare "Image" placeholder with no data at all. In EMBEDDED mode we
        omit artifacts_dir entirely so images can only resolve to base64."""
        with _chdir(self.out_root):
            tmp = Path(f".__scratch_{index}.md")
            if image_mode == ImageRefMode.EMBEDDED:
                doc.save_as_markdown(tmp, image_mode=image_mode)
            else:
                doc.save_as_markdown(tmp, artifacts_dir=Path("assets"),
                                     image_mode=image_mode)
            md = tmp.read_text()
            tmp.unlink()
        return md

    def parse_folder(self, folder: str | Path, *, verbose: bool = True) -> Summary:
        folder = Path(folder)
        if not folder.is_dir():
            raise NotADirectoryError(f"{folder} is not a folder")

        self.out_root.mkdir(parents=True, exist_ok=True)
        (self.out_root / "assets").mkdir(exist_ok=True)

        files = self.discover(folder)
        summary = Summary(out_root=self.out_root)
        if not files:
            if verbose:
                print(f"No supported documents found under {folder}")
            self._write_readme(summary.items)
            return summary

        if verbose:
            print(f"Found {len(files)} document(s). Output -> {self.out_root}\n")

        results = self.converter.convert_all(files, raises_on_error=False)

        for i, (src, res) in enumerate(zip(files, results)):
            item = self._handle_result(src, res, i)
            summary.items.append(item)
            if item.kind == "failed":
                summary.fail += 1
                if verbose:
                    print(f"  [FAIL] {src.name}: {item.error}")
            else:
                summary.ok += 1
                if verbose:
                    doc = res.document
                    print(f"  [ OK ] {src.name}  (pages={len(doc.pages)}, "
                          f"pictures={len(doc.pictures)}, tables={len(doc.tables)})")

        self._write_readme(summary.items)
        if verbose:
            print(f"\nDone: {summary.ok} succeeded, {summary.fail} failed.")
            print(f"README: {self.out_root / 'README.md'}")
            print(f"Assets: {self.out_root / 'assets'}")
        return summary

    def parse_single_file(self, path: str | Path, *,
                           embed_images: bool = False) -> ParsedItem:
        """Convert exactly one file (used by the FastAPI pipeline).

        embed_images=True makes returned markdown fully self-contained
        (base64 data URIs instead of assets/ file paths) -- use this when
        the markdown will be shown somewhere that can't reach the
        container's filesystem, e.g. a browser via the API."""
        src = Path(path)
        self.out_root.mkdir(parents=True, exist_ok=True)
        (self.out_root / "assets").mkdir(exist_ok=True)

        results = list(self.converter.convert_all([src], raises_on_error=False))
        res = results[0]
        image_mode = ImageRefMode.EMBEDDED if embed_images else ImageRefMode.REFERENCED
        return self._handle_result(src, res, 0, image_mode=image_mode)

    def _handle_result(self, src: Path, res, index: int,
                        image_mode: ImageRefMode = ImageRefMode.REFERENCED) -> ParsedItem:
        status_name = getattr(getattr(res, "status", None), "name", "")
        doc = getattr(res, "document", None)
        if doc is None or status_name in ("FAILURE", "SKIPPED"):
            errs = [str(e) for e in getattr(res, "errors", []) or []]
            return ParsedItem(name=src.name, kind="failed",
                              error=errs[0] if errs else "no document produced")

        md = self._render_markdown(doc, index, image_mode=image_mode)
        is_image = self.format_of(src) is InputFormat.IMAGE
        return ParsedItem(
            name=src.name,
            kind="image" if is_image else "doc",
            markdown=md,
            parsed_text=self.markdown_text_only(md),
            image_refs=self.image_refs(md),
        )

    def _write_readme(self, items: list[ParsedItem]) -> None:
        parts = ["# Parsed documents\n",
                 f"Docling output for {len(items)} file(s). "
                 "Each section below is one input document; "
                 "all images live in `./assets`.\n"]
        for it in items:
            parts.append(f"\n---\n\n## {it.name}\n")
            if it.kind == "failed":
                parts.append(f"\n> ⚠️ Could not be parsed: {it.error}\n")
            elif it.kind == "image":
                for ref in it.image_refs:
                    parts.append(f"\n![{it.name}]({ref})\n")
                    parts.append(f"\n`{ref}`\n")
                if it.parsed_text:
                    parts.append("\n**Parsed text:**\n")
                    parts.append("\n" + it.parsed_text + "\n")
                else:
                    parts.append("\n_(no parsable text found in image)_\n")
            else:
                parts.append("\n" + it.markdown.strip() + "\n")

        (self.out_root / "README.md").write_text("".join(parts))


# ---------------------------------------------------------------------------
# Pipeline integration: used by app.py (MinIO webhook -> convert -> synthesize)
# ---------------------------------------------------------------------------
_pipeline_parser = DoclingBatchParser("outputs/pipeline", do_ocr=False)


def convert_to_markdown(input_path: str) -> str:
    """
    Convert a single PDF/PPTX/DOCX to Markdown text using Docling.
    Images are embedded directly in the markdown as base64 data URIs
    (not written to assets/ on disk), so the result is fully
    self-contained and renders correctly in a browser (e.g. the frontend's
    "Converted Document" view) with no extra image-serving endpoint needed.
    """
    item = _pipeline_parser.parse_single_file(input_path, embed_images=True)
    if item.kind == "failed":
        raise RuntimeError(f"Docling failed to parse {input_path}: {item.error}")
    return item.markdown


def convert_files_to_markdown(
    input_paths: list[str],
    filenames: list[str] | None = None,
) -> str:
    """
    Convert several files at once and return ONE combined markdown string.

    Each file becomes its own section in the output, separated by an H2
    heading with the original filename. If one file fails, we substitute
    an inline error note instead of aborting the whole batch -- the user
    still gets the readable content from the other files plus a clear
    marker for the broken one.

    Images from every file are embedded as base64 data URIs (same as the
    single-file path) so the combined result is fully self-contained and
    renders in the browser without any extra file-serving endpoint.
    """
    if not input_paths:
        raise ValueError("convert_files_to_markdown requires at least one file")
    if filenames is None:
        filenames = [Path(p).name for p in input_paths]
    if len(filenames) != len(input_paths):
        raise ValueError("filenames must match input_paths length")

    sections: list[str] = []
    for path, name in zip(input_paths, filenames):
        try:
            item = _pipeline_parser.parse_single_file(path, embed_images=True)
        except Exception as exc:  # pragma: no cover - defensive
            sections.append(f"## {name}\n\n_Conversion failed: {exc}_\n")
            continue
        if item.kind == "failed":
            sections.append(f"## {name}\n\n_Could not be parsed: {item.error}_\n")
            continue
        body = item.markdown.strip() or "_(no content extracted)_"
        sections.append(f"## {name}\n\n{body}\n")

    # Two newlines between sections -> blank line -> renders as separate
    # blocks in CommonMark.
    return "\n\n".join(sections).strip() + "\n"


# ---------------------------------------------------------------------------
# CLI usage (batch mode): python3 converter.py <folder> [--out DIR] [--no-ocr]
# ---------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Batch-parse a folder with Docling.")
    ap.add_argument("folder", type=Path, help="folder to scan (recursively)")
    ap.add_argument("--out", type=Path, default=None,
                    help="output root (default: outputs/<source-folder-name>)")
    ap.add_argument("--audio", action="store_true",
                    help="also process audio/video files (needs ASR model download)")
    ap.add_argument("--no-ocr", action="store_true",
                    help="disable OCR for PDFs/images (faster, digital-text only)")
    args = ap.parse_args(argv)

    if not args.folder.is_dir():
        print(f"error: {args.folder} is not a folder", file=sys.stderr)
        return 2

    out_root = args.out or (Path("outputs") / args.folder.resolve().name)
    parser = DoclingBatchParser(out_root, do_ocr=not args.no_ocr,
                                include_audio=args.audio)
    summary = parser.parse_folder(args.folder)
    return 0 if summary.fail == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())