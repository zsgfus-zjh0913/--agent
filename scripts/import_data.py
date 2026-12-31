"""把 Excel / CSV 数据导入为 SQLite 业务库，供报表 Agent 直接查询。

用法：
    .venv\\Scripts\\python.exe scripts/import_data.py                    # 导入 data/import 下所有文件
    .venv\\Scripts\\python.exe scripts/import_data.py D:\\数据\\销售.xlsx   # 只导入指定文件
    .venv\\Scripts\\python.exe scripts/import_data.py --db data/business.db

导入完成后，把 .env 里的 DB_PATH 改为该文件路径（如 data/business.db）即可。
"""

from __future__ import annotations

import argparse
import csv
import io
import re
import sqlite3
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SRC = PROJECT_ROOT / "data" / "import"
DEFAULT_DB = PROJECT_ROOT / "data" / "business.db"

INT_PATTERN = re.compile(r"^-?\d{1,18}$")
THOUSANDS_PATTERN = re.compile(r"^-?\d{1,3}(,\d{3})+(\.\d+)?$")


def sanitize_table_name(raw: str) -> str:
    name = re.sub(r"[^0-9A-Za-z_\u4e00-\u9fff]+", "_", raw).strip("_")
    if not name:
        name = "table"
    if name[0].isdigit():
        name = f"t_{name}"
    return name


def normalize_value(value) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def infer_type(column_values: list[str | None]) -> str:
    values = [v for v in column_values if v is not None]
    if not values:
        return "TEXT"
    if all(INT_PATTERN.match(v) for v in values):
        return "INTEGER"
    numeric = []
    for v in values:
        if THOUSANDS_PATTERN.match(v):
            v = v.replace(",", "")
        try:
            float(v)
            numeric.append(v)
        except ValueError:
            return "TEXT"
    return "REAL" if any("." in v for v in numeric) else "INTEGER"


def convert_value(value: str | None, col_type: str):
    if value is None:
        return None
    if col_type == "INTEGER":
        try:
            return int(value.replace(",", "")) if THOUSANDS_PATTERN.match(value) else int(value)
        except ValueError:
            return None
    if col_type == "REAL":
        try:
            return float(value.replace(",", ""))
        except ValueError:
            return None
    return value


def read_csv(path: Path) -> list[list[str]]:
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "gbk", "utf-16"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ValueError(f"无法识别文件编码：{path.name}")

    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    reader = csv.reader(io.StringIO(text), dialect)
    return [[cell.strip() for cell in row] for row in reader if any(c.strip() for c in row)]


def read_xlsx(path: Path) -> dict[str, list[list[str]]]:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("读取 .xlsx 需要 openpyxl，请先执行 pip install openpyxl") from exc

    workbook = load_workbook(path, read_only=True, data_only=True)
    sheets: dict[str, list[list[str]]] = {}
    for sheet in workbook.worksheets:
        rows = []
        for row in sheet.iter_rows(values_only=True):
            values = [("" if cell is None else str(cell).strip()) for cell in row]
            if any(values):
                rows.append(values)
        if rows:
            sheets[sheet.title] = rows
    workbook.close()
    return sheets


def make_table(conn: sqlite3.Connection, table: str, rows: list[list[str]]) -> tuple[int, int]:
    header, body = rows[0], rows[1:]
    header = list(header)
    seen: dict[str, int] = {}
    columns: list[str] = []
    for index, name in enumerate(header):
        name = name or f"列{index + 1}"
        base = name
        if base in seen:
            seen[base] += 1
            name = f"{base}_{seen[base]}"
        else:
            seen[base] = 0
        columns.append(name)

    width = len(columns)
    normalized = [(row + [None] * width)[:width] for row in body]
    types = [
        infer_type([row[i] if row[i] != "" else None for row in normalized])
        for i in range(width)
    ]

    conn.execute(f'DROP TABLE IF EXISTS "{table}"')
    cols_sql = ", ".join(f'"{col}" {col_type}' for col, col_type in zip(columns, types))
    conn.execute(f'CREATE TABLE "{table}" ({cols_sql})')

    placeholders = ", ".join(["?"] * width)
    payload = [
        tuple(convert_value(row[i], types[i]) for i in range(width)) for row in normalized
    ]
    conn.executemany(f'INSERT INTO "{table}" VALUES ({placeholders})', payload)
    return len(payload), width


def collect_files(targets: list[str]) -> list[Path]:
    files: list[Path] = []
    if not targets:
        targets = [str(DEFAULT_SRC)]
    for target in targets:
        path = Path(target)
        if path.is_dir():
            files.extend(sorted(p for p in path.iterdir() if p.suffix.lower() in (".csv", ".xlsx", ".xls")))
        elif path.is_file():
            files.append(path)
        else:
            print(f"[跳过] 路径不存在：{path}")
    return files


def main() -> int:
    parser = argparse.ArgumentParser(description="导入 Excel / CSV 到 SQLite")
    parser.add_argument("paths", nargs="*", help="文件或目录，默认 data/import")
    parser.add_argument("--db", default=str(DEFAULT_DB), help="输出 SQLite 路径")
    parser.add_argument("--keep", action="store_true", help="保留已有同名表（默认先删除重建）")
    args = parser.parse_args()

    files = collect_files(args.paths)
    if not files:
        print(f"没有找到可导入的文件。请把 Excel / CSV 放到：{DEFAULT_SRC}")
        return 1

    db_path = Path(args.db)
    if not db_path.is_absolute():
        db_path = PROJECT_ROOT / db_path
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists() and not args.keep:
        db_path.unlink()

    conn = sqlite3.connect(db_path)
    summary: list[tuple[str, str, int, int]] = []
    try:
        for path in files:
            if path.suffix.lower() == ".csv":
                datasets = {path.stem: read_csv(path)}
            elif path.suffix.lower() == ".xlsx":
                datasets = read_xlsx(path)
            else:
                print(f"[跳过] 暂不支持 .xls，请另存为 .xlsx 或 .csv：{path.name}")
                continue

            multi_sheet = len(datasets) > 1
            for sheet_name, rows in datasets.items():
                if len(rows) < 2:
                    print(f"[跳过] {path.name} / {sheet_name}：没有数据行")
                    continue
                table = sanitize_table_name(f"{path.stem}_{sheet_name}" if multi_sheet else path.stem)
                row_count, col_count = make_table(conn, table, rows)
                summary.append((path.name, table, row_count, col_count))
        conn.commit()
    finally:
        conn.close()

    print(f"\n已生成业务库：{db_path}\n")
    for file_name, table, row_count, col_count in summary:
        print(f"  - {table:<28} {row_count:>7} 行 / {col_count} 列   （来自 {file_name}）")

    print("\n下一步：")
    print(f"  1) 把 .env 里的 DB_PATH 改成：{db_path.relative_to(PROJECT_ROOT) if db_path.is_relative_to(PROJECT_ROOT) else db_path}")
    print("  2) 重新双击「启动报表Agent.bat」，直接在页面上提问")
    print("  3) 若想让我按你的字段调优示例问题与口径说明，把表名和字段发我即可")
    return 0


if __name__ == "__main__":
    sys.exit(main())
