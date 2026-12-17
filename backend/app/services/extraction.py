import gc
import io
import logging
import re
import shutil
import threading
from dataclasses import dataclass, field
from typing import Any, Optional
import pymupdf as fitz  # PyMuPDF
import numpy as np
import pdfplumber
from PIL import Image, ImageEnhance, ImageOps
from app.core.config import get_settings

logger = logging.getLogger("practice_desk.extraction")


class ExtractionStageError(Exception):
    def __init__(self, code: str, message: str, stage: str = "EXTRACTING", transient: bool = False):
        super().__init__(message)
        self.code = code
        self.message = message
        self.stage = stage
        self.transient = transient


@dataclass
class ExtractedPage:
    page_number: int
    extraction_method: str
    ocr_invoked: bool
    ocr_engine: Optional[str]
    ocr_confidence: Optional[float]
    page_width: float
    page_height: float
    rotation_applied: int
    raw_text: str
    normalized_text: str
    blocks: list[dict[str, Any]] = field(default_factory=list)
    tables: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class ExtractedWarning:
    page_number: Optional[int]
    warning_type: str
    severity: str
    message: str
    source_text: Optional[str] = None
    bbox_json: Optional[dict[str, Any]] = None


@dataclass
class ExtractedLineItem:
    page_number: int
    row_index: int
    sku: Optional[str]
    description: str
    hsn: Optional[str]
    quantity: Optional[float]
    unit: Optional[str]
    unit_price: Optional[float]
    tax_rate: Optional[str]
    amount: Optional[float]
    source_text: Optional[str]
    bbox_json: Optional[dict[str, Any]] = None


@dataclass
class ExtractedInvoiceData:
    document_subtype: str
    vendor_name: Optional[str] = None
    vendor_gstin: Optional[str] = None
    manufacturer_name: Optional[str] = None
    manufacturer_gstin: Optional[str] = None
    bill_to_name: Optional[str] = None
    bill_to_gstin: Optional[str] = None
    invoice_number: Optional[str] = None
    reference_number: Optional[str] = None
    invoice_date: Optional[str] = None
    currency: Optional[str] = None
    subtotal_amount: Optional[float] = None
    tax_amount: Optional[float] = None
    displayed_total: Optional[float] = None
    calculated_line_total: Optional[float] = None
    total_mismatch_flag: bool = False
    provenance_json: dict[str, Any] = field(default_factory=dict)
    line_items: list[ExtractedLineItem] = field(default_factory=list)


@dataclass
class DocumentExtractionResult:
    page_count: int
    document_type: str
    pages: list[ExtractedPage]
    warnings: list[ExtractedWarning]
    invoices: list[ExtractedInvoiceData]
    structured_data: dict[str, Any]


_rapidocr_instance = None
_rapidocr_lock = threading.Lock()


def _get_rapidocr():
    global _rapidocr_instance
    if _rapidocr_instance is None:
        with _rapidocr_lock:
            if _rapidocr_instance is None:
                from rapidocr_onnxruntime import RapidOCR
                _rapidocr_instance = RapidOCR()
    return _rapidocr_instance


def _find_tesseract_cmd() -> Optional[str]:
    settings = get_settings()
    cmd = settings.TESSERACT_CMD
    if shutil.which(cmd):
        return cmd
    for candidate in [
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    ]:
        if shutil.which(candidate):
            return candidate
    return None


def _resolve_ocr_engine() -> tuple[str, Optional[str]]:
    """Explicitly resolve the configured OCR engine without silent cross-engine switching."""
    settings = get_settings()
    mode = (settings.OCR_ENGINE or "auto").strip().lower()
    if mode == "rapidocr":
        return "rapidocr", None
    if mode == "tesseract":
        tess_cmd = _find_tesseract_cmd()
        if not tess_cmd:
            raise ExtractionStageError(
                code="OCR_ENGINE_UNAVAILABLE",
                message="OCR_ENGINE=tesseract requested, but Tesseract binary was not found.",
                stage="EXTRACTING",
                transient=False,
            )
        return "tesseract", tess_cmd
    if mode == "auto":
        tess_cmd = _find_tesseract_cmd()
        if tess_cmd:
            return "tesseract", tess_cmd
        return "rapidocr", None
    raise ExtractionStageError(
        code="INVALID_OCR_ENGINE",
        message=f"Unsupported OCR_ENGINE '{settings.OCR_ENGINE}'. Expected 'auto', 'rapidocr', or 'tesseract'.",
        stage="EXTRACTING",
        transient=False,
    )


def _downscale_max_side(img: Image.Image, max_dim: int) -> tuple[Image.Image, bool]:
    """Return a resized copy if longest side exceeds max_dim; bool indicates whether a new image was allocated."""
    if max_dim <= 0 or max(img.size) <= max_dim:
        return img, False
    scale = max_dim / float(max(img.size))
    new_size = (max(1, int(round(img.width * scale))), max(1, int(round(img.height * scale))))
    return img.resize(new_size, Image.Resampling.BILINEAR), True


def _deskew_image(gray: Image.Image) -> tuple[Image.Image, float]:
    """Generic horizontal-projection-variance deskew for slightly tilted scans (-3 to +3 deg)."""
    if min(gray.size) < 300:
        return gray, 0.0
    scale = min(1.0, 650.0 / max(gray.size))
    small = gray.resize((max(1, int(gray.width * scale)), max(1, int(gray.height * scale))), Image.Resampling.BILINEAR)
    arr = (np.array(small) < 205).astype(np.float32)
    if arr.sum() < 50:
        small.close()
        del arr
        return gray, 0.0

    best_angle = 0.0
    best_var = float(np.var(arr.sum(axis=1)))
    del arr
    for tenth in range(-30, 31, 3):
        angle = tenth / 10.0
        if angle == 0.0:
            continue
        rot_small = small.rotate(angle, resample=Image.Resampling.BILINEAR, fillcolor=255)
        r_arr = (np.array(rot_small) < 205).astype(np.float32)
        rot_small.close()
        v = float(np.var(r_arr.sum(axis=1)))
        del r_arr
        if v > best_var * 1.02:
            best_var = v
            best_angle = angle
    small.close()

    if abs(best_angle) >= 0.25:
        return gray.rotate(best_angle, resample=Image.Resampling.BICUBIC, fillcolor=255), best_angle
    return gray, 0.0


def _preprocess_image_for_ocr(img: Image.Image, max_dim: int = 2600) -> Image.Image:
    transposed = ImageOps.exif_transpose(img)
    bounded, allocated_scale = _downscale_max_side(transposed, max_dim)
    if allocated_scale and transposed is not img:
        transposed.close()
    rgb = bounded if bounded.mode == "RGB" else bounded.convert("RGB")
    if rgb is not bounded and bounded is not img:
        bounded.close()
    gray = ImageOps.grayscale(rgb)
    if rgb is not img and rgb is not transposed:
        rgb.close()
    contrast_gray = ImageOps.autocontrast(gray, cutoff=1)
    gray.close()
    enhanced = ImageEnhance.Contrast(contrast_gray).enhance(1.35)
    contrast_gray.close()
    deskewed, _ = _deskew_image(enhanced)
    if deskewed is not enhanced:
        enhanced.close()
    out = deskewed.convert("RGB")
    deskewed.close()
    return out


