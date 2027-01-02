"""Bulk xlwings integration for Shoonya ticks on the existing symbols sheet."""
from __future__ import annotations

from datetime import datetime
from threading import RLock

class ShoonyaExcel:
    HEADERS = ["Shoonya LTP", "Open", "High", "Low", "Volume", "Last Update"]

    def __init__(self, workbook_path=None, sheet_name="symbols", symbol_column="A",
                 output_start_cell="B1"):
        from .config import excel_path, symbols_sheet
        self.workbook_path = workbook_path or excel_path()
        self.sheet_name = sheet_name or symbols_sheet()
        self.symbol_column = symbol_column
        self.output_start_cell = output_start_cell
        self._lock = RLock()
        self._xw = None
        self._book = None
        self._sheet = None
        self._row_by_symbol = {}

    def open(self):
        import xlwings as xw
        self._xw = xw
        self._book = xw.Book(str(self.workbook_path))
        self._sheet = self._book.sheets[self.sheet_name]
        values = self._sheet.range(f"{self.symbol_column}2").expand("down").value
        if values is None:
            values = []
        elif not isinstance(values, list):
            values = [values]
        self._row_by_symbol = {
            str(value).strip().upper(): index + 2
            for index, value in enumerate(values) if value not in (None, "")
        }
        start = self._sheet.range(self.output_start_cell)
        self._output_row = start.row
        self._output_col = start.column
        start.value = [self.HEADERS]
        return list(self._row_by_symbol)

    def update_ticks(self, latest_by_symbol):
        if self._sheet is None:
            raise RuntimeError("Call ShoonyaExcel.open() first.")
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._lock:
            for symbol, tick in latest_by_symbol.items():
                row = self._row_by_symbol.get(str(symbol).upper())
                if row is None:
                    continue
                values = [[
                    tick.get("lp", tick.get("ltp", "")),
                    tick.get("o", tick.get("open", "")),
                    tick.get("h", tick.get("high", "")),
                    tick.get("l", tick.get("low", "")),
                    tick.get("v", tick.get("volume", "")),
                    stamp,
                ]]
                first = self._xw.utils.col_name(self._output_col)
                last = self._xw.utils.col_name(self._output_col + len(self.HEADERS) - 1)
                self._sheet.range(
                    f"{first}{row}:{last}{row}"
                ).value = values
            self._book.save()
