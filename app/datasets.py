"""真实数据接入：把用户上传的 Excel / CSV 转成只读 SQLite 数据集。

一次上传生成一个独立库文件，并写入 active 指针；业务查询会自动切到该数据集。
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
import sqlite3
import time
from pathlib import Path
from typing import Any

from .config import PROJECT_ROOT

UPLOAD_DIR = Path(os.environ.get("DATASET_DIR") or (PROJECT_ROOT / "data" / "uploads"))
MANIFEST_PATH = Path(
    os.environ.get("DATASET_MANIFEST") or (PROJECT_ROOT / "data" / "dataset.json")
)
MAX_FILE_BYTES = 25 * 1024 * 1024
MAX_ROWS_PER_SHEET = 200_000
ALLOWED_SUFFIXES = {".csv", ".txt", ".xlsx", ".xlsm"}


class DatasetError(Exception):
    """上传文件无法解析。"""


# ------------------------------------------------------------------ active 指针
def active_dataset() -> dict[str, Any] | None:
    if not MANIFEST_PATH.exists():
        return None
    try:
        data = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    path = Path(data.get("path", ""))
    if not path.exists():
        return None
    return data


def reset_dataset() -> None:
    if MANIFEST_PATH.exists():
        MANIFEST_PATH.unlink()


def _write_manifest(payload: dict[str, Any]) -> None:
    MANIFEST_PATH.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


# ------------------------------------------------------------------ 解析工具
def _decode(content: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gbk", "utf-16"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise DatasetError("文件编码无法识别，请另存为 UTF-8 或 GBK 后重试")


def _sniff_delimiter(sample: str) -> str:
    try:
        return csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
    except csv.Error:
        return ","


def _clean_name(raw: str, fallback: str) -> str:
    name = re.sub(r'["\r\n\t]', "", str(raw or "")).strip()
    return name or fallback


def _dedupe(columns: list[str]) -> list[str]:
    seen: dict[str, int] = {}
    result: list[str] = []
    for index, name in enumerate(columns, start=1):
        label = _clean_name(name, f"列{index}")
        if label in seen:
            seen[label] += 1
            label = f"{label}_{seen[label]}"
        else:
            seen[label] = 1
        result.append(label)
    return result


def _to_number(text: str) -> int | float | str | None:
    """去掉千分位/货币符号后转数字，失败则原样返回。"""
    cleaned = str(text).strip().replace(",", "").replace("，", "")
    if cleaned in ("", "-", "—", "NA", "N/A", "null", "None"):
        return None
    try:
        if re.fullmatch(r"[+-]?\d+", cleaned):
            return int(cleaned)
        return float(cleaned)
    except ValueError:
        return text


def _infer_column(values: list[Any]) -> str:
    has_number = False
    has_float = False
    for value in values:
        if value is None or value == "":
            continue
        if isinstance(value, bool):
            return "TEXT"
        if isinstance(value, int):
            has_number = True
        elif isinstance(value, float):
            has_number = True
            has_float = True
        else:
            return "TEXT"
    if not has_number:
        return "TEXT"
    return "REAL" if has_float else "INTEGER"


def _pick_header_index(rows: list[list[Any]]) -> int:
    """跳过合并单元格的标题行：选前几行里「有内容的列数最多、且不是长句」的那一行作表头。"""
    best_index, best_score = 0, -1
    for index, row in enumerate(rows[:6]):
        filled = [cell for cell in row if cell is not None and str(cell).strip()]
        if len(filled) < 2:
            continue
        longest = max(len(str(cell)) for cell in filled)
        score = len(filled) - (2 if longest > 40 else 0)
        if score > best_score:
            best_index, best_score = index, score
    return best_index


def _build_table(name: str, header: list[str], data_rows: list[list[Any]]) -> dict[str, Any]:
    columns = _dedupe(header)
    width = len(columns)
    rows: list[list[Any]] = []
    for raw in data_rows:
        if not any(str(cell).strip() for cell in raw):
            continue
        cells = list(raw[:width]) + [None] * (width - len(raw))
        rows.append([_to_number(cell) if isinstance(cell, str) else cell for cell in cells])
        if len(rows) >= MAX_ROWS_PER_SHEET:
            break

    sample = rows[:200]
    column_types = [_infer_column([row[i] for row in sample]) for i in range(width)]
    return {
        "name": name,
        "columns": columns,
        "types": column_types,
        "rows": rows,
        "row_count": len(rows),
    }


def _parse_csv(content: bytes, stem: str) -> list[dict[str, Any]]:
    text = _decode(content)
    delimiter = _sniff_delimiter(text[:4096])
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    rows = list(reader)
    if not rows:
        raise DatasetError("CSV 是空文件")
    header = rows[0]
    if not any(str(cell).strip() for cell in header):
        raise DatasetError("CSV 第一行不是有效表头")
    return [_build_table(_slug(stem), header, rows[1:])]


def _parse_xlsx(content: bytes, stem: str) -> list[dict[str, Any]]:
    from openpyxl import load_workbook

    try:
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001 - 交由上层给出可读提示
        raise DatasetError(f"Excel 解析失败：{exc}") from exc

    tables: list[dict[str, Any]] = []
    try:
        for sheet in workbook.worksheets:
            rows = [list(row) for row in sheet.iter_rows(values_only=True)]
            rows = [row for row in rows if any(cell is not None and str(cell).strip() for cell in row)]
            if len(rows) < 2:
                continue
            header_index = _pick_header_index(rows)
            header = [str(cell) if cell is not None else "" for cell in rows[header_index]]
            data_rows = rows[header_index + 1:]
            if not data_rows:
                continue
            table_name = _slug(f"{stem}_{sheet.title}" if len(workbook.worksheets) > 1 else stem)
            tables.append(_build_table(table_name, header, data_rows))
    finally:
        workbook.close()

    if not tables:
        raise DatasetError("Excel 里没有可用的数据表（至少需要表头 + 1 行数据）")
    return tables


def _slug(text: str) -> str:
    cleaned = re.sub(r"[^\w\u4e00-\u9fff]+", "_", str(text)).strip("_")
    return cleaned[:40] or "data"


def _write_sqlite(tables: list[dict[str, Any]], target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        target.unlink()
    conn = sqlite3.connect(target)
    try:
        for table in tables:
            column_sql = ", ".join(
                f'"{col}" {col_type}' for col, col_type in zip(table["columns"], table["types"])
            )
            conn.execute(f'CREATE TABLE "{table["name"]}" ({column_sql})')
            placeholders = ", ".join("?" for _ in table["columns"])
            conn.executemany(
                f'INSERT INTO "{table["name"]}" VALUES ({placeholders})', table["rows"]
            )
        conn.commit()
    finally:
        conn.close()


def save_dataset(filename: str, content: bytes) -> dict[str, Any]:
    suffix = Path(filename).suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        raise DatasetError("只支持 .csv / .xlsx / .xlsm 文件")
    if not content:
        raise DatasetError("文件内容为空")
    if len(content) > MAX_FILE_BYTES:
        raise DatasetError(f"文件超过 {MAX_FILE_BYTES // (1024 * 1024)} MB 上限")

    stem = _slug(Path(filename).stem)
    if suffix in (".xlsx", ".xlsm"):
        tables = _parse_xlsx(content, stem)
    else:
        tables = _parse_csv(content, stem)

    total_rows = sum(table["row_count"] for table in tables)
    if total_rows == 0:
        raise DatasetError("没有解析到数据行")

    dataset_id = f"ds_{int(time.time())}"
    target = UPLOAD_DIR / f"{dataset_id}.db"
    _write_sqlite(tables, target)

    manifest = {
        "id": dataset_id,
        "name": filename,
        "path": str(target),
        "tables": [table["name"] for table in tables],
        "table_meta": [
            {
                "name": table["name"],
                "rows": table["row_count"],
                "columns": table["columns"],
            }
            for table in tables
        ],
        "rows": total_rows,
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    _write_manifest(manifest)
    return manifest
