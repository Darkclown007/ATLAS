"""The list of previous chats in the sidebar."""

from __future__ import annotations

from datetime import datetime
from html import escape

from PySide6.QtCore import QPoint, QSize, Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QLabel, QListWidget, QListWidgetItem, QMenu, QStyledItemDelegate, QVBoxLayout,
    QWidget
)

from app.core.chat_store import Chat

_ID = Qt.ItemDataRole.UserRole


class _Row(QStyledItemDelegate):
    """Shortens a long title with dots. Qt would widen the row to fit it."""

    def sizeHint(self, option, index) -> QSize:
        return QSize(1, super().sizeHint(option, index).height())


class ChatList(QWidget):

    opened = Signal(str)            # chat id
    delete_requested = Signal(str)  # chat id

    def __init__(self) -> None:
        super().__init__()
        heading = QLabel("Previous chats")
        heading.setObjectName("section")
        self._empty = QLabel("Your chats will appear here.")
        self._empty.setObjectName("tagline")
        self._empty.setWordWrap(True)

        self.items = QListWidget()
        self.items.setObjectName("chats")
        self.items.setAccessibleName("Previous chats")
        self.items.setItemDelegate(_Row(self.items))
        self.items.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.items.setMinimumHeight(80)
        # A click opens a chat, and so does Enter.
        self.items.itemClicked.connect(self._open)
        self.items.itemActivated.connect(self._open)
        self.items.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.items.customContextMenuRequested.connect(self._show_menu)
        delete = QShortcut(QKeySequence(Qt.Key.Key_Delete), self.items)
        delete.setContext(Qt.ShortcutContext.WidgetShortcut)
        delete.activated.connect(lambda: self._delete(self.items.currentItem()))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(heading)
        layout.addWidget(self._empty)
        layout.addWidget(self.items, 1)
        layout.addStretch()

    def set_chats(self, chats: list[Chat], current: str | None) -> None:
        """Show these chats, and mark the one that is open."""
        position = self.items.verticalScrollBar().value()
        self.items.clear()

        for chat in chats:
            when = datetime.fromisoformat(chat.updated).strftime("%d %B %Y, %H:%M")
            item = QListWidgetItem(chat.title)
            item.setData(_ID, chat.id)
            # Titles are the user's own text: never treat them as HTML.
            item.setToolTip(f"<p>{escape(chat.title)}</p><p>{when}</p>")
            self.items.addItem(item)

            if chat.id == current:
                self.items.setCurrentItem(item)

        self.items.verticalScrollBar().setValue(position)
        self.items.setVisible(bool(chats))
        self._empty.setVisible(not chats)

    def set_busy(self, busy: bool) -> None:
        self.items.setEnabled(not busy)
        self.setToolTip("Wait for the answer, or press Stop." if busy else "")

    def _open(self, item: QListWidgetItem) -> None:
        self.opened.emit(item.data(_ID))

    def _delete(self, item: QListWidgetItem | None) -> None:
        if item:
            self.delete_requested.emit(item.data(_ID))

    def _show_menu(self, position: QPoint) -> None:
        item = self.items.itemAt(position)

        if item is None:
            return

        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        chat_id = item.data(_ID)
        menu.addAction("Open", lambda: self.opened.emit(chat_id))
        menu.addAction("Delete...", lambda: self.delete_requested.emit(chat_id))
        menu.popup(self.items.viewport().mapToGlobal(position))
