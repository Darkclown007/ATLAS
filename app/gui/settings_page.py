"""The settings page: model, file access and permissions."""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout,
    QLabel, QLineEdit, QListWidget, QPushButton, QScrollArea, QSpinBox,
    QVBoxLayout, QWidget
)

from app.core.config import ConfigError, Settings

AUTOMATIC = "Automatic (first model that can use tools)"


class SettingsPage(QWidget):

    saved = Signal(object)  # Settings
    models_requested = Signal()

    def __init__(self, settings: Settings) -> None:
        super().__init__()
        self._settings = settings

        self._model = QComboBox()
        self._url = QLineEdit()
        self._context = QSpinBox()
        self._context.setRange(1024, 262144)
        self._context.setSingleStep(1024)
        self._context.setSuffix(" tokens")
        self._temperature = QDoubleSpinBox()
        self._temperature.setRange(0, 2)
        self._temperature.setSingleStep(0.1)
        self._steps = QSpinBox()
        self._steps.setRange(1, 30)
        self._thinking = QCheckBox("Let the model reason first (slower)")
        self._refresh = QDoubleSpinBox()
        self._refresh.setRange(1, 60)
        self._refresh.setSuffix(" seconds")

        self._workspace = QLineEdit()
        browse = QPushButton("Browse...")
        browse.clicked.connect(self._choose_workspace)
        workspace = QHBoxLayout()
        workspace.addWidget(self._workspace, 1)
        workspace.addWidget(browse)

        self._roots = QListWidget()
        self._roots.setFixedHeight(90)
        add_root = QPushButton("Add...")
        remove_root = QPushButton("Remove")
        add_root.clicked.connect(self._add_root)
        remove_root.clicked.connect(
            lambda: self._roots.takeItem(self._roots.currentRow())
        )
        root_buttons = QVBoxLayout()
        root_buttons.addWidget(add_root)
        root_buttons.addWidget(remove_root)
        root_buttons.addStretch()
        roots = QHBoxLayout()
        roots.addWidget(self._roots, 1)
        roots.addLayout(root_buttons)

        self._approved = QLineEdit()
        self._approved.setPlaceholderText(
            "Tool names separated by commas, for example run_tests"
        )

        form = QFormLayout()
        form.setVerticalSpacing(12)
        form.addRow("Model", self._model)
        form.addRow("Ollama address", self._url)
        form.addRow("Context size", self._context)
        form.addRow("Temperature", self._temperature)
        form.addRow("Most tool rounds per question", self._steps)
        form.addRow("Reasoning", self._thinking)
        form.addRow("Current project", workspace)
        form.addRow("Folders ATLAS may read", roots)
        form.addRow("Run without asking", self._approved)
        form.addRow("Dashboard refresh", self._refresh)

        self._message = QLabel()
        self._message.setWordWrap(True)
        save = QPushButton("Save and apply")
        save.setObjectName("primary")
        save.clicked.connect(self._save)
        reload_models = QPushButton("Refresh models")
        reload_models.clicked.connect(self.models_requested)
        buttons = QHBoxLayout()
        buttons.addWidget(save)
        buttons.addWidget(reload_models)
        buttons.addStretch()

        title = QLabel("Settings")
        title.setObjectName("title")
        content = QWidget()
        inner = QVBoxLayout(content)
        inner.setContentsMargins(20, 20, 20, 20)
        inner.addWidget(title)
        inner.addLayout(form)
        inner.addWidget(self._message)
        inner.addLayout(buttons)
        inner.addStretch()

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidget(content)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(scroll)
        self._load(settings)

    def set_models(self, models: list[str]) -> None:
        chosen = self._model.currentData() or ""
        self._fill_models(models, chosen)

    def _fill_models(self, models: list[str], chosen: str) -> None:
        self._model.clear()
        self._model.addItem(AUTOMATIC, "")

        for model in models:
            self._model.addItem(model, model)

        index = self._model.findData(chosen)

        # Keep a saved model that is missing, instead of silently changing it.
        if index < 0:
            self._model.addItem(f"{chosen} (not found)", chosen)
            index = self._model.count() - 1

        self._model.setCurrentIndex(index)

    def _load(self, settings: Settings) -> None:
        self._fill_models([settings.model] if settings.model else [], settings.model)
        self._url.setText(settings.ollama_url)
        self._context.setValue(settings.context_tokens)
        self._temperature.setValue(settings.temperature)
        self._steps.setValue(settings.max_steps)
        self._thinking.setChecked(settings.thinking)
        self._refresh.setValue(settings.dashboard_refresh_seconds)
        self._workspace.setText(settings.workspace)
        self._roots.addItems(settings.allowed_roots)
        self._approved.setText(", ".join(settings.auto_approved_tools))

    def _choose_workspace(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, "Current project", self._workspace.text()
        )

        if folder:
            self._workspace.setText(folder)

    def _add_root(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Folder ATLAS may read")

        if folder:
            self._roots.addItem(folder)

    def _save(self) -> None:
        settings = replace(
            self._settings,
            model=self._model.currentData() or "",
            ollama_url=self._url.text().strip(),
            context_tokens=self._context.value(),
            temperature=round(self._temperature.value(), 2),
            max_steps=self._steps.value(),
            thinking=self._thinking.isChecked(),
            dashboard_refresh_seconds=self._refresh.value(),
            workspace=self._workspace.text().strip(),
            allowed_roots=[
                self._roots.item(row).text() for row in range(self._roots.count())
            ],
            auto_approved_tools=[
                name.strip() for name in self._approved.text().split(",") if name.strip()
            ],
        )

        try:
            settings.validate()
        except ConfigError as error:
            self._show_message(str(error), "error-text")
        else:
            self._settings = settings
            self._show_message("Saved. ATLAS is restarting its servers.", "muted")
            self.saved.emit(settings)

    def _show_message(self, text: str, style: str) -> None:
        self._message.setObjectName(style)
        self._message.setText(text)
        self._message.style().unpolish(self._message)
        self._message.style().polish(self._message)
