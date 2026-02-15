"""WikiStatCells/{lang}/stats/ の統計ファイルを stats.jsonl に変換するモジュール。

各統計ファイル（CSV/XLSX/XLS）を1レコードにまとめ、シート構造を保持した JSONL を出力する。
既存の scripts/preprocess_stats.py（セル単位フラット出力）とは異なり、
ファイル単位・シート単位の構造を保持する点が特徴。
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

import openpyxl
import xlrd


# ---------------------------------------------------------------------------
# ドメインモデル
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class StatCell:
    """1セルの座標と値。row/col は 0-indexed。"""

    row: int
    col: int
    value: int | float | str


@dataclass
class StatRecord:
    """1統計ファイルに対応するレコード。"""

    filename: str                      # 元ファイル名（拡張子あり）
    stat_id: str                       # 識別子（ja: stem、en: filename）
    lang: str                          # "ja" or "en"
    format: str                        # "csv", "xlsx", "xls"
    sheets: dict[str, list[StatCell]]  # sheet_name → セル一覧

    @property
    def cell_count(self) -> int:
        return sum(len(cells) for cells in self.sheets.values())

    def to_dict(self) -> dict[str, Any]:
        return {
            "filename": self.filename,
            "stat_id": self.stat_id,
            "lang": self.lang,
            "format": self.format,
            "data": {
                sheet: [{"row": c.row, "col": c.col, "value": c.value} for c in cells]
                for sheet, cells in self.sheets.items()
            },
            "cell_count": self.cell_count,
        }


# ---------------------------------------------------------------------------
# 内部ユーティリティ
# ---------------------------------------------------------------------------


def _coerce_scalar(value: Any) -> Any:
    """セル値を JSON シリアライズ可能な型に正規化する。"""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, str):
        stripped = value.strip()
        if stripped == "":
            return None
        normalized = stripped.replace(",", "").replace("−", "-")
        try:
            if "." in normalized:
                return float(normalized)
            return int(normalized)
        except ValueError:
            return stripped
    return value


def _parse_csv(path: Path) -> dict[str, list[StatCell]]:
    """CSV ファイルを読み込み、sheet_name="csv" の1シートとして返す。"""
    cells: list[StatCell] = []
    with path.open(newline="", encoding="utf-8", errors="ignore") as handle:
        reader = csv.reader(handle)
        for row_idx, row in enumerate(reader):
            for col_idx, raw in enumerate(row):
                value = _coerce_scalar(raw)
                if value is None:
                    continue
                cells.append(StatCell(row=row_idx, col=col_idx, value=value))
    return {"csv": cells}


def _parse_xlsx(path: Path) -> dict[str, list[StatCell]]:
    """XLSX ファイルを読み込み、シート名をキーとする辞書を返す。"""
    sheets: dict[str, list[StatCell]] = {}
    workbook = openpyxl.load_workbook(path, data_only=True, read_only=True)
    try:
        for sheet in workbook.worksheets:
            cells: list[StatCell] = []
            for row_idx, row in enumerate(sheet.iter_rows(values_only=True)):
                for col_idx, raw in enumerate(row):
                    value = _coerce_scalar(raw)
                    if value is None:
                        continue
                    cells.append(StatCell(row=row_idx, col=col_idx, value=value))
            if cells:
                sheets[sheet.title] = cells
    finally:
        workbook.close()
    return sheets


def _coerce_xls_cell(cell: xlrd.sheet.Cell, datemode: int) -> Any:
    """xlrd セルを JSON シリアライズ可能な型に変換する。

    file_parser.py の XlsParser._parse_cell に相当するロジック。
    """
    ctype = cell.ctype
    if ctype == xlrd.XL_CELL_EMPTY:
        return None
    if ctype == xlrd.XL_CELL_TEXT:
        return _coerce_scalar(cell.value)
    if ctype == xlrd.XL_CELL_NUMBER:
        value = cell.value
        # xlrd は整数も float で返すため、整数に変換できる場合は int に戻す
        if int(value) == value:
            return int(value)
        return value
    if ctype == xlrd.XL_CELL_DATE:
        try:
            dt = xlrd.xldate.xldate_as_datetime(cell.value, datemode)
            return _coerce_scalar(dt)
        except Exception:
            return None
    if ctype == xlrd.XL_CELL_BOOLEAN:
        return bool(cell.value)
    return None


def _parse_xls(path: Path) -> dict[str, list[StatCell]]:
    """XLS ファイルを読み込み、シート名をキーとする辞書を返す。

    xlrd 2.x は真の BIFF 形式のみ対応。拡張子が .xls でも実体が xlsx (ZIP) の場合は
    openpyxl にフォールバックする（BriQ データセットの .xls は全件このケース）。
    openpyxl は拡張子 .xls を拒否するため、ファイルオブジェクト経由で渡す。
    """
    try:
        workbook = xlrd.open_workbook(str(path))
    except xlrd.biffh.XLRDError:
        # 実体が OOXML (ZIP) 形式 — ファイルオブジェクトで渡して拡張子チェックを回避
        # read_only は遅延読み込みのためファイルハンドルを with の中で使い切る
        sheets: dict[str, list[StatCell]] = {}
        with path.open("rb") as fh:
            wb = openpyxl.load_workbook(fh, data_only=True, read_only=True)
            try:
                for sheet in wb.worksheets:
                    cells: list[StatCell] = []
                    for row_idx, row in enumerate(sheet.iter_rows(values_only=True)):
                        for col_idx, raw in enumerate(row):
                            value = _coerce_scalar(raw)
                            if value is None:
                                continue
                            cells.append(StatCell(row=row_idx, col=col_idx, value=value))
                    if cells:
                        sheets[sheet.title] = cells
            finally:
                wb.close()
        return sheets

    biff_sheets: dict[str, list[StatCell]] = {}
    for sheet in workbook.sheets():
        cells = []
        for row_idx in range(sheet.nrows):
            for col_idx in range(sheet.ncols):
                value = _coerce_xls_cell(
                    sheet.cell(row_idx, col_idx), workbook.datemode
                )
                if value is None:
                    continue
                cells.append(StatCell(row=row_idx, col=col_idx, value=value))
        if cells:
            biff_sheets[sheet.name] = cells
    return biff_sheets


def _stat_id(lang: str, path: Path) -> str:
    """言語に応じた stat_id を返す。

    ja: ファイル名のステム（拡張子なし）
    en: ファイル名全体（拡張子あり）
    """
    if lang == "ja":
        return path.stem
    return path.name


def _save_jsonl(rows: list[dict[str, Any]], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------------------
# 公開インターフェース
# ---------------------------------------------------------------------------


def build_stats_jsonl(
    lang: str,
    dataset_root: Path,
) -> tuple[int, int]:
    """stats/ 配下の統計ファイルを stats.jsonl に変換する。

    Args:
        lang: 言語コード ("ja" or "en")
        dataset_root: WikiStatCells ディレクトリのルートパス

    Returns:
        (files_written, cells_written) のタプル
    """
    stats_dir = dataset_root / lang / "stats"
    output_path = dataset_root / lang / "stats.jsonl"

    records: list[StatRecord] = []

    for path in sorted(stats_dir.iterdir()):
        if not path.is_file():
            continue
        suffix = path.suffix.lower()

        if suffix == ".csv":
            sheets = _parse_csv(path)
        elif suffix == ".xlsx":
            sheets = _parse_xlsx(path)
        elif suffix == ".xls":
            sheets = _parse_xls(path)
        else:
            continue

        records.append(
            StatRecord(
                filename=path.name,
                stat_id=_stat_id(lang, path),
                lang=lang,
                format=suffix[1:],
                sheets=sheets,
            )
        )

    _save_jsonl([r.to_dict() for r in records], output_path)

    files_written = len(records)
    cells_written = sum(r.cell_count for r in records)
    return files_written, cells_written
