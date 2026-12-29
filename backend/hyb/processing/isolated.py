"""Parsers and data functions that touch untrusted bytes. Runs in a separate process, never in the server.

Imports nothing from the application, so a compromised parser finds no secrets here.
"""
import contextlib
import io
import json
import re
import sys
from typing import Any

MAX_CELLS_PER_BLOCK = 60
# Pillow can open dozens of formats. Only the accepted ones may reach its decoders.
IMAGE_FORMATS = ("PNG", "JPEG", "WEBP", "GIF")


class Expected(Exception):
    """A problem worth explaining to the user."""


def seg(text: str, kind: str = "text", page: int | None = None, label: str = "") -> dict[str, Any]:
    return {"text": text.replace("\x00", "").strip(), "kind": kind, "page": page, "label": label}


def _table(rows: list[list[str]]) -> str:
    return "\n".join(" | ".join(c.replace("\n", " ").strip() for c in r) for r in rows if any(c.strip() for c in r))


def extract_pdf(path: str, max_pages: int) -> dict[str, Any]:
    import pypdfium2 as pdfium
    try:
        doc = pdfium.PdfDocument(path)
    except pdfium.PdfiumError:
        raise Expected("The PDF is damaged or protected with a password.") from None
    if len(doc) > max_pages:
        raise Expected(f"The PDF has {len(doc)} pages. The limit is {max_pages}.")
    out, scanned = [], []
    for i in range(len(doc)):
        page = doc[i]
        text = page.get_textpage().get_text_bounded().replace("\r\n", "\n")
        if len(text.strip()) < 20:
            scanned.append(i + 1)
        out.append(seg(text, page=i + 1))
        page.close()
    meta = {k.lower(): v[:300] for k, v in doc.get_metadata_dict().items() if v and k in ("Title", "Author", "CreationDate")}
    return {"segments": out, "scanned_pages": scanned, "meta": {"pages": len(doc), **meta}}


def ocr_pdf(path: str, pages: list[int], lang: str) -> list[dict[str, Any]]:
    import pypdfium2 as pdfium
    import pytesseract
    doc = pdfium.PdfDocument(path)
    out = []
    for n in pages:
        page = doc[n - 1]
        w, h = page.get_size()
        # A page can declare an enormous size, so the scale is bounded by the output pixels.
        scale = min(200 / 72, 3500 / max(w, h, 1))
        text = pytesseract.image_to_string(page.render(scale=scale).to_pil(), lang=lang, timeout=60)
        if text.strip():
            out.append(seg(text, "ocr", n))
    return out


def extract_docx(path: str) -> dict[str, Any]:
    import docx
    from docx.table import Table
    d = docx.Document(path)
    out: list[dict[str, Any]] = []
    heading = ""
    buf: list[str] = []

    def flush() -> None:
        if buf:
            out.append(seg("\n".join(buf), label=heading))
            buf.clear()
    for block in d.iter_inner_content():
        if isinstance(block, Table):
            flush()
            out.append(seg(_table([[c.text for c in r.cells] for r in block.rows]), "table", label=heading))
        elif block.text.strip():
            if (block.style and block.style.name or "").startswith(("Heading", "Title")):
                flush()
                heading = block.text.strip()[:200]
            buf.append(block.text)
    flush()
    return {"segments": out, "meta": {"title": d.core_properties.title or "", "author": d.core_properties.author or ""}}


def extract_pptx(path: str) -> dict[str, Any]:
    from pptx import Presentation
    p = Presentation(path)
    out = []
    for n, slide in enumerate(p.slides, 1):
        lines = []
        for shape in slide.shapes:
            if shape.has_text_frame:
                lines.append(shape.text_frame.text)
            elif getattr(shape, "has_table", False) and shape.has_table:
                lines.append(_table([[c.text for c in r.cells] for r in shape.table.rows]))
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame:
            lines.append("Notes: " + slide.notes_slide.notes_text_frame.text)
        title = slide.shapes.title.text if slide.shapes.title else ""
        out.append(seg("\n".join(x for x in lines if x.strip()), page=n, label=title[:200]))
    return {"segments": out, "meta": {"slides": len(out)}}


