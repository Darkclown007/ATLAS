"""Colours and styles, for light and dark mode."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

LIGHT = {
    "window": "#f6f7f9", "surface": "#ffffff", "border": "#d9dde3",
    "text": "#1c2430", "muted": "#5b6675", "accent": "#0f6b7a",
    "accent_text": "#ffffff", "tint": "#dff0f2", "track": "#e4e8ec",
    "raised": "#b26a00", "high": "#b3261e", "disabled": "#8b95a1",
}
DARK = {
    "window": "#14181d", "surface": "#1d232a", "border": "#333c46",
    "text": "#e6eaee", "muted": "#a0abb7", "accent": "#4fb6c6",
    "accent_text": "#0b1418", "tint": "#1c3c43", "track": "#313a44",
    "raised": "#e0a03c", "high": "#f2867e", "disabled": "#6d7883",
}

_STYLE = """
#title {{ font-size: 17pt; font-weight: 600; padding-bottom: 6px; }}
#brand {{ font-size: 16pt; font-weight: 700; }}
#greeting {{ font-size: 22pt; font-weight: 600; }}
#tagline {{ color: {muted}; padding: 0 16px 14px 16px; }}
#muted {{ color: {muted}; }}
#section {{ color: {muted}; font-size: 9pt; padding: 16px 16px 6px 16px; }}
#subject {{ font-weight: 600; }}
#level {{ font-weight: 600; color: {muted}; }}
#level[level="problem"] {{ color: {high}; }}
#level[level="warning"] {{ color: {raised}; }}
#level[level="good"] {{ color: {accent}; }}
#error-text {{ color: {high}; }}
#figure {{ font-size: 24pt; font-weight: 600; }}
#sidebar {{ background: {surface}; border-right: 1px solid {border}; }}
#sidebar QListWidget {{ background: {surface}; border: none; outline: none; }}
#sidebar QListWidget::item {{ padding: 10px 16px; }}
#sidebar QListWidget::item:selected {{ background: {tint}; color: {text}; }}
#sidebar #chats::item {{ padding: 7px 16px; }}
#sidebar #chats::item:hover {{ background: {window}; }}
#sidebar #chats::item:selected {{ background: {track}; color: {text}; }}
#sidebar #chats::item:disabled {{ color: {disabled}; }}
#card, #message-atlas {{
    background: {surface}; border: 1px solid {border}; border-radius: 8px;
}}
#message-user {{ background: {tint}; border-radius: 8px; }}
#message-tool QLabel {{ color: {muted}; font-size: 9pt; }}
#message-error {{ border: 1px solid {high}; border-radius: 8px; }}
#message-error QLabel {{ color: {high}; }}
QPushButton {{
    background: {surface}; border: 1px solid {border}; border-radius: 6px;
    padding: 7px 14px;
}}
QPushButton:hover, QPushButton:focus {{ border-color: {accent}; }}
QPushButton:disabled {{ color: {disabled}; }}
#primary {{ background: {accent}; color: {accent_text}; border-color: {accent}; }}
#primary:disabled {{ background: {track}; color: {disabled}; border-color: {track}; }}
#question {{ font-size: 13pt; font-weight: 600; }}
#drop {{ background: {surface}; border: 2px dashed {border}; border-radius: 10px; }}
#guides::item {{ padding: 9px 12px; border-radius: 6px; }}
#guides::item:hover, #guides::item:selected {{ background: {tint}; color: {text}; }}
#option {{ text-align: left; }}
#option[result="right"] {{ border: 2px solid {accent}; background: {tint}; }}
#option[result="wrong"] {{ border: 2px solid {high}; }}
#option:disabled QLabel {{ color: {text}; }}
QTabWidget::pane {{ border: none; }}
QTabBar::tab {{
    background: transparent; color: {muted}; border: none; padding: 8px 16px;
    border-bottom: 2px solid transparent;
}}
QTabBar::tab:selected {{ color: {text}; border-bottom-color: {accent}; }}
QTabBar::tab:hover {{ color: {text}; }}
QTextBrowser {{
    background: {surface}; border: 1px solid {border}; border-radius: 6px;
}}
#example {{ padding: 6px 10px; font-size: 9pt; }}
QPlainTextEdit, QLineEdit, QListWidget, QTreeWidget, QTableWidget {{
    background: {surface}; border: 1px solid {border}; border-radius: 6px;
    padding: 5px; selection-background-color: {accent};
    selection-color: {accent_text};
}}
QPlainTextEdit:focus, QLineEdit:focus {{ border-color: {accent}; }}
QHeaderView::section {{
    background: {window}; color: {muted}; border: none;
    border-bottom: 1px solid {border}; padding: 6px;
}}
QProgressBar {{ background: {track}; border: none; border-radius: 4px; }}
QProgressBar::chunk {{ background: {accent}; border-radius: 4px; }}
QProgressBar[level="raised"]::chunk {{ background: {raised}; }}
QProgressBar[level="high"]::chunk {{ background: {high}; }}
"""


# The palette colours what the style sheet leaves alone. Check boxes and number
# boxes, for example, lose their marks and arrows when styled by a sheet.
_PALETTE = {
    QPalette.ColorRole.Window: "window",
    QPalette.ColorRole.WindowText: "text",
    QPalette.ColorRole.Base: "surface",
    QPalette.ColorRole.AlternateBase: "window",
    QPalette.ColorRole.Text: "text",
    QPalette.ColorRole.Button: "surface",
    QPalette.ColorRole.ButtonText: "text",
    QPalette.ColorRole.ToolTipBase: "surface",
    QPalette.ColorRole.ToolTipText: "text",
    QPalette.ColorRole.PlaceholderText: "muted",
    QPalette.ColorRole.Highlight: "accent",
    QPalette.ColorRole.HighlightedText: "accent_text",
    QPalette.ColorRole.Link: "accent",
    QPalette.ColorRole.Accent: "accent",
}


def apply_theme(application: QApplication) -> None:
    dark = application.styleHints().colorScheme() == Qt.ColorScheme.Dark
    colours = DARK if dark else LIGHT
    palette = QPalette()

    for role, name in _PALETTE.items():
        palette.setColor(role, QColor(colours[name]))

    for role in (
        QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText,
        QPalette.ColorRole.WindowText,
    ):
        palette.setColor(
            QPalette.ColorGroup.Disabled, role, QColor(colours["disabled"])
        )

    font = application.font()
    font.setPointSize(10)
    application.setFont(font)
    application.setPalette(palette)
    application.setStyleSheet(_STYLE.format(**colours))
