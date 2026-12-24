"""Builds a small project with known contents for the tests to work on."""

from pathlib import Path

REPORT_PAGES = [
    [
        "1. Pump Test Report",
        "The cooling pump was tested at three speeds during a two hour run.",
        "The pump reached a flow rate of 42 litres per minute at full speed.",
        "Bearing temperature stayed below 61 degrees during the whole test.",
    ],
    [
        "2. Conclusion",
        "The pump passed the test, but the inlet seal leaked at full speed.",
        "The inlet seal must be replaced before the pump is put into service.",
    ],
]

CRASHING_APP = '''\
def average(values):
    return sum(values) / len(values)


def main():
    readings = []
    print("Average reading:", average(readings))


if __name__ == "__main__":
    main()
'''

BROKEN_FILE = '''\
def greet(name)
    print("Hello", name)
'''

TEST_FILE = '''\
import unittest


class Arithmetic(unittest.TestCase):

    def test_addition(self):
        self.assertEqual(1 + 1, 2)

    def test_wrong(self):
        self.assertEqual(2 * 2, 5)
'''

LOG_FILE = """\
2026-01-05 10:00:01 INFO  Service started
2026-01-05 10:00:09 WARN  Disk queue is growing
2026-01-05 10:00:12 ERROR Could not connect to database at db01:5432: timed out
2026-01-05 10:00:13 INFO  Retrying in 5 seconds
"""


def build_project(folder: Path) -> Path:
    (folder / "app.py").write_text(CRASHING_APP, encoding="utf-8")
    (folder / "broken.py").write_text(BROKEN_FILE, encoding="utf-8")
    (folder / "test_sample.py").write_text(TEST_FILE, encoding="utf-8")
    (folder / "service.log").write_text(LOG_FILE, encoding="utf-8")
    (folder / "requirements.txt").write_text(
        "psutil>=5\nno-such-package-atlas  # missing on purpose\n", encoding="utf-8"
    )
    (folder / ".env").write_text("PASSWORD=not-a-real-one\n", encoding="utf-8")
    (folder / "report.pdf").write_bytes(make_pdf(REPORT_PAGES))

    return folder


def make_pdf(pages: list[list[str]]) -> bytes:
    """A minimal PDF with one line of text per entry."""
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count %d /Kids [%s] >>" % (
            len(pages),
            b" ".join(b"%d 0 R" % (4 + 2 * index) for index in range(len(pages))),
        ),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]

    for index, lines in enumerate(pages):
        text = b"".join(b"(%s) Tj 0 -20 Td " % line.encode("ascii") for line in lines)
        stream = b"BT /F1 12 Tf 50 750 Td " + text + b"ET"
        objects.append(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 3 0 R >> >> /Contents %d 0 R >>"
            % (5 + 2 * index)
        )
        objects.append(
            b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream)
        )

    output = bytearray(b"%PDF-1.4\n")
    offsets = []

    for number, body in enumerate(objects, start=1):
        offsets.append(len(output))
        output += b"%d 0 obj\n%s\nendobj\n" % (number, body)

    start = len(output)
    output += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    output += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    output += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1, start
    )

    return bytes(output)