def _read_text(path: str) -> str:
    with open(path, "rb") as f:
        data = f.read()
    for enc in ("utf-8-sig", "utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8", "cp1254"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def extract_text(path: str, markdown: bool = False) -> dict[str, Any]:
    text = _read_text(path)
    if not markdown:
        return {"segments": [seg(text)], "meta": {"characters": len(text)}}
    out, label = [], ""
    buf: list[str] = []
    for line in text.splitlines():
        if re.match(r"#{1,6} ", line):
            if buf:
                out.append(seg("\n".join(buf), label=label))
            label, buf = line.lstrip("# ").strip()[:200], []
        buf.append(line)
    out.append(seg("\n".join(buf), label=label))
    return {"segments": [s for s in out if s["text"]], "meta": {"characters": len(text)}}


def load_frames(path: str, fmt: str) -> dict[str, Any]:
    import pandas as pd
    if fmt == "xlsx":
        sheets = pd.read_excel(path, sheet_name=None, engine="openpyxl")
    elif fmt == "csv":
        text = _read_text(path)
        sheets = {"data": pd.read_csv(io.StringIO(text), sep=None, engine="python", on_bad_lines="warn")}
    else:
        value = json.loads(_read_text(path))
        if isinstance(value, dict):
            lists = {k: v for k, v in value.items() if isinstance(v, list) and v and isinstance(v[0], dict)}
            sheets = {k: pd.json_normalize(v) for k, v in lists.items()} or {"data": pd.json_normalize(value)}
        elif isinstance(value, list) and value and all(isinstance(r, dict) for r in value):
            sheets = {"data": pd.json_normalize(value)}
        else:
            sheets = {"data": pd.DataFrame({"value": value if isinstance(value, list) else [value]})}
    out, used = {}, set()
    for name, df in sheets.items():
        if df.empty and not len(df.columns):
            continue
        table = re.sub(r"\W+", "_", str(name).lower()).strip("_") or "sheet"
        if table[0].isdigit():
            table = "t_" + table
        base, i = table, 2
        while table in used:
            table, i = f"{base}_{i}", i + 1
        used.add(table)
        df.columns = [str(c) for c in df.columns]
        for c in df.columns:
            # pandas keeps lists and dicts from JSON as objects, which DuckDB and describe() reject.
            if df[c].map(lambda v: isinstance(v, (list, dict))).any():
                df[c] = df[c].map(lambda v: json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v)
        out[table] = df
    if not out:
        raise Expected("The file contains no data.")
    return out


def _plain(v: Any) -> Any:
    import math

    import pandas as pd
    if v is None or (not isinstance(v, (str, list)) and pd.isna(v)):
        return None
    if hasattr(v, "item"):
        v = v.item()
    if isinstance(v, float):
        return None if not math.isfinite(v) else round(v, 6)
    return v if isinstance(v, (int, str, bool)) else str(v)


def extract_data(path: str, fmt: str) -> dict[str, Any]:
    frames = load_frames(path, fmt)
    out, tables = [], []
    for name, df in frames.items():
        tables.append({"name": name, "rows": len(df), "columns": [{"name": c, "type": str(df[c].dtype)} for c in df.columns]})
        head = f"Table {name}: {len(df)} rows. Columns: {', '.join(df.columns)}"
        for start in range(0, min(len(df), 2000), MAX_CELLS_PER_BLOCK):
            part = df.iloc[start:start + MAX_CELLS_PER_BLOCK]
            rows = [list(df.columns)] + [["" if _plain(v) is None else str(_plain(v)) for v in r] for r in part.itertuples(index=False)]
            out.append(seg(head + "\n" + _table(rows), "table", label=f"{name}, rows {start + 1}-{start + len(part)}"))
        if not len(df):
            out.append(seg(head, "table", label=name))
    truncated = any(len(df) > 2000 for df in frames.values())
    return {"segments": out, "meta": {"tables": tables, "index_truncated": truncated}}


def profile(path: str, fmt: str) -> dict[str, Any]:
    """Statistics, missing values, duplicates and outliers. Outliers use the 1.5 x IQR rule."""
    import pandas as pd
    result = {}
    for name, df in load_frames(path, fmt).items():
        cols = []
        for c in df.columns[:100]:
            s = df[c]
            info: dict[str, Any] = {"name": c, "type": str(s.dtype), "missing": int(s.isna().sum()), "distinct": int(s.nunique())}
            if pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s) and s.notna().any():
                q1, q3 = s.quantile(0.25), s.quantile(0.75)
                low, high = q1 - 1.5 * (q3 - q1), q3 + 1.5 * (q3 - q1)
                odd = df[(s < low) | (s > high)]
                info |= {k: _plain(v) for k, v in {"mean": s.mean(), "std": s.std(), "min": s.min(), "q1": q1,
                                                 "median": s.median(), "q3": q3, "max": s.max(), "sum": s.sum()}.items()}
                info["outliers"] = {"count": len(odd), "bounds": [_plain(low), _plain(high)],
                                    "examples": [{"row": int(i) + 1, "value": _plain(v)} for i, v in odd[c].head(5).items()]}
            else:
                info["top"] = [{"value": str(k)[:80], "count": int(v)} for k, v in s.value_counts().head(5).items()]
            cols.append(info)
        numeric = df.select_dtypes("number")
        corr = []
        if 1 < len(numeric.columns) <= 30 and len(df) > 2:
            m = numeric.corr()
            names = list(m.columns)
            corr = sorted(({"a": a, "b": b, "r": _plain(m.loc[a, b])} for i, a in enumerate(names) for b in names[i + 1:]
                           if pd.notna(m.loc[a, b])), key=lambda x: -abs(x["r"]))[:10]
        result[name] = {"rows": len(df), "duplicate_rows": int(df.duplicated().sum()), "columns": cols, "correlations": corr}
    return result


