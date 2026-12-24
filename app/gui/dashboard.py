"""The dashboard page: live CPU, memory, GPU and disk readings.

The readings come from MCP tools through the backend; this page only draws them.
"""

from __future__ import annotations

from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QLabel, QProgressBar, QVBoxLayout, QWidget
)

HIGH = 90
RAISED = 75


class Meter(QFrame):
    """A titled bar with a figure and a line of detail."""

    def __init__(self, title: str) -> None:
        super().__init__()
        self.setObjectName("card")
        self._title = QLabel(title)
        self._title.setObjectName("muted")
        self._value = QLabel("...")
        self._value.setObjectName("figure")
        self._bar = QProgressBar()
        self._bar.setRange(0, 100)
        self._bar.setTextVisible(False)
        self._bar.setFixedHeight(8)
        self._bar.setAccessibleName(title)
        self._detail = QLabel("Waiting for the first reading")
        self._detail.setObjectName("muted")
        self._detail.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)

        for widget in (self._title, self._value, self._bar, self._detail):
            layout.addWidget(widget)

        layout.addStretch()

    def show_reading(self, percent: float | None, detail: str) -> None:
        self._value.setText("n/a" if percent is None else f"{percent:.0f}%")
        self._bar.setValue(round(percent or 0))
        level = "normal"

        if percent is not None and percent >= HIGH:
            level = "high"
        elif percent is not None and percent >= RAISED:
            level = "raised"

        # Say it in words too, so that colour is not the only signal.
        self._detail.setText(detail + (" (very high)" if level == "high" else ""))

        if self._bar.property("level") != level:
            self._bar.setProperty("level", level)
            self._bar.style().unpolish(self._bar)
            self._bar.style().polish(self._bar)


class DashboardPage(QWidget):

    refresh_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._cpu = Meter("CPU")
        self._memory = Meter("Memory")
        self._gpu = Meter("GPU")
        self._disks: dict[str, Meter] = {}

        self._grid = QGridLayout()
        self._grid.setSpacing(14)
        self._grid.setColumnStretch(0, 1)
        self._grid.setColumnStretch(1, 1)
        self._grid.addWidget(self._cpu, 0, 0)
        self._grid.addWidget(self._memory, 0, 1)
        self._grid.addWidget(self._gpu, 1, 0)

        title = QLabel("Dashboard")
        title.setObjectName("title")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.addWidget(title)
        layout.addLayout(self._grid)
        layout.addStretch()

        # Readings are taken only while the page is visible.
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.refresh_requested)

    def set_interval(self, seconds: float) -> None:
        self._timer.setInterval(int(seconds * 1000))

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh_requested.emit()
        self._timer.start()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._timer.stop()

    def update_readings(self, readings: dict) -> None:
        cpu, memory = readings["cpu"], readings["memory"]

        if error := _error(cpu):
            self._cpu.show_reading(None, error)
        else:
            self._cpu.show_reading(
                cpu["cpu_usage_percent"],
                f"{cpu['logical_processors']} logical processors",
            )

        if error := _error(memory):
            self._memory.show_reading(None, error)
        else:
            self._memory.show_reading(
                memory["usage_percent"],
                f"{memory['used_gb']} of {memory['total_gb']} GB in use",
            )

        self._show_gpu(readings["gpu"])
        self._show_disks(readings["disk"])

    def _show_gpu(self, gpu: dict) -> None:
        if error := _error(gpu):
            self._gpu.show_reading(None, error)
            return

        if not gpu["gpus"]:
            self._gpu.show_reading(None, "No NVIDIA GPU found")
            return

        card = gpu["gpus"][0]
        parts = [card["name"]]

        if card["temperature_celsius"] is not None:
            parts.append(f"{card['temperature_celsius']:.0f} °C")

        if card["memory_used_mb"] is not None and card["memory_total_mb"]:
            parts.append(
                f"{card['memory_used_mb'] / 1024:.1f} of "
                f"{card['memory_total_mb'] / 1024:.1f} GB memory"
            )

        self._gpu.show_reading(card["utilization_percent"], ", ".join(parts))

    def _show_disks(self, disks) -> None:
        if _error(disks):
            return

        for disk in disks:
            name = disk["drive"]

            if name not in self._disks:
                # The first three cells hold CPU, memory and GPU.
                position = 3 + len(self._disks)
                self._disks[name] = Meter(f"Disk {name}")
                self._grid.addWidget(self._disks[name], position // 2, position % 2)

            self._disks[name].show_reading(
                disk["usage_percent"],
                f"{disk['free_gb']} GB free of {disk['total_gb']} GB",
            )


def _error(reading) -> str | None:
    return reading.get("error") if isinstance(reading, dict) else None
