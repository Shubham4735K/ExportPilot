"""Make every corpus PDF text-searchable, without touching data/corpus/.

For each PDF under data/corpus/ (recursive):
  - text check: first 3 pages via pdfplumber; > 50 non-whitespace chars => "has text"
  - has text  -> copied unchanged to data/corpus_ocr/<same relative path>
  - no text   -> ocrmypdf --skip-text --deskew --rotate-pages -l eng+hin  (falls back to -l eng
                 if Tesseract has no Hindi data, and says so in the log)
  - already present in data/corpus_ocr/ -> skipped (safe to re-run); its log row from the run that
    produced it is carried over (status "skipped_exists" only if that history is unknown)
Outputs are written to a temp file and renamed, so a crash never leaves a half-written PDF
that a re-run would treat as done.

Log: ocr_log.csv (repo root), rewritten each run: file, had_text, ocr_run, status, error

Usage:  python scripts/ocr_corpus.py
"""

from __future__ import annotations

import csv
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "data" / "corpus"
DST = ROOT / "data" / "corpus_ocr"
LOG = ROOT / "ocr_log.csv"
TEXT_PAGES = 3
TEXT_MIN_CHARS = 50
OCR_TIMEOUT_S = 1800
WINDOWS_TESSERACT = Path(r"C:\Program Files\Tesseract-OCR")


def find_tesseract() -> str | None:
    exe = shutil.which("tesseract")
    if exe:
        return exe
    candidate = WINDOWS_TESSERACT / "tesseract.exe"
    if candidate.exists():
        # ocrmypdf looks tesseract up on PATH, so expose the default install dir to child processes.
        os.environ["PATH"] = f"{WINDOWS_TESSERACT}{os.pathsep}{os.environ.get('PATH', '')}"
        return str(candidate)
    return None


def ocrmypdf_cmd() -> list[str] | None:
    exe = shutil.which("ocrmypdf")
    if exe:
        return [exe]
    probe = subprocess.run([sys.executable, "-m", "ocrmypdf", "--version"], capture_output=True, text=True)
    return [sys.executable, "-m", "ocrmypdf"] if probe.returncode == 0 else None


def tesseract_langs(tesseract: str) -> set[str]:
    out = subprocess.run([tesseract, "--list-langs"], capture_output=True, text=True)
    lines = (out.stdout + out.stderr).splitlines()
    return {ln.strip() for ln in lines if ln.strip() and " " not in ln.strip()}


def has_text(pdf: Path) -> bool:
    import pdfplumber

    chars = 0
    with pdfplumber.open(pdf) as doc:
        for page in doc.pages[:TEXT_PAGES]:
            chars += len("".join((page.extract_text() or "").split()))
            if chars > TEXT_MIN_CHARS:
                return True
    return False


def run_ocr(cmd: list[str], src: Path, out: Path, lang: str) -> tuple[bool, str]:
    args = [*cmd, "--skip-text", "--deskew", "--rotate-pages", "-l", lang, str(src), str(out)]
    try:
        proc = subprocess.run(args, capture_output=True, text=True, timeout=OCR_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return False, f"ocrmypdf timed out after {OCR_TIMEOUT_S}s"
    if proc.returncode == 0:
        return True, ""
    tail = " | ".join(proc.stderr.strip().splitlines()[-3:])
    return False, f"ocrmypdf exit {proc.returncode}: {tail}"


def main() -> int:
    try:
        import pdfplumber  # noqa: F401
    except ImportError:
        print("pdfplumber is not installed:  python -m pip install pdfplumber", file=sys.stderr)
        return 1
    if not SRC.is_dir():
        print(f"Corpus folder not found: {SRC}", file=sys.stderr)
        return 1

    tesseract = find_tesseract()
    ocr_cmd = ocrmypdf_cmd()
    langs = tesseract_langs(tesseract) if tesseract else set()
    lang = "eng+hin" if "hin" in langs else "eng"
    lang_note = "" if lang == "eng+hin" else "Hindi language data missing; used -l eng"
    ocr_ready = bool(tesseract and ocr_cmd and "eng" in langs)
    if not ocr_ready:
        missing = [n for n, ok in (("tesseract", tesseract), ("ocrmypdf", ocr_cmd)) if not ok]
        if tesseract and "eng" not in langs:
            missing.append("tesseract 'eng' language data")
        print(f"WARNING: OCR unavailable ({', '.join(missing)}). Text PDFs will still be copied; "
              "scanned PDFs will be logged as failed and retried on the next run.", file=sys.stderr)
    elif lang_note:
        print(f"NOTE: {lang_note}", file=sys.stderr)

    # Keep results from earlier runs so skipped files don't lose their history in the rewritten log.
    previous: dict[str, dict[str, str]] = {}
    if LOG.exists():
        with LOG.open(newline="", encoding="utf-8") as fh:
            previous = {r["file"]: r for r in csv.DictReader(fh)}

    rows: list[dict[str, str]] = []
    skipped = 0
    pdfs = sorted(p for p in SRC.rglob("*") if p.is_file() and p.suffix.lower() == ".pdf")
    for src in pdfs:
        rel = src.relative_to(SRC)
        dst = DST / rel
        row = {"file": rel.as_posix(), "had_text": "", "ocr_run": "no", "status": "", "error": ""}

        if dst.exists() and dst.stat().st_size > 0:
            skipped += 1
            prior = previous.get(row["file"])
            if prior and prior.get("status") not in ("", "failed"):
                row = {k: prior.get(k, "") for k in row}  # carry over the run that produced it
            else:
                row["status"] = "skipped_exists"
            rows.append(row)
            print(f"[skip] {row['file']}")
            continue

        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.with_name(dst.name + ".part")
        try:
            text = has_text(src)
            row["had_text"] = "yes" if text else "no"
            if text:
                shutil.copy2(src, tmp)
                tmp.replace(dst)
                row["status"] = "copied"
            elif not ocr_ready:
                row["status"] = "failed"
                row["error"] = "no text layer and OCR tools not installed"
            else:
                row["ocr_run"] = "yes"
                ok, err = run_ocr(ocr_cmd, src, tmp, lang)
                if ok:
                    tmp.replace(dst)
                    row["status"] = "ocr_ok" if not lang_note else "ocr_ok_eng_only"
                    row["error"] = lang_note
                else:
                    row["status"] = "failed"
                    row["error"] = err
        except Exception as exc:  # one bad PDF must not stop the batch
            row["status"] = "failed"
            row["error"] = f"{type(exc).__name__}: {exc}"
        finally:
            tmp.unlink(missing_ok=True)

        rows.append(row)
        print(f"[{row['status']}] {row['file']}" + (f"  ({row['error']})" if row["error"] else ""))

    with LOG.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=["file", "had_text", "ocr_run", "status", "error"])
        writer.writeheader()
        writer.writerows(rows)

    count = lambda *statuses: sum(r["status"] in statuses for r in rows)  # noqa: E731
    print("\nSummary (all files in data/corpus_ocr, incl. earlier runs)")
    print(f"  total files      : {len(rows)}")
    print(f"  already text     : {count('copied')}")
    print(f"  OCR'd            : {count('ocr_ok', 'ocr_ok_eng_only')}")
    print(f"  failed           : {count('failed')}")
    print(f"  unknown origin   : {count('skipped_exists')}")
    print(f"  skipped this run : {skipped}")
    print(f"  log              : {LOG.relative_to(ROOT)}")
    return 1 if count("failed") else 0


if __name__ == "__main__":
    sys.exit(main())
