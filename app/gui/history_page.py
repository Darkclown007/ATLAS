"""The history page: which tools ran, with what result."""

from __future__ import annotations

import json

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QHeaderView, QLabel, QPlainTextEdit, QSplitter,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget
)

from app.core.mcp_manager import ExecutionRecord

COLUMNS = ["Time", "Tool", "Server", "Result", "Duration"]


class HistoryPage(QWidget):

    def __init__(self) -> None:
        super().__init__()
        self._records: list[ExecutionRecord] = []

        self._table = QTableWidget(0, len(COLUMNS))
        self._table.setHorizontalHeaderLabels(COLUMNS)
        self._table.verticalHeader().hide()
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.Stretch
        )
        self._table.itemSelectionChanged.connect(self._show_details)

        self._details = QPlainTextEdit()
        self._details.setReadOnly(True)
        self._details.setPlaceholderText("Select a tool run to see its result.")

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(self._table)
        splitter.addWidget(self._details)
        splitter.setSizes([300, 260])

        title = QLabel("Tool history")
        title.setObjectName("title")
        note = QLabel("Kept until ATLAS closes. Dashboard readings are not listed.")
        note.setObjectName("muted")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.addWidget(title)
        layout.addWidget(note)
        layout.addWidget(splitter, 1)

    def set_records(self, records: list[ExecutionRecord]) -> None:
        newest_first = records[::-1]

        if newest_first == self._records:
            return

        self._records = newest_first
        self._table.setRowCount(len(newest_first))

        for row, record in enumerate(newest_first):
            values = [
                record.timestamp.strftime("%H:%M:%S"),
                record.tool,
                record.server,
                "OK" if record.success else "Failed",
                f"{record.duration_ms / 1000:.1f} s",
            ]

            for column, value in enumerate(values):
                self._table.setItem(row, column, QTableWidgetItem(value))

        self._show_details()

    def _show_details(self) -> None:
        rows = self._table.selectionModel().selectedRows()

        if not rows or rows[0].row() >= len(self._records):
            self._details.clear()
            return

        record = self._records[rows[0].row()]
        self._details.setPlainText(
            f"Arguments: {json.dumps(record.arguments, ensure_ascii=False)}\n\n"
            f"{record.summary}"
        )