def _run_ocr_single_orientation(
    img: Image.Image,
    engine_name: Optional[str] = None,
    tess_cmd: Optional[str] = None,
) -> tuple[str, list[dict[str, Any]], float, str]:
    if engine_name is None:
        engine_name, tess_cmd = _resolve_ocr_engine()

    if engine_name == "tesseract":
        if not tess_cmd:
            raise ExtractionStageError(
                code="OCR_ENGINE_UNAVAILABLE",
                message="Tesseract OCR binary was not found.",
                stage="EXTRACTING",
                transient=False,
            )
        import pytesseract
        pytesseract.pytesseract.tesseract_cmd = tess_cmd
        settings = get_settings()
        try:
            data = pytesseract.image_to_data(
                img,
                lang=settings.OCR_LANGUAGE,
                output_type=pytesseract.Output.DICT,
                timeout=settings.OCR_TIMEOUT_SECONDS,
            )
        except Exception as exc:
            raise ExtractionStageError(
                code="OCR_ENGINE_FAILED",
                message=f"Tesseract OCR failed: {exc}",
                stage="EXTRACTING",
                transient=True,
            )
        blocks: list[dict[str, Any]] = []
        lines_map: dict[tuple[int, int, int], list[str]] = {}
        line_bboxes: dict[tuple[int, int, int], list[int]] = {}
        confs: list[float] = []
        n = len(data.get("text", []))
        for i in range(n):
            txt = (data["text"][i] or "").strip()
            conf_raw = float(data["conf"][i]) if data["conf"][i] != "-1" else -1.0
            if not txt:
                continue
            if conf_raw >= 0:
                confs.append(conf_raw / 100.0)
            key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
            lines_map.setdefault(key, []).append(txt)
            x, y, w, h = data["left"][i], data["top"][i], data["width"][i], data["height"][i]
            if key not in line_bboxes:
                line_bboxes[key] = [x, y, x + w, y + h]
            else:
                b = line_bboxes[key]
                b[0] = min(b[0], x)
                b[1] = min(b[1], y)
                b[2] = max(b[2], x + w)
                b[3] = max(b[3], y + h)

        text_lines = []
        for idx, key in enumerate(sorted(lines_map.keys())):
            line_text = " ".join(lines_map[key])
            text_lines.append(line_text)
            b = line_bboxes[key]
            blocks.append({
                "order": idx,
                "text": line_text,
                "bbox": {"x0": b[0], "y0": b[1], "x1": b[2], "y1": b[3]},
                "block_type": "ocr_line",
            })
        avg_conf = sum(confs) / len(confs) if confs else 0.0
        return "\n".join(text_lines), blocks, avg_conf, "tesseract"

    # RapidOCR (local ONNX OCR)
    try:
        ocr = _get_rapidocr()
    except Exception as exc:
        raise ExtractionStageError(
            code="OCR_ENGINE_UNAVAILABLE",
            message=f"RapidOCR initialization failed: {exc}",
            stage="EXTRACTING",
            transient=False,
        )

    arr = np.array(img)
    try:
        result, _ = ocr(arr)
    except Exception as exc:
        raise ExtractionStageError(
            code="OCR_ENGINE_FAILED",
            message=f"RapidOCR inference failed: {exc}",
            stage="EXTRACTING",
            transient=True,
        )
    finally:
        del arr
    blocks = []
    confs = []
    if not result:
        return "", [], 0.0, "rapidocr"

    # Sort by reading order using y_mid row bands so slight skew never flips column order
    parsed_items = []
    for box, txt, score in result:
        xs = [pt[0] for pt in box]
        ys = [pt[1] for pt in box]
        x0, y0, x1, y1 = float(min(xs)), float(min(ys)), float(max(xs)), float(max(ys))
        parsed_items.append(((y0 + y1) / 2.0, y0, x0, x1, y1, str(txt).strip(), float(score)))

    parsed_items.sort(key=lambda item: (item[0], item[2]))
    row_bands: list[list[tuple]] = []
    for item in parsed_items:
        ym = item[0]
        placed = False
        for rb in row_bands:
            rb_ym = sum(r[0] for r in rb) / len(rb)
            if abs(ym - rb_ym) <= 14.0:
                rb.append(item)
                placed = True
                break
        if not placed:
            row_bands.append([item])

    ordered_items: list[tuple] = []
    for rb in sorted(row_bands, key=lambda r: sum(x[0] for x in r) / len(r)):
        rb.sort(key=lambda x: x[2])
        ordered_items.extend(rb)

    lines = []
    for idx, (_, y0, x0, x1, y1, txt, score) in enumerate(ordered_items):
        if txt:
            lines.append(txt)
            confs.append(score)
            blocks.append({
                "order": idx,
                "text": txt,
                "bbox": {"x0": round(x0, 1), "y0": round(y0, 1), "x1": round(x1, 1), "y1": round(y1, 1)},
                "confidence": round(score, 3),
                "block_type": "ocr_line",
            })
    avg_conf = sum(confs) / len(confs) if confs else 0.0
    return "\n".join(lines), blocks, avg_conf, "rapidocr"


