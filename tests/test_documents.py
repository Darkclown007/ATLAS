import docx
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from app.servers.documents import server as documents


def test_read_pdf_pages(project):
    whole = documents.read_pdf("report.pdf")
    second = documents.read_pdf("report.pdf", first_page=2)

    assert whole["total_pages"] == 2
    assert "42 litres" in whole["text"]
    assert "42 litres" not in second["text"]
    assert "inlet seal" in second["text"]


def test_page_range_is_checked(project):
    with pytest.raises(ToolError):
        documents.read_pdf("report.pdf", first_page=9)


def test_read_word_document_with_a_table(project):
    file = docx.Document()
    file.add_heading("Motor data", 1)
    file.add_paragraph("The motor runs at 1500 rpm.")
    table = file.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Voltage"
    table.cell(0, 1).text = "400 V"
    file.save(project / "motor.docx")

    text = documents.read_document("motor.docx")["text"]

    assert "1500 rpm" in text
    assert "Voltage | 400 V" in text
    assert documents.summarise_document("motor.docx")["headings"] == ["Motor data"]


def test_summary_material(project):
    summary = documents.summarise_document("report.pdf")

    assert "pump" in summary["key_terms"]
    assert any("seal" in sentence for sentence in summary["key_sentences"])


def test_damaged_and_unsupported_files(project):
    (project / "bad.pdf").write_bytes(b"this is not a pdf")
    (project / "picture.png").write_bytes(b"\x89PNG")

    for name in ("bad.pdf", "picture.png"):
        with pytest.raises(ToolError):
            documents.read_document(name)