def _query(path: str, fmt: str, sql: str, limit: int) -> Any:
    import duckdb
    frames = load_frames(path, fmt)
    con = duckdb.connect(":memory:")
    for name, df in frames.items():
        con.register("_src", df)
        con.execute(f'CREATE TABLE "{name}" AS SELECT * FROM _src')  # noqa: S608 - name is reduced to \w above
        con.unregister("_src")
    # Locked after loading: no files, no network, no extensions, no Python variables, no setting it back.
    con.execute("SET python_enable_replacements=false")
    con.execute("SET enable_external_access=false")
    con.execute("SET memory_limit='1GB'")
    con.execute("SET lock_configuration=true")
    try:
        statements = con.extract_statements(sql)
        if len(statements) != 1 or statements[0].type != duckdb.StatementType.SELECT:
            raise Expected("Only one SELECT statement is allowed.")
        cur = con.execute(sql)
        return cur.fetchmany(limit + 1), [d[0] for d in cur.description or []]
    except duckdb.Error as e:
        raise Expected(f"SQL error: {str(e)[:400]}. Tables: {', '.join(frames)}") from None


def query(path: str, fmt: str, sql: str, limit: int = 200) -> dict[str, Any]:
    rows, cols = _query(path, fmt, sql, limit)
    return {"columns": cols, "rows": [[_plain(v) for v in r] for r in rows[:limit]], "truncated": len(rows) > limit}


