"""The main window: navigation, pages, and the wiring to the backend."""

from __future__ import annotations

import ctypes
import json
import sys
from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QCloseEvent, QIcon
from PySide6.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QListWidget, QMainWindow, QMessageBox,
    QSizePolicy, QStackedWidget, QVBoxLayout, QWidget
)

from app.core.chat_store import Chat, ChatStore
from app.core.config import (
    CONFIG_DIR, PROJECT_ROOT, STUDY_DIR, ConfigError, ServerConfig, Settings,
    load_servers, load_settings, save_servers, save_settings
)
from app.gui.backend import ApprovalRequest, Backend
from app.gui.chat import ChatPage
from app.gui.chat_list import ChatList
from app.gui.checkup_page import CheckupPage
from app.gui.dashboard import DashboardPage
from app.gui.history_page import HistoryPage
from app.gui.servers_page import ServersPage
from app.gui.settings_page import SettingsPage
from app.gui.study_page import StudyPage
from app.gui.theme import apply_theme


ICON = PROJECT_ROOT / "app" / "gui" / "atlas.ico"
LOGO_SIZE = QSize(38, 38)


class MainWindow(QMainWindow):

    def __init__(
        self,
        settings: Settings,
        servers: list[ServerConfig],
        store: ChatStore | None = None,
        study_folder: Path = STUDY_DIR,
    ) -> None:
        super().__init__()
        self._store = store or ChatStore()
        self._open_chat: Chat | None = None  # None until the first question
        self._settings = settings
        self._servers = servers
        self._approval: QMessageBox | None = None
        self.setWindowTitle("ATLAS")
        self.resize(1080, 720)

        self.backend = Backend(study_folder)
        self.chat = ChatPage()
        self.dashboard = DashboardPage()
        self.checkup = CheckupPage()
        self.study = StudyPage()
        self.servers_page = ServersPage()
        self.history = HistoryPage()
        self.settings_page = SettingsPage(settings)

        self._pages = QStackedWidget()
        self.navigation = QListWidget()
        self.navigation.setAccessibleName("Pages")

        for name, page in (
            ("Chat", self.chat),
            ("Study", self.study),
            ("Dashboard", self.dashboard),
            ("Check-up", self.checkup),
            ("Servers", self.servers_page),
            ("History", self.history),
            ("Settings", self.settings_page),
        ):
            self.navigation.addItem(name)
            self._pages.addWidget(page)

        # The pages take only the room they need. The chats get the rest.
        self.navigation.setSizeAdjustPolicy(
            QListWidget.SizeAdjustPolicy.AdjustToContents
        )
        self.navigation.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed
        )
        self.navigation.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.navigation.currentRowChanged.connect(self._pages.setCurrentIndex)
        self.navigation.setCurrentRow(0)

        self.logo = QLabel()
        self.logo.setPixmap(QIcon(str(ICON)).pixmap(LOGO_SIZE, self.devicePixelRatioF()))
        self.chats = ChatList()
        brand = QLabel("ATLAS")
        brand.setObjectName("brand")
        heading = QHBoxLayout()
        heading.setContentsMargins(16, 18, 16, 6)
        heading.setSpacing(10)
        heading.addWidget(self.logo)
        heading.addWidget(brand, 1)
        tagline = QLabel("Engineering assistant")
        tagline.setObjectName("tagline")
        self._model_label = QLabel()
        self._model_label.setObjectName("tagline")
        self._model_label.setWordWrap(True)

        sidebar = QWidget()
        sidebar.setObjectName("sidebar")
        sidebar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        sidebar.setFixedWidth(230)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(0, 0, 1, 0)
        side.setSpacing(0)
        side.addLayout(heading)
        side.addWidget(tagline)
        side.addWidget(self.navigation)
        side.addWidget(self.chats, 1)
        side.addWidget(self._model_label)

        central = QWidget()
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(sidebar)
        layout.addWidget(self._pages, 1)
        self.setCentralWidget(central)

        self._connect_signals()
        self._show_chats()
        self.servers_page.set_configs(servers)
        self.dashboard.set_interval(settings.dashboard_refresh_seconds)
        self._start_backend()

    def show_page(self, page: QWidget) -> None:
        self.navigation.setCurrentRow(self._pages.indexOf(page))

    def _connect_signals(self) -> None:
        backend = self.backend
        backend.ready.connect(self._on_ready)
        backend.model_ready.connect(self._on_model_ready)
        backend.model_failed.connect(self._on_model_failed)
        backend.models_listed.connect(self.settings_page.set_models)
        backend.agent_event.connect(self.chat.show_event)
        backend.conversation_changed.connect(self._keep_messages)
        backend.answer_ready.connect(self.chat.show_answer)
        backend.answer_failed.connect(self.chat.show_failure)
        # After the page has shown the answer, so that it is saved too.
        backend.answer_ready.connect(self._save_chat)
        backend.answer_failed.connect(self._save_chat)
        backend.approval_needed.connect(self._ask_approval)
        backend.approval_withdrawn.connect(self._close_approval)
        backend.servers_changed.connect(self.servers_page.set_live)
        backend.history_changed.connect(self.history.set_records)
        backend.dashboard_updated.connect(self.dashboard.update_readings)
        backend.checkup_ready.connect(self.checkup.show_report)
        backend.checkup_failed.connect(self.checkup.show_failure)
        backend.notice.connect(self._show_notice)

        # Saved before it is answered, so that a crash cannot lose the question.
        self.chat.question_asked.connect(self._save_question)
        self.chat.question_asked.connect(backend.ask)
        self.chat.stop_requested.connect(backend.cancel)
        self.chat.new_requested.connect(self._new_chat)
        self.chat.busy_changed.connect(self.chats.set_busy)
        # Queued: opening a chat rebuilds the list that is reporting the click.
        self.chats.opened.connect(
            self._reopen_chat, Qt.ConnectionType.QueuedConnection
        )
        self.chats.delete_requested.connect(self._ask_to_delete)
        self.dashboard.refresh_requested.connect(backend.refresh_dashboard)
        self.checkup.requested.connect(backend.check_pc)
        study = backend.study
        study.listed.connect(self.study.set_guides)
        study.opened.connect(self.study.open_guide)
        study.changed.connect(self.study.update_guide)
        study.progress.connect(self.study.show_progress)
        study.working.connect(self.study.set_working)
        study.working.connect(self.chat.set_model_shared)
        study.failed.connect(self.study.show_failure)
        self.study.create_requested.connect(study.create)
        self.study.add_requested.connect(study.add_files)
        self.study.go_on_requested.connect(study.go_on)
        self.study.stop_requested.connect(study.stop)
        self.study.quiz_requested.connect(study.new_quiz)
        self.study.open_requested.connect(study.open)
        self.study.rename_requested.connect(study.rename)
        self.study.delete_requested.connect(study.delete)
        self.servers_page.reconnect_requested.connect(backend.reconnect)
        self.servers_page.configuration_changed.connect(self._save_servers)
        self.settings_page.saved.connect(self._save_settings)
        self.settings_page.models_requested.connect(backend.check_model)

    def _start_backend(self) -> None:
        self.chat.set_available(False, "Starting the MCP servers...")
        self._model_label.setText("Starting...")
        self.backend.start(self._settings, self._servers)

    # ------------------------------------------------------------------
    # Backend events
    # ------------------------------------------------------------------

    def _on_ready(self, errors: dict) -> None:
        self.chat.set_available(False, "Looking for the language model...")

        if errors:
            self._show_notice("\n\n".join(errors.values()))

        if self.dashboard.isVisible():
            self.backend.refresh_dashboard()

    def _on_model_ready(self, name: str) -> None:
        self._model_label.setText(f"Model: {name}")
        self.chat.set_available(True, "")

    def _on_model_failed(self, message: str) -> None:
        self._model_label.setText("No model")
        self.chat.set_available(
            False, f"{message} Then press 'Refresh models' in Settings."
        )

    def _ask_approval(self, request: ApprovalRequest) -> None:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("ATLAS needs your approval")
        # These details come from servers and the model: never treat them as HTML.
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(f"Allow ATLAS to run '{request.tool.name}'?")
        box.setInformativeText(
            f"{request.tool.description}\n\n"
            f"Server: {request.tool.server}\n"
            f"Arguments: {json.dumps(request.arguments, indent=2, ensure_ascii=False)}"
        )
        allow = box.addButton("Allow once", QMessageBox.ButtonRole.AcceptRole)
        deny = box.addButton("Don't allow", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(deny)
        box.setEscapeButton(deny)
        box.finished.connect(lambda _: request.answer(box.clickedButton() is allow))
        self._approval = box
        box.open()

    def _close_approval(self) -> None:
        if self._approval:
            self._approval.close()
            self._approval = None

    def _show_notice(self, message: str) -> None:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("ATLAS")
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(message)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        box.open()

    # ------------------------------------------------------------------
    # Chats
    # ------------------------------------------------------------------

    def _show_chats(self) -> None:
        current = self._open_chat.id if self._open_chat else None
        self.chats.set_chats(self._store.list(), current)

    def _save_question(self, question: str) -> None:
        if self._open_chat is None:
            self._open_chat = Chat.start(question)

        self._save_chat()

    def _keep_messages(self, messages: list[dict]) -> None:
        if self._open_chat:
            self._open_chat.messages = messages

    def _save_chat(self) -> None:
        if self._open_chat is None:
            return

        self._open_chat.entries = self.chat.entries()

        try:
            self._store.save(self._open_chat)
        except OSError as error:
            self._show_notice(f"This chat could not be saved: {error}")

        self._show_chats()

    def _new_chat(self) -> None:
        self._open_chat = None
        self.backend.open_conversation([])
        self._show_chats()

    def _reopen_chat(self, chat_id: str) -> None:
        self.show_page(self.chat)

        if self._open_chat and self._open_chat.id == chat_id:
            return

        chat = self._store.load(chat_id)

        if chat is None:
            self._show_notice("This chat can no longer be read.")
            return

        self._open_chat = chat
        self.chat.show_chat(chat.entries)
        self.backend.open_conversation(chat.messages)
        self._show_chats()

    def _ask_to_delete(self, chat_id: str) -> None:
        title = next(chat.title for chat in self._store.list() if chat.id == chat_id)
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("Delete chat")
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText("Delete this chat from your computer?")
        box.setInformativeText(f"{title}\n\nThis cannot be undone.")
        delete = box.addButton("Delete", QMessageBox.ButtonRole.DestructiveRole)
        cancel = box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(cancel)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        delete.clicked.connect(lambda: self._delete_chat(chat_id))
        box.open()

    def _delete_chat(self, chat_id: str) -> None:
        try:
            self._store.delete(chat_id)
        except OSError as error:
            self._show_notice(f"The chat could not be deleted: {error}")
            return

        if self._open_chat and self._open_chat.id == chat_id:
            self.chat.show_chat([])
            self._new_chat()
        else:
            self._show_chats()

    # ------------------------------------------------------------------
    # Saving
    # ------------------------------------------------------------------

    def _save_settings(self, settings: Settings) -> None:
        try:
            save_settings(settings)
        except OSError as error:
            self._show_notice(f"The settings could not be saved: {error}")

        self._settings = settings
        self.dashboard.set_interval(settings.dashboard_refresh_seconds)
        self._start_backend()

    def _save_servers(self, servers: list[ServerConfig]) -> None:
        try:
            save_servers(servers)
        except OSError as error:
            self._show_notice(f"The server list could not be saved: {error}")

        self._servers = servers
        self.servers_page.set_configs(servers)
        self._start_backend()

    def closeEvent(self, event: QCloseEvent) -> None:
        self.hide()
        self.backend.shutdown()
        super().closeEvent(event)


# Windows groups taskbar buttons by this name. The Start menu entry has it too, so
# that ATLAS gets its own button and icon instead of Python's.
APP_ID = "ATLAS.EngineeringAssistant"


def create_application() -> QApplication:
    if sys.platform == "win32":
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)

    application = QApplication.instance() or QApplication(sys.argv[:1])
    application.setApplicationName("ATLAS")
    application.setWindowIcon(QIcon(str(ICON)))
    application.setStyle("Fusion")
    apply_theme(application)
    application.styleHints().colorSchemeChanged.connect(
        lambda _: apply_theme(application)
    )

    return application


def run_gui() -> int:
    application = create_application()

    try:
        window = MainWindow(load_settings(), load_servers())
    except ConfigError as error:
        QMessageBox.critical(
            None, "ATLAS",
            f"Configuration problem:\n\n{error}\n\nThe files are in {CONFIG_DIR}",
        )
        return 2

    window.show()

    return application.exec()