def _run_ocr_with_orientation(img: Image.Image) -> tuple[str, list[dict[str, Any]], float, str, int, tuple[int, int]]:
    settings = get_settings()
    engine_name, tess_cmd = _resolve_ocr_engine()
    pre = _preprocess_image_for_ocr(img, max_dim=settings.OCR_MAX_IMAGE_DIM)

    def _horiz_ratio(blocks: list[dict[str, Any]]) -> float:
        if not blocks:
            return 1.0
        horiz = sum(
            1 for b in blocks
            if (b["bbox"]["x1"] - b["bbox"]["x0"]) >= (b["bbox"]["y1"] - b["bbox"]["y0"]) * 1.1
        )
        return horiz / len(blocks)

    def _upright_bonus(blocks: list[dict[str, Any]], img_h: int) -> float:
        top_txt = " ".join(b["text"].lower() for b in blocks if b["bbox"]["y0"] < img_h * 0.35)
        bot_txt = " ".join(b["text"].lower() for b in blocks if b["bbox"]["y0"] > img_h * 0.70)
        bonus = 0.0
        if any(k in top_txt for k in ("invoice", "supplier", "bill", "gst", "agreement", "notice", "registration", "tax")):
            bonus += 35.0
        if any(k in bot_txt for k in ("total", "page ", "summary", "settlement", "footer")):
            bonus += 20.0
        return bonus

    def _score(txt: str, conf: float, blocks: list[dict[str, Any]], img_h: int) -> float:
        alpha_words = len(re.findall(r"[A-Za-z]{3,}", txt))
        return alpha_words * 1.5 + conf * 20.0 + len(blocks) * 0.4 + _horiz_ratio(blocks) * 50.0 + _upright_bonus(blocks, img_h)

    def _pick_best_angle_downscaled(angles: tuple[int, ...], baseline_probe_score: Optional[float] = None) -> tuple[int, float]:
        probe_base, probe_alloc = _downscale_max_side(pre, settings.OCR_ORIENTATION_PROBE_DIM)
        best_ang = 0
        best_probe_sc = baseline_probe_score if baseline_probe_score is not None else -1.0
        best_probe_hr = 0.0
        if baseline_probe_score is None:
            t0, b0, c0, _ = _run_ocr_single_orientation(probe_base, engine_name=engine_name, tess_cmd=tess_cmd)
            best_probe_sc = _score(t0, c0, b0, probe_base.height)
            best_probe_hr = _horiz_ratio(b0)

        for angle in angles:
            rot_probe = probe_base.rotate(angle, expand=True)
            t, b, c, _ = _run_ocr_single_orientation(rot_probe, engine_name=engine_name, tess_cmd=tess_cmd)
            sc = _score(t, c, b, rot_probe.height)
            hr = _horiz_ratio(b)
            ub = _upright_bonus(b, rot_probe.height)
            rot_probe.close()
            del rot_probe
            if sc > best_probe_sc * 1.05 or (best_probe_hr < 0.5 and hr > 0.75 and sc > best_probe_sc):
                best_probe_sc = sc
                best_probe_hr = hr
                best_ang = angle
                if hr >= 0.75 and ub >= 35.0 and c >= 0.85:
                    break
        if probe_alloc:
            probe_base.close()
        return best_ang, best_probe_sc

    best_rot = 0
    best_size = pre.size

    if pre.width > pre.height:
        # Landscape scan: select best angle on a lightweight downscaled probe first, then run full-res OCR once
        best_rot, _ = _pick_best_angle_downscaled((90, 270))
        if best_rot != 0:
            rotated_full = pre.rotate(best_rot, expand=True)
            best_size = rotated_full.size
            best_text, best_blocks, best_conf, engine = _run_ocr_single_orientation(
                rotated_full, engine_name=engine_name, tess_cmd=tess_cmd
            )
            rotated_full.close()
            del rotated_full
        else:
            best_text, best_blocks, best_conf, engine = _run_ocr_single_orientation(
                pre, engine_name=engine_name, tess_cmd=tess_cmd
            )
    else:
        # Portrait scan: run full-res 0-deg once; only probe alternate rotations if text appears sideways/sparse/low-conf
        best_text, best_blocks, best_conf, engine = _run_ocr_single_orientation(
            pre, engine_name=engine_name, tess_cmd=tess_cmd
        )
        best_horiz = _horiz_ratio(best_blocks)
        if best_horiz < 0.65 or best_conf < 0.72 or len(re.findall(r"[A-Za-z]{3,}", best_text)) < 12:
            # Score 0-deg baseline on same downscaled scale for apples-to-apples rotation comparison
            cand_angles = (90, 270, 180) if best_horiz < 0.65 else (180,)
            chosen_angle, _ = _pick_best_angle_downscaled(cand_angles)
            if chosen_angle != 0:
                rotated_full = pre.rotate(chosen_angle, expand=True)
                best_rot = chosen_angle
                best_size = rotated_full.size
                best_text, best_blocks, best_conf, engine = _run_ocr_single_orientation(
                    rotated_full, engine_name=engine_name, tess_cmd=tess_cmd
                )
                rotated_full.close()
                del rotated_full

    pre.close()
    del pre
    return best_text, best_blocks, best_conf, engine, best_rot, best_size


def _normalize_whitespace(text: str) -> str:
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def _normalize_ocr_text(text: str) -> str:
    """Repair common OCR word-boundary merges without altering identifiers or numbers."""
    out_lines: list[str] = []
    for raw_ln in text.splitlines():
        ln = re.sub(r"[ \t]+", " ", raw_ln).strip()
        if not ln:
            continue
        # Insert space after ':' when missing (e.g., 'Legalname:Arcbeam' -> 'Legalname: Arcbeam')
        ln = re.sub(r":([A-Za-z0-9])", r": \1", ln)
        # Split CamelCase merges (e.g., 'ArcbeamRollingWorks' -> 'Arcbeam Rolling Works')
        ln = re.sub(r"([a-z])([A-Z])", r"\1 \2", ln)
        # Split common lowercase-merged labels seen in tight OCR tracking
        for pat, rep in [
            (r"(?i)\blegalname\b", "Legal name"),
            (r"(?i)\btradename\b", "Trade name"),
            (r"(?i)\bdocumentno\.?", "Document no."),
            (r"(?i)\bgstinsample\b", "GSTIN sample"),
            (r"(?i)\bnettaxablevalue\b", "Net taxable value"),
            (r"(?i)\bigstontaxablerows\b", "IGST on taxable rows"),
            (r"(?i)\bamountdueasprinted\b", "Amount due as printed"),
            (r"(?i)\bamountinr\b", "Amount INR"),
            (r"(?i)\btaxableinr\b", "Taxable INR"),
            (r"(?i)\brateinr\b", "Rate INR"),
            (r"(?i)\bmainactivity\b", "Main activity"),
        ]:
            ln = re.sub(pat, rep, ln)
        out_lines.append(ln)
    return "\n".join(out_lines)


def _clean_number(val: Optional[str]) -> Optional[float]:
    """Parse numeric value; returns None if missing/blank, preserving 0.0 only when explicitly zero."""
    if val is None:
        return None
    s = str(val).strip()
    if not s or s in {"-", "—", "N/A", "NA", "null", "None"}:
        return None
    s = re.sub(r"[,₹$€£\s]", "", s)
    # Handle trailing/leading currency words
    s = re.sub(r"(?i)^(INR|USD|EUR|GBP)", "", s).strip()
    m = re.match(r"^(-?\d+(?:\.\d+)?)$", s)
    if not m:
        return None
    return float(m.group(1))