def chart(path: str, fmt: str, sql: str, kind: str, x: str, y: list[str], title: str, out: str) -> dict[str, Any]:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    rows, cols = _query(path, fmt, sql, 2000)
    missing = [c for c in [x, *y] if c not in cols]
    if missing:
        raise Expected(f"The query result has no column named {', '.join(missing)}. It has: {', '.join(cols)}")
    if not rows:
        raise Expected("The query returned no rows, so there is nothing to draw.")
    data = {c: [r[i] for r in rows] for i, c in enumerate(cols)}
    try:
        series = {c: [float(v) if v is not None else float("nan") for v in data[c]] for c in y}
    except (TypeError, ValueError):
        raise Expected("The y columns must be numeric.") from None
    fig, ax = plt.subplots(figsize=(8, 4.5), dpi=150)
    colors = ["#0b5c6b", "#d08a00", "#7a3b69", "#4a7c2f", "#b5442e", "#5b6bb0"]
    for i, (name, vals) in enumerate(series.items()):
        c = colors[i % len(colors)]
        if kind == "bar":
            width = 0.8 / len(series)
            ax.bar([k + i * width for k in range(len(vals))], vals, width, label=name, color=c)
        elif kind == "scatter":
            ax.scatter(data[x], vals, label=name, color=c, s=18)
        elif kind == "histogram":
            ax.hist([v for v in vals if v == v], bins=30, label=name, color=c, alpha=0.75)
        else:
            ax.plot(data[x], vals, label=name, color=c, linewidth=2)
    if kind == "bar":
        step = max(1, len(rows) // 20)
        ticks = range(0, len(rows), step)
        ax.set_xticks([t + 0.4 - 0.4 / len(series) for t in ticks], [str(data[x][t])[:18] for t in ticks], rotation=35, ha="right")
    elif kind == "line":
        ax.xaxis.set_major_locator(matplotlib.ticker.MaxNLocator(12))
        fig.autofmt_xdate(rotation=35)
    ax.set_title(title, loc="left", fontsize=12)
    ax.set_xlabel(y[0] if kind == "histogram" else x)
    if len(series) == 1 and kind != "histogram":
        ax.set_ylabel(y[0])
    elif len(series) > 1:
        ax.legend(frameon=False)
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", alpha=0.25)
    fig.tight_layout()
    fig.savefig(out)
    return {"points": len(rows), "columns": cols}


def image_info(path: str, out: str | None = None, max_side: int = 1568) -> dict[str, Any]:
    """Metadata, and optionally a clean re-encoded copy for models: resized, upright, without EXIF."""
    from PIL import ExifTags, Image, ImageOps
    Image.MAX_IMAGE_PIXELS = 80_000_000
    try:
        with Image.open(path, formats=IMAGE_FORMATS) as im:
            meta: dict[str, Any] = {"width": im.width, "height": im.height, "mode": im.mode, "frames": getattr(im, "n_frames", 1)}
            exif = im.getexif()
            for tag in ("Make", "Model", "DateTime", "Software"):
                if v := exif.get(ExifTags.Base[tag].value):
                    meta[tag.lower()] = str(v)[:100]
            meta["has_location"] = bool(exif.get_ifd(ExifTags.IFD.GPSInfo))
            if out:
                clean = ImageOps.exif_transpose(im)
                if clean.mode in ("RGBA", "LA", "P"):
                    rgba = clean.convert("RGBA")
                    clean = Image.new("RGB", rgba.size, "white")
                    clean.paste(rgba, mask=rgba.getchannel("A"))
                clean = clean.convert("RGB")
                clean.thumbnail((max_side, max_side))
                clean.save(out, "JPEG", quality=88)
            return meta
    except Image.DecompressionBombError:
        raise Expected("The image has too many pixels.") from None
    except (OSError, SyntaxError, ValueError):
        raise Expected("The image is damaged or not supported.") from None


def ocr_image(paths: list[str], lang: str) -> list[str]:
    import pytesseract
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = 80_000_000
    out = []
    for p in paths:
        with Image.open(p, formats=IMAGE_FORMATS) as im:
            img = im.convert("RGB")
            if max(img.size) < 1200:
                img = img.resize((img.width * 2, img.height * 2))
            img.thumbnail((4000, 4000))
            out.append(pytesseract.image_to_string(img, lang=lang, timeout=60).strip())
    return out


def transcribe_builtin(path: str, offset_ms: int) -> list[dict[str, Any]]:
    """Basic English recognition with the model bundled in PocketSphinx. Input is 16 kHz mono WAV."""
    import wave

    from pocketsphinx import Decoder, Endpointer
    ep, dec, out = Endpointer(), Decoder(samprate=16000, loglevel="FATAL"), []

    def finish() -> None:
        dec.end_utt()
        if (hyp := dec.hyp()) and hyp.hypstr:
            out.append({"start_ms": offset_ms + int(ep.speech_start * 1000), "end_ms": offset_ms + int(ep.speech_end * 1000),
                        "text": hyp.hypstr, "speaker": None})
    with wave.open(path) as w:
        data = w.readframes(w.getnframes())
    active = False
    size = ep.frame_bytes
    for i in range(0, len(data), size):
        frame = data[i:i + size]
        speech = ep.process(frame) if i + size < len(data) and len(frame) == size else ep.end_stream(frame)
        if speech is not None:
            if not active:
                dec.start_utt()
                active = True
            dec.process_raw(speech)
            if not ep.in_speech:
                finish()
                active = False
    if active:
        finish()
    return out


def html_text(path: str, url: str) -> dict[str, Any]:
    import trafilatura
    html = _read_text(path)
    doc = trafilatura.bare_extraction(html, url=url, with_metadata=True, include_tables=True)
    d: dict[str, Any] = doc if isinstance(doc, dict) else doc.as_dict() if doc else {}
    return {"title": d.get("title") or "", "date": d.get("date") or "", "text": d.get("text") or ""}


FUNCS = {f.__name__: f for f in (extract_pdf, ocr_pdf, extract_docx, extract_pptx, extract_text, extract_data, profile,
                                 query, chart, image_info, ocr_image, transcribe_builtin, html_text)}


def main() -> None:
    real = sys.stdout
    try:
        # Library chatter on stdout would corrupt the JSON reply.
        with contextlib.redirect_stdout(sys.stderr):
            result: dict[str, Any] = {"ok": FUNCS[sys.argv[1]](**json.load(sys.stdin))}
    except Expected as e:
        result = {"error": str(e)}
    json.dump(result, real, ensure_ascii=False)
