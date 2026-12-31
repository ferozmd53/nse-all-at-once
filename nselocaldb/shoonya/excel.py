"""xlwings bridge; writes only the six live cells starting at column B by default."""
from pathlib import Path
import xlwings as xw

class ExcelWings:
    FIELDS = ("ltp", "open", "high", "low", "close", "volume")
    def __init__(self, workbook="VII_CLASS.xlsm", sheet="symbols", symbol_column="A",
                 first_data_row=2, live_start_column="B", app=None):
        self.path, self.sheet_name = Path(workbook).expanduser().resolve(), sheet
        self.symbol_column, self.first_data_row = symbol_column, int(first_data_row)
        self.live_start_column, self.app = live_start_column, app
        self.book = self.ws = None

    def open(self):
        if self.app is None: self.app = xw.apps.active if xw.apps.count else xw.App(visible=True)
        for book in self.app.books:
            try:
                if Path(book.fullname).resolve() == self.path: self.book = book; break
            except Exception: pass
        if self.book is None: self.book = self.app.books.open(str(self.path))
        self.ws = self.book.sheets[self.sheet_name]
        return self

    def read_symbols(self):
        if self.ws is None: self.open()
        values = self.ws.range(f"{self.symbol_column}{self.first_data_row}").expand("down").value
        if values is None: return []
        if not isinstance(values, list): values = [values]
        return [str(v).strip() for v in values if v is not None and str(v).strip()]

    def write_tick(self, row, tick):
        if self.ws is None: self.open()
        self.ws.range(f"{self.live_start_column}{int(row)}").resize(1, 6).value = [[tick.get(k) for k in self.FIELDS]]

    def close(self, save=True):
        if self.book is not None and save: self.book.save()
