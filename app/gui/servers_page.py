"""The MCP servers page: status, tools, and adding or removing servers."""

from __future__ import annotations

import shlex

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget
)

from app.core.config import ConfigError, ServerConfig

SERVER_ROLE = Qt.ItemDataRole.UserRole


def parse_target(target: str) -> dict:
    """Read what the user typed as either a URL or a command with arguments."""
    if target.startswith(("http://", "https://")):
        return {"url": target}

    # posix=False keeps the backslashes in Windows paths.
    parts = [part.strip('"') for part in shlex.split(target, posix=False)]

    if not parts:
        raise ConfigError("Enter a command or a URL.")

    return {"command": parts[0], "args": parts[1:]}


class AddServerDialog(QDialog):

    def __init__(self, taken: set[str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Add an MCP server")
        self.setMinimumWidth(460)
        self.config: ServerConfig | None = None
        self._taken = taken
        self._name = QLineEdit()
        self._target = QLineEdit()
        self._target.setPlaceholderText("a command to run, or https://host/mcp")
        self._description = QLineEdit()
        self._error = QLabel()
        self._error.setObjectName("error-text")
        self._error.setWordWrap(True)

        form = QFormLayout()
        form.addRow("Name", self._name)
        form.addRow("Command or URL", self._target)
        form.addRow("Description", self._description)
        note = QLabel(
            "ATLAS will run this command on your computer, so only add servers "
            "you trust. Its tools will ask for your approval each time."
        )
        note.setWordWrap(True)
        note.setObjectName("muted")
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(note)
        layout.addWidget(self._error)
        layout.addWidget(buttons)

    def _save(self) -> None:
        name = self._name.text().strip()

        try:
            if name in self._taken:
                raise ConfigError(f"There is already a server named '{name}'.")

            self.config = ServerConfig(
                name=name,
                description=self._description.text().strip(),
                **parse_target(self._target.text().strip()),
            )
        except ValueError as error:
            self._error.setText(str(error))
        else:
            self.accept()


class ServersPage(QWidget):

    reconnect_requested = Signal(str)
    configuration_changed = Signal(list)  # list[ServerConfig]

    def __init__(self) -> None:
        super().__init__()
        self._configs: list[ServerConfig] = []
        self._live: dict[str, dict] = {}

        self._tree = QTreeWidget()
        self._tree.setHeaderLabels(["Server / tool", "Status", "Details"])
        self._tree.setColumnWidth(0, 240)
        self._tree.setColumnWidth(1, 160)
        self._tree.itemSelectionChanged.connect(self._update_buttons)

        self._reconnect = QPushButton("Reconnect")
        self._toggle = QPushButton("Turn off")
        self._remove = QPushButton("Remove")
        add = QPushButton("Add server...")
        self._reconnect.clicked.connect(
            lambda: self.reconnect_requested.emit(self._selected())
        )
        self._toggle.clicked.connect(self._toggle_selected)
        self._remove.clicked.connect(self._remove_selected)
        add.clicked.connect(self._add)

        buttons = QHBoxLayout()

        for button in (self._reconnect, self._toggle, self._remove):
            buttons.addWidget(button)

        buttons.addStretch()
        buttons.addWidget(add)

        title = QLabel("MCP servers")
        title.setObjectName("title")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.addWidget(title)
        layout.addWidget(self._tree, 1)
        layout.addLayout(buttons)
        self._update_buttons()

    def set_configs(self, configs: list[ServerConfig]) -> None:
        self._configs = configs
        self._draw()

    def set_live(self, servers: list[dict]) -> None:
        live = {server["name"]: server for server in servers}

        if live != self._live:
            self._live = live
            self._draw()

    def _draw(self) -> None:
        selected = self._selected()
        items = [
            self._tree.topLevelItem(row)
            for row in range(self._tree.topLevelItemCount())
        ]
        opened = {item.data(0, SERVER_ROLE) for item in items if item.isExpanded()}
        self._tree.clear()

        for config in self._configs:
            live = self._live.get(config.name, {})
            tools = live.get("tools", [])
            status = live.get("status", "starting") if config.enabled else "off"
            detail = live.get("error") or config.description

            if tools and config.enabled:
                status = f"{status}, {len(tools)} tools"

            item = QTreeWidgetItem([config.name, status, detail])
            item.setData(0, SERVER_ROLE, config.name)
            item.setToolTip(2, detail)

            if config.enabled:
                item.addChildren([QTreeWidgetItem([tool]) for tool in tools])

            self._tree.addTopLevelItem(item)
            item.setExpanded(config.name in opened)

            if config.name == selected:
                self._tree.setCurrentItem(item)

        self._update_buttons()

    def _selected(self) -> str | None:
        item = self._tree.currentItem()

        if item is None:
            return None

        return (item.parent() or item).data(0, SERVER_ROLE)

    def _config(self) -> ServerConfig | None:
        name = self._selected()
        return next((c for c in self._configs if c.name == name), None)

    def _update_buttons(self) -> None:
        config = self._config()
        self._reconnect.setEnabled(bool(config and config.enabled))
        self._toggle.setEnabled(config is not None)
        self._toggle.setText("Turn off" if not config or config.enabled else "Turn on")
        # The servers that come with ATLAS can be turned off but not removed.
        self._remove.setEnabled(bool(config and not config.module))

    def _toggle_selected(self) -> None:
        if config := self._config():
            config.enabled = not config.enabled
            self.configuration_changed.emit(self._configs)

    def _remove_selected(self) -> None:
        config = self._config()

        if config and QMessageBox.question(
            self, "Remove server", f"Remove '{config.name}' from ATLAS?"
        ) == QMessageBox.StandardButton.Yes:
            self._configs = [c for c in self._configs if c is not config]
            self.configuration_changed.emit(self._configs)

    def _add(self) -> None:
        dialog = AddServerDialog({c.name for c in self._configs}, self)

        if dialog.exec() and dialog.config:
            self._configs = [*self._configs, dialog.config]
            self.configuration_changed.emit(self._configs)
