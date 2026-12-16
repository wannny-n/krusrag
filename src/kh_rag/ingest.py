"""Deterministic, provenance-preserving ingestion of the supplied KH documents.

No LLM is used here. Uncertain tables and OCR gaps are explicitly quarantined.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import unicodedata
import zipfile
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree as ET

MAX_CHARS = 900


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFC", text)
    text = re.sub(r"([А-Яа-яA-Za-z])[-\u00ad]\s*\n\s*([а-яa-z])", r"\1\2", text)
    text = text.replace("\u00ad", "")
    return "\n".join(re.sub(r"[ \t\xa0]+", " ", s).strip() for s in text.splitlines()).strip()


def split_text(text: str, limit: int = MAX_CHARS):
    """Split at paragraph/sentence/word boundaries, never truncate source text."""
    text = normalize(text)
    while len(text) > limit:
        split = max(text.rfind("\n", limit // 2, limit), text.rfind(". ", limit // 2, limit))
        if split < limit // 2:
            split = text.rfind(" ", limit // 2, limit)
        if split < limit // 2:
            split = limit
        yield text[:split].strip()
        text = text[split:].strip()
    if text:
        yield text


def metadata(path: Path, root: Path) -> dict:
    rel = path.relative_to(root)
    priority = 99
    # Closest numbered path component wins (02_* subfolders inherit correctly).
    for part in reversed(rel.parts):
        found = re.match(r"^(\d+)_", part)
        if found:
            priority = int(found.group(1))
            break
    collection = "frontend" if "02_KH_Frontend" in rel.parts else "knowledge"
    status, product = "active", "engineering"
    if collection == "frontend":
        product = "krus_heat"
        if 5 <= priority <= 13:
            status, product = "reference", "competitor"
        elif priority == 15:
            status = "historical"
        elif priority in {16, 17}:
            status = "draft"
        elif priority not in {0, 1, 18}:
            status = "reference"
    return {
        "document_id": hashlib.sha256(path.read_bytes()).hexdigest()[:20],
        "title": path.stem, "source_path": str(path.resolve()), "priority": priority,
        "collection": collection, "status": status, "product": product,
    }


def text_quality(text: str) -> float:
    if not text.strip():
        return 0.0
    if ('■' in text and re.search(r'формул|[=<>]',text,re.I)) or '<?' in text:
        return .25
    bad = text.count("\ufffd") + sum(0xE000 <= ord(c) <= 0xF8FF for c in text)
    if bad > max(2, len(text) * .01):
        return .25
    if sum(c.isalpha() for c in text) < 15:
        return .4
    return .95


class Ingestor:
    def __init__(self, root: Path, output: Path, reports: Path):
        self.root, self.output, self.reports = root.resolve(), output, reports
        self.chunks, self.documents = [], []
        self.output.mkdir(parents=True, exist_ok=True)
        self.reports.mkdir(parents=True, exist_ok=True)
        self.extracted = self.output / "extracted"
        self.extracted.mkdir(exist_ok=True)

    def emit(self, meta, text, page=None, section="", kind="text", quality=None, review=False):
        quality = text_quality(text) if quality is None else quality
        for i, part in enumerate(split_text(text)):
            if not part:
                continue
            data = dict(meta, text=part, page=page, section=section, kind=kind, quality=quality)
            if review or quality < .65:
                data["status"] = "needs_review"
            identity = f'{meta["source_path"]}|{page}|{section}|{kind}|{i}|{part}'
            data["id"] = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]
            self.chunks.append(data)

    def pdf(self, path, meta, doc):
        import pymupdf as fitz
        pdf = fitz.open(path)
        doc["page_count"] = len(pdf)
        raw_pages = []
        for number, page in enumerate(pdf, 1):
            raw = normalize(page.get_text("text", sort=True))
            raw_pages.append(f"\n--- PAGE {number} ---\n{raw}")
            if sum(c.isalpha() for c in raw) < 80:
                doc["low_text_pages"].append(number)
                # Covers/diagrams may also trigger this heuristic: do not claim all are scans.
                if raw:
                    self.emit(meta, raw, number, "Мало извлечённого текста; проверить изображение", review=True)
                continue
            tables = []
            try:
                drawings = page.get_drawings()
                if len(drawings) >= 4:
                    finder = page.find_tables(paths=drawings, strategy="lines_strict")
                    for table in finder.tables:
                        if table.row_count >= 2 and table.col_count >= 2:
                            tables.append((fitz.Rect(table.bbox), table.extract()))
            except Exception as exc:
                doc["warnings"].append(f"page {number}: table extraction: {type(exc).__name__}")
            for ti, (_, rows) in enumerate(tables, 1):
                doc["table_count"] += 1
                # Preserve raw column alignment without inventing merged-cell semantics.
                header = [normalize(str(x or "")) for x in rows[0]]
                header_text = " | ".join(f"C{i+1}: {v or '[пусто]'}" for i, v in enumerate(header))
                for ri, row in enumerate(rows[1:], 2):
                    cells = " | ".join(f"C{i+1}: {normalize(str(x or '')) or '[пусто]'}" for i, x in enumerate(row))
                    self.emit(meta, f"Заголовок исходной таблицы: {header_text}\nСтрока {ri}: {cells}",
                              number, f"Таблица {ti}; строка {ri}; заголовки требуют сверки", "table", .55, True)
            # Exclude table rectangles from prose to avoid confident duplicate numbers.
            outside = []
            for block in page.get_text("dict", sort=True)["blocks"]:
                if block.get("type") != 0:
                    continue
                for line in block.get("lines", []):
                    rect = fitz.Rect(line["bbox"])
                    if any(rect.intersects(box) for box, _ in tables):
                        continue
                    outside.append("".join(span["text"] for span in line["spans"]))
            text = normalize("\n".join(outside))
            # Flattened numerical grids without detectable borders are not trustworthy prose.
            for pi, part in enumerate(split_text(text), 1):
                lines = part.splitlines()
                numeric_lines = sum(bool(re.fullmatch(r"[\d\s.,°%+/−–—()\-]+", line)) for line in lines if line)
                suspicious = numeric_lines >= 4 and numeric_lines / max(1, len(lines)) > .2
                self.emit(meta, part, number, f"Страница {number}; фрагмент {pi}", review=suspicious)
        pdf.close()
        (self.extracted / f'{meta["document_id"]}.txt').write_text("\n".join(raw_pages), encoding="utf-8")
        if doc["low_text_pages"]:
            doc["warnings"].append("Low-text pages need visual triage/OCR; not indexed as trusted evidence.")

    def docx(self, path, meta, doc):
        from docx import Document
        from docx.oxml.ns import qn
        from docx.text.paragraph import Paragraph
        from docx.table import Table
        document = Document(path)
        section = "Начало документа"
        paragraph = 0
        for element in document.element.body:
            if element.tag == qn("w:p"):
                p = Paragraph(element, document)
                paragraph += 1
                if p.style and (p.style.name.lower().startswith("heading") or "заголовок" in p.style.name.lower()):
                    section = normalize(p.text)
                if p.text.strip():
                    self.emit(meta, p.text, section=f"{section}; абзац {paragraph}")
            elif element.tag == qn("w:tbl"):
                table = Table(element, document)
                rows = [[normalize(c.text) for c in row.cells] for row in table.rows]
                doc["table_count"] += 1
                if not rows:
                    continue
                header = rows[0]
                simple = len(set(header)) == len(header) and all(header) and all(sum(c.isalpha() for c in h) >= 2 for h in header)
                for ri, row in enumerate(rows[1:], 2):
                    text = "\n".join(f"{header[i] or 'Столбец '+str(i+1)}: {v}" for i, v in enumerate(row))
                    self.emit(meta, text, section=f"{section}; таблица {doc['table_count']}; строка {ri}", kind="table",
                              quality=.85 if simple else .55, review=not simple)
        doc["warnings"].append("DOCX page numbers unavailable; paragraph/table locators retained.")

    def xlsx(self, path, meta, doc):
        from openpyxl import load_workbook
        from openpyxl.utils import get_column_letter
        values = load_workbook(path, data_only=True, read_only=False)
        formulas = load_workbook(path, data_only=False, read_only=False)
        doc["sheet_count"] = len(values.worksheets)
        for sheet in values:
            formula_sheet = formulas[sheet.title]
            # Explicit coordinate records preserve irregular/multi-row headers verbatim.
            rows = [(i, [cell.value for cell in row]) for i, row in enumerate(sheet.iter_rows(), 1)
                    if any(cell.value is not None for cell in row)]
            if not rows:
                continue
            candidates = [(i, row) for i, row in rows[:20] if sum(v is not None for v in row) >= 2]
            header_i, header = candidates[0] if candidates else rows[0]
            # A header must have meaningful distinct text across all nonempty columns.
            nonempty = [str(x).strip() for x in header if x is not None]
            simple = len(nonempty) >= 2 and len(nonempty) == len(set(nonempty)) and all(any(c.isalpha() for c in h) for h in nonempty)
            merged = list(sheet.merged_cells.ranges)
            if any(r.min_row <= header_i <= r.max_row and r.min_col != r.max_col for r in merged):
                simple = False
            doc["table_count"] += 1
            catalog = sheet.title == "KrusCatalog" and path.name.startswith("02_")
            if catalog:
                # This workbook has explicitly merged row 1 group headers and row 2 temperatures.
                header = []
                for ci in range(1, sheet.max_column + 1):
                    labels = []
                    for hi in (1, 2):
                        cell = sheet.cell(hi, ci)
                        value = cell.value
                        if value is None:
                            for merged_range in merged:
                                if cell.coordinate in merged_range:
                                    value = sheet.cell(merged_range.min_row, merged_range.min_col).value
                                    break
                        if value is not None and str(value) not in labels:
                            labels.append(str(value))
                    header.append("; ".join(labels))
                header_i, simple = 3, True
            for row_i, row in rows:
                is_field_header = meta["collection"] == "frontend" and str(row[0]).startswith("№")
                if is_field_header:
                    for ci, value in enumerate(row, 1):
                        if value is not None and re.search(r"[А-Яа-я]", str(value)):
                            self.emit(meta, f'В лайнлисте на листе «{sheet.title}» есть поле «{value}».',
                                      section=f"Лист {sheet.title}; ячейка {get_column_letter(ci)}{row_i}; заголовок поля",
                                      kind="table", quality=.95)
                cells = []
                missing_formula = False
                for col_i, value in enumerate(row, 1):
                    coord = f"{get_column_letter(col_i)}{row_i}"
                    original = formula_sheet.cell(row_i, col_i)
                    if original.data_type == "f" and value is None:
                        value = "[формула без сохранённого результата]"
                        missing_formula = True
                    if value is None:
                        continue
                    label = str(header[col_i-1]).strip() if simple and col_i <= len(header) and header[col_i-1] is not None and row_i > header_i else coord
                    cells.append(f"{label} ({coord}): {value}")
                review = missing_formula or (not simple and row_i > header_i)
                if meta["collection"] == "frontend":
                    # Preserve implementation/example rows for audit without treating XML aliases as UI facts.
                    review = True
                if catalog and row_i <= 3:
                    review = True
                identity = str(row[0] or "") if catalog else ""
                prefix = f"Лист: {sheet.title}. Строка: {row_i}." + (f" Кабель: {identity}." if identity else "")
                group = []
                for cell_text in cells:
                    if group and len("\n".join(group)) + len(cell_text) > 650:
                        self.emit(meta, prefix + "\n" + "\n".join(group), section=f"Лист {sheet.title}; строка {row_i}",
                                  kind="table", quality=.55 if review else .9, review=review)
                        group = []
                    group.append(cell_text)
                if group:
                    self.emit(meta, prefix + "\n" + "\n".join(group), section=f"Лист {sheet.title}; строка {row_i}",
                              kind="table", quality=.55 if review else .9, review=review)
            if not simple:
                doc["warnings"].append(f"Sheet {sheet.title}: irregular/merged headers, rows quarantined for review.")
        values.close()
        formulas.close()

    def pptx(self, path, meta, doc):
        ns = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main"}
        with zipfile.ZipFile(path) as archive:
            slides = sorted((n for n in archive.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
                            key=lambda n: int(re.search(r"slide(\d+)\.xml", n).group(1)))
            doc["page_count"] = len(slides)
            for si, name in enumerate(slides, 1):
                xml = ET.fromstring(archive.read(name))
                text = "\n".join("".join(p.itertext()) for p in xml.findall(".//a:t", ns))
                self.emit(meta, text, si, f"Слайд {si}", quality=.75)
        doc["warnings"].append("PPTX text only; diagrams/screenshots not interpreted.")

    def run(self):
        # Inspection may contain unrelated diagnostics; only these two roots are sources.
        paths = sorted(p for name in ("00_KH_BaseData", "02_KH_Frontend")
                       for p in (self.root / name).rglob("*") if p.is_file())
        for index, path in enumerate(paths, 1):
            meta = metadata(path, self.root)
            doc = dict(meta, extension=path.suffix.lower(), extraction_status="complete", reason="",
                       page_count=None, chunk_count=0, table_count=0, low_text_pages=[], warnings=[])
            before = len(self.chunks)
            try:
                ext = path.suffix.lower()
                if ext == ".pdf":
                    self.pdf(path, meta, doc)
                elif ext == ".docx":
                    self.docx(path, meta, doc)
                elif ext == ".xlsx":
                    self.xlsx(path, meta, doc)
                elif ext == ".pptx":
                    self.pptx(path, meta, doc)
                elif ext == ".txt":
                    data = path.read_bytes()
                    try:
                        text = data.decode("utf-8-sig")
                    except UnicodeDecodeError:
                        text = data.decode("cp1251")
                    self.emit(meta, text, section="Текстовый документ")
                elif ext == ".doc":
                    lo = shutil.which("soffice")
                    if lo:
                        target = self.extracted / "legacy"
                        target.mkdir(exist_ok=True)
                        subprocess.run([lo, "--headless", "--convert-to", "docx", "--outdir", str(target), str(path)],
                                       check=True, timeout=90, capture_output=True)
                        self.docx(target / (path.stem + ".docx"), meta, doc)
                    else:
                        doc.update(extraction_status="unsupported_pending", reason="Legacy DOC: LibreOffice unavailable; conversion required.")
                elif path.name.lower() == "thumbs.db":
                    doc.update(extraction_status="ignored", reason="Windows thumbnail cache; not a knowledge source.")
                else:
                    doc.update(extraction_status="unsupported_pending", reason=f"Unsupported extension: {ext}")
            except Exception as exc:
                doc.update(extraction_status="error", reason=f"{type(exc).__name__}: {exc}")
            added = self.chunks[before:]
            doc["chunk_count"] = len(added)
            doc["review_chunk_count"] = sum(c["status"] == "needs_review" for c in added)
            if doc["extraction_status"] == "complete" and (doc["low_text_pages"] or doc["review_chunk_count"]):
                doc["extraction_status"] = "partial_review"
            if doc["extraction_status"] == "complete" and not added:
                doc.update(extraction_status="empty_pending", reason="No usable text extracted.")
            self.documents.append(doc)
            print(f"[{index}/{len(paths)}] {path.name}: {doc['extraction_status']}; chunks={len(added)}", flush=True)
            # Persist progress manifest even when a later document fails/interruption occurs.
            (self.reports / "ingestion_progress.json").write_text(json.dumps(self.documents, ensure_ascii=False, indent=2), encoding="utf-8")
        # Exact within-source duplicate chunks may arise from extraction; deduplicate by stable ID.
        self.chunks = list({c["id"]: c for c in self.chunks}.values())
        with (self.output / "corpus.jsonl").open("w", encoding="utf-8") as out:
            for chunk in self.chunks:
                out.write(json.dumps(chunk, ensure_ascii=False) + "\n")
        (self.output / "documents.json").write_text(json.dumps(self.documents, ensure_ascii=False, indent=2), encoding="utf-8")
        report = {
            "documents": len(self.documents), "chunks": len(self.chunks),
            "extraction_status": dict(Counter(d["extraction_status"] for d in self.documents)),
            "chunk_status": dict(Counter(c["status"] for c in self.chunks)),
            "chunk_kind": dict(Counter(c["kind"] for c in self.chunks)),
            "pdf_pages": sum(d["page_count"] or 0 for d in self.documents if d["extension"] == ".pdf"),
            "low_text_pdf_pages": sum(len(d["low_text_pages"]) for d in self.documents),
            "max_chunk_characters": max(map(lambda c: len(c["text"]), self.chunks), default=0),
            "limitations": ["No OCR run: low-text pages need triage; covers are included in this heuristic.",
                "PDF table semantics require verification; table rows are quarantined.",
                "DOCX has section/paragraph references, not page numbers.",
                "Historical/draft/competitor materials must not answer current KRUS-HEAT navigation.",
                "Architecture documents describe workflows, not exhaustive UI button labels."]}
        (self.reports / "ingestion_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
        return report