def _reconstruct_ocr_tables(ocr_blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Generic coordinate-driven table reconstruction from OCR bounding boxes."""
    blks = [b for b in ocr_blocks if b.get("bbox") and b.get("text")]
    if len(blks) < 6:
        return []

    heights = [max(8.0, b["bbox"]["y1"] - b["bbox"]["y0"]) for b in blks]
    med_h = float(np.median(heights))
    y_tol = max(20.0, med_h * 0.85)

    def _ymid(b: dict[str, Any]) -> float:
        return (b["bbox"]["y0"] + b["bbox"]["y1"]) / 2.0

    def _xmid(b: dict[str, Any]) -> float:
        return (b["bbox"]["x0"] + b["bbox"]["x1"]) / 2.0

    # Group into row bands with slight slope chaining
    sorted_blks = sorted(blks, key=lambda b: (_ymid(b), b["bbox"]["x0"]))
    bands: list[list[dict[str, Any]]] = []
    for b in sorted_blks:
        ym = _ymid(b)
        placed = False
        for band in bands:
            band_ym = sum(_ymid(x) for x in band) / len(band)
            if abs(ym - band_ym) <= y_tol:
                band.append(b)
                placed = True
                break
        if not placed:
            bands.append([b])

    for band in bands:
        band.sort(key=lambda b: b["bbox"]["x0"])
    bands.sort(key=lambda band: sum(_ymid(x) for x in band) / len(band))

    header_kw = ("description", "goods", "item", "sku", "hsn", "qty", "quantity", "rate", "price", "gst", "tax", "taxable", "amount", "total")
    stop_kw = ("tax and settlement", "taxandsettlement", "net taxable", "nettaxable", "subtotal", "page subtotal", "pagesubtotal", "settlement memo", "settlementmemo", "receipt terms", "receiptterms", "amount due", "amountdue", "grand total", "printed total", "references:", "recheck")

    tables: list[dict[str, Any]] = []
    i = 0
    while i < len(bands):
        band = bands[i]
        band_txt_low = " ".join(b["text"].lower() for b in band)
        kw_hits = sum(1 for kw in header_kw if kw in band_txt_low)
        if len(band) >= 3 and kw_hits >= 2 and not any(s in band_txt_low for s in stop_kw):
            # Found a table header band
            headers = [_normalize_ocr_text(b["text"]).replace("\n", " ") for b in band]
            col_x_centers = [_xmid(b) for b in band]
            col_x0s = [b["bbox"]["x0"] for b in band]
            n_cols = len(headers)

            raw_data_rows: list[list[str]] = []
            tbl_x0 = min(b["bbox"]["x0"] for b in band)
            tbl_y0 = min(b["bbox"]["y0"] for b in band)
            tbl_x1 = max(b["bbox"]["x1"] for b in band)
            tbl_y1 = max(b["bbox"]["y1"] for b in band)

            j = i + 1
            while j < len(bands):
                rb = bands[j]
                rb_y0 = min(b["bbox"]["y0"] for b in rb)
                if raw_data_rows and (rb_y0 - tbl_y1) > med_h * 3.5:
                    break
                rb_low = " ".join(b["text"].lower() for b in rb)
                if any(s in rb_low for s in stop_kw):
                    break
                # Check if band sits completely outside table x-span or looks like footer text
                if len(rb) == 1 and (rb[0]["bbox"]["x1"] - rb[0]["bbox"]["x0"]) > (tbl_x1 - tbl_x0) * 0.72 and not any(ch.isdigit() for ch in rb[0]["text"]):
                    break

                cells = [""] * n_cols
                for cell_b in rb:
                    cx = _xmid(cell_b)
                    # Nearest column by x_center (with slight preference for left-edge match on wide description column)
                    best_col = min(
                        range(n_cols),
                        key=lambda c: min(abs(cx - col_x_centers[c]), abs(cell_b["bbox"]["x0"] - col_x0s[c]) * 1.1),
                    )
                    cell_txt = _normalize_ocr_text(cell_b["text"]).replace("\n", " ").strip()
                    cells[best_col] = f"{cells[best_col]} {cell_txt}".strip() if cells[best_col] else cell_txt

                # Handle multi-line wrapped description (e.g. only 1-2 non-empty cells and no trailing numeric amount)
                non_empty = [idx_c for idx_c, c in enumerate(cells) if c]
                has_trailing_num = _clean_number(cells[-1]) is not None
                if raw_data_rows and len(non_empty) <= 2 and not has_trailing_num and any(c <= 1 for c in non_empty):
                    for idx_c in non_empty:
                        raw_data_rows[-1][idx_c] = f"{raw_data_rows[-1][idx_c]} {cells[idx_c]}".strip()
                elif any(cells) and (len(non_empty) >= 3 or has_trailing_num):
                    raw_data_rows.append(cells)
                    tbl_x0 = min(tbl_x0, min(b["bbox"]["x0"] for b in rb))
                    tbl_x1 = max(tbl_x1, max(b["bbox"]["x1"] for b in rb))
                    tbl_y1 = max(tbl_y1, max(b["bbox"]["y1"] for b in rb))
                j += 1

            if raw_data_rows:
                data_rows = []
                for r_idx, row in enumerate(raw_data_rows):
                    row_dict = {}
                    for c_idx, h in enumerate(headers):
                        key = h if h else f"col_{c_idx + 1}"
                        row_dict[key] = row[c_idx] if c_idx < len(row) else None
                    data_rows.append({"row_index": r_idx, "cells": row, "named": row_dict})
                tables.append({
                    "table_index": len(tables),
                    "headers": headers,
                    "row_count": len(data_rows),
                    "rows": data_rows,
                    "bbox": {"x0": round(tbl_x0, 1), "y0": round(tbl_y0, 1), "x1": round(tbl_x1, 1), "y1": round(tbl_y1, 1)},
                })
            i = j
            continue
        i += 1
    return tables


def _extract_tables_pymupdf(fitz_page) -> list[dict[str, Any]]:
    extracted_tables: list[dict[str, Any]] = []
    try:
        finder = fitz_page.find_tables()
        found = finder.tables if finder else []
    except Exception:
        found = []

    for t_idx, tbl in enumerate(found):
        raw_rows = tbl.extract() or []
        cleaned_rows = [
            [re.sub(r"\s+", " ", (cell or "")).strip() for cell in row]
            for row in raw_rows
            if any((cell or "").strip() for cell in row)
        ]
        if len(cleaned_rows) < 2:
            continue
        headers = cleaned_rows[0]
        data_rows = []
        for r_idx, row in enumerate(cleaned_rows[1:]):
            row_dict = {}
            for c_idx, h in enumerate(headers):
                key = h if h else f"col_{c_idx + 1}"
                row_dict[key] = row[c_idx] if c_idx < len(row) else None
            data_rows.append({"row_index": r_idx, "cells": row, "named": row_dict})
        bbox = tbl.bbox
        extracted_tables.append({
            "table_index": t_idx,
            "headers": headers,
            "row_count": len(data_rows),
            "rows": data_rows,
            "bbox": {"x0": round(bbox[0], 1), "y0": round(bbox[1], 1), "x1": round(bbox[2], 1), "y1": round(bbox[3], 1)},
        })
    return extracted_tables


def _extract_tables_pdfplumber(plumber_page) -> list[dict[str, Any]]:
    extracted_tables: list[dict[str, Any]] = []
    try:
        found = plumber_page.find_tables()
    except Exception:
        found = []

    for t_idx, tbl in enumerate(found):
        raw_rows = tbl.extract() or []
        cleaned_rows = [
            [re.sub(r"\s+", " ", (cell or "")).strip() for cell in row]
            for row in raw_rows
            if any((cell or "").strip() for cell in row)
        ]
        if len(cleaned_rows) < 2:
            continue
        headers = cleaned_rows[0]
        data_rows = []
        for r_idx, row in enumerate(cleaned_rows[1:]):
            row_dict = {}
            for c_idx, h in enumerate(headers):
                key = h if h else f"col_{c_idx + 1}"
                row_dict[key] = row[c_idx] if c_idx < len(row) else None
            data_rows.append({"row_index": r_idx, "cells": row, "named": row_dict})
        bbox = tbl.bbox
        extracted_tables.append({
            "table_index": t_idx,
            "headers": headers,
            "row_count": len(data_rows),
            "rows": data_rows,
            "bbox": {"x0": round(bbox[0], 1), "y0": round(bbox[1], 1), "x1": round(bbox[2], 1), "y1": round(bbox[3], 1)},
        })
    return extracted_tables


def _detect_document_type(full_text: str, tables: list[dict[str, Any]]) -> str:
    low = full_text.lower()
    if "credit note" in low or "goods return" in low:
        return "credit_note"
    if "gst" in low and "register" in low and len(tables) >= 1:
        return "gst_register"
    if "registration certificate" in low or "manufacturer registration" in low or "certificate of registration" in low or "gst registration" in low:
        return "registration_certificate"
    if "service agreement" in low or ("agreement" in low and "section" in low):
        return "agreement"
    if "incident notice" in low or "service notice" in low or "incident intake" in low:
        return "service_notice"
    if "tax invoice" in low or "invoice" in low or "billed from" in low or "bill to" in low:
        return "invoice"
    if "receiving packet" in low or "receiving log" in low or "receiving register" in low:
        return "receiving_log"
    return "document"


def _find_line_provenance(pages: list[ExtractedPage], needle: Optional[str]) -> Optional[dict[str, Any]]:
    if not needle:
        return None
    needle_low = needle.lower().strip()
    for pg in pages:
        for blk in pg.blocks:
            txt = blk.get("text", "")
            if needle_low in txt.lower():
                return {
                    "page_number": pg.page_number,
                    "source_text": txt,
                    "bbox": blk.get("bbox"),
                }
        if needle_low in pg.normalized_text.lower():
            return {
                "page_number": pg.page_number,
                "source_text": needle,
                "bbox": None,
            }
    return None


def _extract_invoice_structured(
    pages: list[ExtractedPage],
    doc_type: str,
    warnings: list[ExtractedWarning],
) -> Optional[ExtractedInvoiceData]:
    if doc_type not in ("invoice", "credit_note"):
        return None

    full_text = "\n".join(p.normalized_text for p in pages)
    lines = [ln.strip() for ln in full_text.splitlines() if ln.strip()]
    inv = ExtractedInvoiceData(document_subtype=doc_type)

    # Extract section-scoped party details cleanly without conflating supplier vs manufacturer vs buyer
    current_section = ""
    for i, ln in enumerate(lines):
        low = ln.lower()
        if any(h in low for h in ["supplier / billed from", "supplier/billed", "supplier", "billed from", "seller", "distributor"]):
            if len(ln) < 40 or ":" not in ln:
                current_section = "supplier"
                continue
        if "buyer / bill to" in low or "buyer/bill" in low or low in ("bill to", "billto") or low.startswith("buyer"):
            current_section = "buyer"
            continue
        if "consignee / ship to" in low or "consignee/ship" in low or low.startswith("ship to"):
            current_section = "consignee"
            continue
        if "reference / dispatch" in low or "reference/dispatch" in low:
            # Keep supplier/buyer context alive across two-column headers if not yet set
            if not current_section:
                current_section = "reference"
            continue

        # Distinct Manufacturer line
        m_mfg = re.search(r"(?i)^manufacturer\s*[:\-]\s*(.+)$", ln)
        if m_mfg and not inv.manufacturer_name:
            inv.manufacturer_name = m_mfg.group(1).strip()
        m_mfg_g = re.search(r"(?i)manufacturer\s+gstin(?:\s*sample)?\s*[:\-]\s*([A-Z0-9\-]+)", ln)
        if m_mfg_g and not inv.manufacturer_gstin:
            inv.manufacturer_gstin = m_mfg_g.group(1).strip()

        # Legal name / Name inside section
        m_name = re.search(r"(?i)^(?:legal\s*name|name)\s*[:\-]\s*(.+)$", ln)
        if m_name:
            val = m_name.group(1).strip()
            if current_section in ("supplier", "reference", "") and not inv.vendor_name:
                inv.vendor_name = val
            elif current_section == "buyer" and not inv.bill_to_name:
                inv.bill_to_name = val

        # Fallback: line immediately after "SUPPLIER" or "BILL TO" (including side-by-side column headers)
        if i >= 2 and lines[i - 2].strip().upper() == "SUPPLIER" and lines[i - 1].strip().upper() in ("BILL TO", "BUYER / BILL TO"):
            if not inv.vendor_name:
                inv.vendor_name = ln
            if i + 1 < len(lines) and not inv.bill_to_name:
                inv.bill_to_name = lines[i + 1]
        elif i > 0 and lines[i - 1].strip().upper() == "SUPPLIER" and ln.strip().upper() not in ("BILL TO", "BUYER / BILL TO") and not inv.vendor_name:
            inv.vendor_name = ln
        elif i > 0 and lines[i - 1].strip().upper() in ("BILL TO", "BUYER / BILL TO") and not inv.bill_to_name:
            if not (i >= 2 and lines[i - 2].strip().upper() == "SUPPLIER"):
                inv.bill_to_name = ln

        # GSTIN scoped by section
        m_gst = re.search(r"(?i)gstin(?:\s*sample)?\s*[:\-]\s*([A-Z0-9\-]{6,32})", ln)
        if m_gst:
            gval = m_gst.group(1).strip()
            if current_section in ("supplier", "reference", "") and not inv.vendor_gstin:
                inv.vendor_gstin = gval
            elif current_section == "buyer" and not inv.bill_to_gstin:
                inv.bill_to_gstin = gval

        # Invoice / Document number
        m_docno = re.search(r"(?i)^(?:document\s*no\.?|invoice\s*no\.?|credit\s*note\s*no\.?)\s*[:\-]\s*([A-Z0-9\-/]+)", ln)
        if m_docno and not inv.invoice_number:
            inv.invoice_number = m_docno.group(1).strip()
        m_inv_hdr = re.search(r"(?i)^invoice\s+([A-Z]{1,6}-\d{2,4}-\d{2,6}|[A-Z0-9\-]{4,24})$", ln)
        if m_inv_hdr and not inv.invoice_number:
            inv.invoice_number = m_inv_hdr.group(1).strip()

        # Reference / Original invoice
        m_ref = re.search(r"(?i)^(?:po\s*/\s*original\s+invoice|original\s+invoice|purchase\s+reference)\s*[:\-]\s*(.+)$", ln)
        if m_ref and not inv.reference_number:
            inv.reference_number = m_ref.group(1).strip()

        # Date & Currency
        m_cur = re.search(r"(?i)\b(INR|USD|EUR|GBP)\b", ln)
        if m_cur and not inv.currency:
            inv.currency = m_cur.group(1).upper()
        m_date = re.search(r"(\d{1,2}\s+(?:JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)[A-Z]*\s+\d{4}|\d{2}[/-]\d{2}[/-]\d{4})", ln, re.I)
        if m_date and not inv.invoice_date:
            inv.invoice_date = m_date.group(1).strip()

    # Header bar fallback: e.g. "NST-441 | 02 DEC 2026 | INR"
    if not inv.invoice_number:
        for ln in lines[:12]:
            m_pipe = re.match(r"^([A-Z0-9]{2,12}-[A-Z0-9\-]+)\s*\|\s*(\d{1,2}\s+[A-Za-z]+\s+\d{4})", ln)
            if m_pipe:
                inv.invoice_number = m_pipe.group(1).strip()
                if not inv.invoice_date:
                    inv.invoice_date = m_pipe.group(2).strip()
                break

    # Extract line items from tables across pages
    line_item_idx = 0
    for pg in pages:
        for tbl in pg.tables:
            headers_low = [h.lower() for h in tbl.get("headers", [])]
            has_desc = any("description" in h or "goods" in h or "item" in h for h in headers_low)
            has_amt = any("taxable" in h or "amount" in h or "total" in h or "rate" in h for h in headers_low)
            if not (has_desc and has_amt):
                continue

            col_map: dict[str, int] = {}
            for idx_h, h in enumerate(headers_low):
                if "sku" in h:
                    col_map["sku"] = idx_h
                elif "description" in h or "goods" in h or "item" in h:
                    col_map["description"] = idx_h
                elif "hsn" in h or "sac" in h:
                    col_map["hsn"] = idx_h
                elif "qty" in h or "quantity" in h:
                    col_map["qty"] = idx_h
                elif "rate" in h or "unit price" in h or "price" in h:
                    col_map["rate"] = idx_h
                elif "gst" in h or "tax" in h and "taxable" not in h:
                    col_map["gst"] = idx_h
                elif "taxable" in h or "amount" in h:
                    col_map["amount"] = idx_h

            for row in tbl.get("rows", []):
                cells = row.get("cells", [])
                desc_idx = col_map.get("description")
                desc = cells[desc_idx].strip() if desc_idx is not None and desc_idx < len(cells) else ""
                if not desc or desc.lower().startswith(("total", "subtotal", "net taxable")):
                    continue

                qty_val = None
                unit_val = None
                if "qty" in col_map and col_map["qty"] < len(cells):
                    q_raw = cells[col_map["qty"]].strip()
                    m_qu = re.match(r"^(-?\d+(?:\.\d+)?)\s*([A-Za-z]+)?$", q_raw)
                    if m_qu:
                        qty_val = float(m_qu.group(1))
                        unit_val = m_qu.group(2)
                    else:
                        qty_val = _clean_number(q_raw)

                rate_val = _clean_number(cells[col_map["rate"]]) if "rate" in col_map and col_map["rate"] < len(cells) else None
                amt_val = _clean_number(cells[col_map["amount"]]) if "amount" in col_map and col_map["amount"] < len(cells) else None
                sku_val = cells[col_map["sku"]].strip() if "sku" in col_map and col_map["sku"] < len(cells) and cells[col_map["sku"]].strip() else None
                hsn_val = cells[col_map["hsn"]].strip() if "hsn" in col_map and col_map["hsn"] < len(cells) and cells[col_map["hsn"]].strip() else None
                tax_val = cells[col_map["gst"]].strip() if "gst" in col_map and col_map["gst"] < len(cells) and cells[col_map["gst"]].strip() else None

                inv.line_items.append(
                    ExtractedLineItem(
                        page_number=pg.page_number,
                        row_index=line_item_idx,
                        sku=sku_val,
                        description=desc,
                        hsn=hsn_val,
                        quantity=qty_val,
                        unit=unit_val,
                        unit_price=rate_val,
                        tax_rate=tax_val,
                        amount=amt_val,
                        source_text=" | ".join(c for c in cells if c),
                        bbox_json=tbl.get("bbox"),
                    )
                )
                line_item_idx += 1

    # Reconstruct rows from OCR bounding boxes when no structured PDF table was extracted
    if not inv.line_items:
        for pg in pages:
            ocr_blks = [b for b in pg.blocks if b.get("bbox") and b.get("block_type") == "ocr_line"]
            if not ocr_blks:
                continue
            # Group blocks by horizontal y0 band (16px tolerance)
            rows_by_y: list[list[dict[str, Any]]] = []
            for blk in sorted(ocr_blks, key=lambda b: (b["bbox"]["y0"], b["bbox"]["x0"])):
                placed = False
                for grp in rows_by_y:
                    if abs(grp[0]["bbox"]["y0"] - blk["bbox"]["y0"]) <= 18.0:
                        grp.append(blk)
                        placed = True
                        break
                if not placed:
                    rows_by_y.append([blk])
            for grp in rows_by_y:
                grp.sort(key=lambda b: b["bbox"]["x0"])
                row_txt = " | ".join(b["text"] for b in grp)
                # Look for rows ending with numeric amounts (e.g. SKU | Desc | HSN | Qty | Rate | GST | Taxable)
                if len(grp) >= 4:
                    last_amt = _clean_number(grp[-1]["text"])
                    if last_amt is not None and not any(k in row_txt.lower() for k in ("taxable", "subtotal", "igst", "amount due", "net taxable")):
                        # Find rate & qty from trailing cells
                        rate_v = _clean_number(grp[-3]["text"]) if len(grp) >= 4 else None
                        if rate_v is None and len(grp) >= 3:
                            rate_v = _clean_number(grp[-2]["text"])
                        qty_v = None
                        unit_v = None
                        for cell_b in grp[1:-2]:
                            mq = re.match(r"^(-?\d+(?:\.\d+)?)\s*([A-Za-z]+)?$", cell_b["text"].strip())
                            if mq and len(cell_b["text"].strip()) <= 10:
                                qty_v = float(mq.group(1))
                                unit_v = mq.group(2)
                        sku_v = grp[0]["text"].strip() if len(grp) >= 6 else None
                        desc_v = grp[1]["text"].strip() if len(grp) >= 6 else grp[0]["text"].strip()
                        inv.line_items.append(
                            ExtractedLineItem(
                                page_number=pg.page_number,
                                row_index=line_item_idx,
                                sku=sku_v,
                                description=desc_v,
                                hsn=grp[2]["text"].strip() if len(grp) >= 7 else None,
                                quantity=qty_v,
                                unit=unit_v,
                                unit_price=rate_v,
                                tax_rate=grp[-2]["text"].strip() if "%" in grp[-2]["text"] else None,
                                amount=last_amt,
                                source_text=row_txt,
                                bbox_json=grp[0]["bbox"],
                            )
                        )
                        line_item_idx += 1

    # Fallback regex line-item parser when tables were not detected (e.g. simple text PDF or OCR scan)
    if not inv.line_items:
        for pg in pages:
            pg_lines = [l.strip() for l in pg.normalized_text.splitlines() if l.strip()]
            for l_idx, ln in enumerate(pg_lines):
                # Pattern: "<desc> <qty|-> [UOM] <unit_price> <amount>" or OCR table line
                m_row = re.match(
                    r"^([A-Za-z0-9][A-Za-z0-9\s\-/,()]{2,60}?)\s+(\d+(?:\.\d+)?|-|—|N/A)\s+(?:[A-Z]{1,6}\s+)?(\d[\d,]*\.\d{2})\s+(?:\d+%\s+)?(-?\d[\d,]*\.\d{2})$",
                    ln,
                )
                if m_row:
                    desc = m_row.group(1).strip()
                    if any(k in desc.lower() for k in ("subtotal", "total", "igst", "cgst", "sgst", "amount due")):
                        continue
                    qty_v = _clean_number(m_row.group(2))
                    rate_v = _clean_number(m_row.group(3))
                    amt_v = _clean_number(m_row.group(4))
                    inv.line_items.append(
                        ExtractedLineItem(
                            page_number=pg.page_number,
                            row_index=line_item_idx,
                            sku=None,
                            description=desc,
                            hsn=None,
                            quantity=qty_v,
                            unit=None,
                            unit_price=rate_v,
                            tax_rate=None,
                            amount=amt_v,
                            source_text=ln,
                            bbox_json=None,
                        )
                    )
                    line_item_idx += 1
            # Also handle vertical text layout where Description / Qty / Unit price / Amount are on consecutive lines
            if not inv.line_items:
                try:
                    desc_pos = next(i for i, l in enumerate(pg_lines) if l.lower() == "description")
                    if desc_pos + 4 < len(pg_lines) and pg_lines[desc_pos + 1].lower() in ("qty", "quantity"):
                        i = desc_pos + 4
                        while i + 3 < len(pg_lines):
                            cand_desc = pg_lines[i]
                            if any(k in cand_desc.lower() for k in ("subtotal", "total", "tax", "amount due")):
                                break
                            q_v = _clean_number(pg_lines[i + 1])
                            r_v = _clean_number(pg_lines[i + 2])
                            a_v = _clean_number(pg_lines[i + 3])
                            if q_v is not None or r_v is not None or a_v is not None:
                                inv.line_items.append(
                                    ExtractedLineItem(
                                        page_number=pg.page_number,
                                        row_index=line_item_idx,
                                        sku=None,
                                        description=cand_desc,
                                        hsn=None,
                                        quantity=q_v,
                                        unit=None,
                                        unit_price=r_v,
                                        tax_rate=None,
                                        amount=a_v,
                                        source_text=f"{cand_desc} | {pg_lines[i+1]} | {pg_lines[i+2]} | {pg_lines[i+3]}",
                                    )
                                )
                                line_item_idx += 1
                                i += 4
                            else:
                                break
                except StopIteration:
                    pass

    # Extract summary amounts (subtotal, tax, displayed total)
    for i, ln in enumerate(lines):
        low = ln.lower()
        next_ln = lines[i + 1] if i + 1 < len(lines) else ""
        if "net taxable value" in low or low.startswith("subtotal"):
            val = _clean_number(re.sub(r".*?(-?\d[\d,]*\.\d{2}).*", r"\1", ln)) if re.search(r"\d[\d,]*\.\d{2}", ln) else _clean_number(next_ln)
            if val is not None:
                inv.subtotal_amount = val
        elif "igst on taxable" in low or "total tax" in low or re.match(r"^(igst|gst|tax)\b", low):
            val = _clean_number(re.sub(r".*?(-?\d[\d,]*\.\d{2}).*", r"\1", ln)) if re.search(r"\d[\d,]*\.\d{2}", ln) else _clean_number(next_ln)
            if val is not None:
                inv.tax_amount = val
        elif any(k in low for k in ("amount due", "printed total", "grand total", "total payable", "invoice total")) or low.startswith("total:") or low.startswith("total due"):
            val = _clean_number(re.sub(r".*?(-?\d[\d,]*\.\d{2}).*", r"\1", ln)) if re.search(r"\d[\d,]*\.\d{2}", ln) else _clean_number(next_ln)
            if val is not None:
                inv.displayed_total = val

    if inv.displayed_total is None and inv.subtotal_amount is not None:
        inv.displayed_total = inv.subtotal_amount

    # Calculate line item sum separately & flag mismatches WITHOUT silently modifying either
    amounts = [it.amount for it in inv.line_items if it.amount is not None]
    if amounts:
        inv.calculated_line_total = round(sum(amounts), 2)
        compare_target = inv.subtotal_amount if (inv.subtotal_amount is not None and inv.tax_amount is not None) else inv.displayed_total
        if compare_target is not None and abs(inv.calculated_line_total - compare_target) > 0.05:
            inv.total_mismatch_flag = True
            warnings.append(
                ExtractedWarning(
                    page_number=pages[-1].page_number if pages else 1,
                    warning_type="invoice_total_mismatch",
                    severity="warning",
                    message=(
                        f"Calculated sum of line items ({inv.calculated_line_total:.2f}) differs from "
                        f"printed subtotal/total ({compare_target:.2f}). Neither value was altered."
                    ),
                    source_text=f"calculated={inv.calculated_line_total:.2f} vs printed={compare_target:.2f}",
                )
            )
    if inv.subtotal_amount is not None and inv.tax_amount is not None and inv.displayed_total is not None:
        expected_gross = round(inv.subtotal_amount + inv.tax_amount, 2)
        if abs(expected_gross - inv.displayed_total) > 0.05:
            inv.total_mismatch_flag = True
            warnings.append(
                ExtractedWarning(
                    page_number=pages[-1].page_number if pages else 1,
                    warning_type="invoice_total_mismatch",
                    severity="warning",
                    message=(
                        f"Subtotal ({inv.subtotal_amount:.2f}) + Tax ({inv.tax_amount:.2f}) = {expected_gross:.2f} "
                        f"differs from Amount due as printed ({inv.displayed_total:.2f}). Neither value was altered."
                    ),
                    source_text=f"expected_gross={expected_gross:.2f} vs printed={inv.displayed_total:.2f}",
                )
            )

    # Record provenance for each extracted field
    inv.provenance_json = {
        k: v
        for k, v in {
            "vendor_name": _find_line_provenance(pages, inv.vendor_name),
            "vendor_gstin": _find_line_provenance(pages, inv.vendor_gstin),
            "manufacturer_name": _find_line_provenance(pages, inv.manufacturer_name),
            "manufacturer_gstin": _find_line_provenance(pages, inv.manufacturer_gstin),
            "bill_to_name": _find_line_provenance(pages, inv.bill_to_name),
            "invoice_number": _find_line_provenance(pages, inv.invoice_number),
            "reference_number": _find_line_provenance(pages, inv.reference_number),
            "displayed_total": _find_line_provenance(
                pages, f"{inv.displayed_total:,.2f}" if inv.displayed_total is not None else None
            ),
        }.items()
        if v is not None
    }
    return inv


def extract_document_bytes(
    data: bytes,
    mime_type: str,
    filename: str,
    max_pages: int = 100,
) -> DocumentExtractionResult:
    settings = get_settings()
    pages: list[ExtractedPage] = []
    warnings: list[ExtractedWarning] = []

    if mime_type == "application/pdf":
        try:
            pdf_doc = fitz.open(stream=data, filetype="pdf")
        except Exception as exc:
            raise ExtractionStageError(
                code="CORRUPT_OR_UNREADABLE_PDF",
                message=f"Unable to open PDF '{filename}': {exc}",
                stage="EXTRACTING",
                transient=False,
            )

        if pdf_doc.page_count == 0:
            raise ExtractionStageError(
                code="EMPTY_PDF",
                message=f"PDF '{filename}' has 0 pages",
                stage="EXTRACTING",
                transient=False,
            )
        if pdf_doc.page_count > max_pages:
            raise ExtractionStageError(
                code="MAX_PAGES_EXCEEDED",
                message=f"PDF has {pdf_doc.page_count} pages, exceeding limit of {max_pages}",
                stage="EXTRACTING",
                transient=False,
            )

        try:
            plumber_pdf = pdfplumber.open(io.BytesIO(data))
        except Exception as exc:
            pdf_doc.close()
            raise ExtractionStageError(
                code="CORRUPT_PDF_STREAM",
                message=f"pdfplumber could not parse '{filename}': {exc}",
                stage="EXTRACTING",
                transient=False,
            )

        try:
            for idx in range(pdf_doc.page_count):
                page_num = idx + 1
                fitz_page = pdf_doc[idx]
                plumber_page = plumber_pdf.pages[idx]
                rect = fitz_page.rect

                # 1. Inspect embedded selectable text first (selective OCR!)
                raw_text = fitz_page.get_text("text") or ""
                norm_embedded = _normalize_whitespace(raw_text)
                tables = _extract_tables_pymupdf(fitz_page)
                if not tables:
                    tables = _extract_tables_pdfplumber(plumber_page)

                blocks: list[dict[str, Any]] = []
                for b_idx, blk in enumerate(fitz_page.get_text("blocks")):
                    # blk = (x0, y0, x1, y1, text, block_no, block_type)
                    if len(blk) >= 7 and blk[6] == 0 and str(blk[4]).strip():
                        blocks.append({
                            "order": b_idx,
                            "text": _normalize_whitespace(str(blk[4])),
                            "bbox": {
                                "x0": round(float(blk[0]), 1),
                                "y0": round(float(blk[1]), 1),
                                "x1": round(float(blk[2]), 1),
                                "y1": round(float(blk[3]), 1),
                            },
                            "block_type": "embedded_text",
                        })

                has_images = len(fitz_page.get_images(full=True)) > 0
                needs_ocr = (len(norm_embedded) == 0) or (
                    has_images and len(norm_embedded) < settings.OCR_MIN_TEXT_CHARS_PER_PAGE
                )

                if not needs_ocr:
                    # Clean selectable text -> NO unnecessary OCR
                    pages.append(
                        ExtractedPage(
                            page_number=page_num,
                            extraction_method="embedded_text",
                            ocr_invoked=False,
                            ocr_engine=None,
                            ocr_confidence=None,
                            page_width=float(rect.width),
                            page_height=float(rect.height),
                            rotation_applied=0,
                            raw_text=raw_text,
                            normalized_text=norm_embedded,
                            blocks=blocks,
                            tables=tables,
                        )
                    )
                else:
                    # Render page directly to bounded RGB buffer (avoid intermediate PNG encode/decode copy)
                    pix = fitz_page.get_pixmap(dpi=settings.OCR_RENDER_DPI, colorspace=fitz.csRGB)
                    img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
                    del pix
                    try:
                        ocr_text, ocr_blocks, ocr_conf, ocr_engine, rot_deg, _ = _run_ocr_with_orientation(img)
                    finally:
                        img.close()
                        del img
                        gc.collect()
                    ocr_norm = _normalize_ocr_text(ocr_text)
                    combined_norm = _normalize_whitespace(
                        f"{norm_embedded}\n{ocr_norm}".strip() if norm_embedded else ocr_norm
                    )
                    method = "mixed" if norm_embedded else f"ocr_{ocr_engine}"
                    all_blocks = blocks + ocr_blocks
                    if not tables:
                        tables = _reconstruct_ocr_tables(ocr_blocks)

                    if ocr_conf < 0.68 or len(combined_norm) < 30:
                        warnings.append(
                            ExtractedWarning(
                                page_number=page_num,
                                warning_type="ambiguous_or_low_confidence_ocr",
                                severity="warning",
                                message=(
                                    f"Page {page_num} OCR confidence is {ocr_conf:.2f}; handwriting or scan regions "
                                    "may be ambiguous/illegible and require human review."
                                ),
                                source_text=combined_norm[:240] if combined_norm else None,
                            )
                        )
                    if any(k in combined_norm.lower() for k in ("handwrit", "illegible", "signature", "hold for review", "recheck")):
                        warnings.append(
                            ExtractedWarning(
                                page_number=page_num,
                                warning_type="handwriting_needs_review",
                                severity="info",
                                message=f"Page {page_num} contains handwritten annotations/entries; verify ambiguous text against original image.",
                                source_text=combined_norm[:200],
                            )
                        )

                    pages.append(
                        ExtractedPage(
                            page_number=page_num,
                            extraction_method=method,
                            ocr_invoked=True,
                            ocr_engine=ocr_engine,
                            ocr_confidence=round(ocr_conf, 3),
                            page_width=float(rect.width),
                            page_height=float(rect.height),
                            rotation_applied=rot_deg,
                            raw_text=ocr_text,
                            normalized_text=combined_norm,
                            blocks=all_blocks,
                            tables=tables,
                        )
                    )
        finally:
            plumber_pdf.close()
            pdf_doc.close()

    elif mime_type in ("image/png", "image/jpeg"):
        try:
            img = Image.open(io.BytesIO(data))
            img.load()
        except Exception as exc:
            raise ExtractionStageError(
                code="CORRUPT_IMAGE",
                message=f"Unable to decode image '{filename}': {exc}",
                stage="EXTRACTING",
                transient=False,
            )

        try:
            ocr_text, ocr_blocks, ocr_conf, ocr_engine, rot_deg, size = _run_ocr_with_orientation(img)
        finally:
            img.close()
            del img
            gc.collect()
        norm = _normalize_ocr_text(ocr_text)
        img_tables = _reconstruct_ocr_tables(ocr_blocks)
        if ocr_conf < 0.68 or len(norm) < 30:
            warnings.append(
                ExtractedWarning(
                    page_number=1,
                    warning_type="ambiguous_or_low_confidence_ocr",
                    severity="warning",
                    message=f"Image OCR confidence is {ocr_conf:.2f}; regions may require human review.",
                    source_text=norm[:240] if norm else None,
                )
            )
        if any(k in norm.lower() for k in ("handwrit", "illegible", "signature", "hold for review", "recheck")):
            warnings.append(
                ExtractedWarning(
                    page_number=1,
                    warning_type="handwriting_needs_review",
                    severity="info",
                    message="Page 1 contains handwritten annotations/entries; verify ambiguous text against original image.",
                    source_text=norm[:200],
                )
            )
        pages.append(
            ExtractedPage(
                page_number=1,
                extraction_method=f"ocr_{ocr_engine}",
                ocr_invoked=True,
                ocr_engine=ocr_engine,
                ocr_confidence=round(ocr_conf, 3),
                page_width=float(size[0]),
                page_height=float(size[1]),
                rotation_applied=rot_deg,
                raw_text=ocr_text,
                normalized_text=norm,
                blocks=ocr_blocks,
                tables=img_tables,
            )
        )
    else:
        raise ExtractionStageError(
            code="UNSUPPORTED_MIME",
            message=f"Unsupported MIME type: {mime_type}",
            stage="EXTRACTING",
            transient=False,
        )

    full_text = "\n".join(p.normalized_text for p in pages)
    all_tables = [t for p in pages for t in p.tables]
    doc_type = _detect_document_type(full_text, all_tables)

    invoices: list[ExtractedInvoiceData] = []
    inv = _extract_invoice_structured(pages, doc_type, warnings)
    if inv is not None:
        invoices.append(inv)

    # Structured export summary for registers, notices, registrations, agreements
    structured_data: dict[str, Any] = {
        "document_type": doc_type,
        "page_count": len(pages),
        "ocr_pages": [p.page_number for p in pages if p.ocr_invoked],
        "table_count": len(all_tables),
        "tables": [
            {
                "page_number": p.page_number,
                "headers": t["headers"],
                "row_count": t["row_count"],
                "rows": [r["named"] for r in t["rows"]],
                "bbox": t.get("bbox"),
            }
            for p in pages
            for t in p.tables
        ],
    }

    # Extract key entities for registration / notice / agreement documents cleanly
    entities: dict[str, Any] = {}
    gstin_matches = re.findall(r"(?i)gstin(?:\s+sample)?\s*[:\-]\s*([A-Z0-9\-]{6,32})", full_text)
    if gstin_matches:
        entities["gstins_mentioned"] = list(dict.fromkeys(gstin_matches))
    legal_matches = re.findall(r"(?i)(?:legal\s+name|registrant|manufacturer|carrier|consignee)\s*[:\-]\s*([^\n]+)", full_text)
    if legal_matches:
        entities["named_parties"] = [m.strip() for m in legal_matches[:10]]
    if entities:
        structured_data["entities"] = entities

    return DocumentExtractionResult(
        page_count=len(pages),
        document_type=doc_type,
        pages=pages,
        warnings=warnings,
        invoices=invoices,
        structured_data=structured_data,
    )
