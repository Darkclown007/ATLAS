"""Draws the ATLAS logo and writes app/gui/atlas.ico.

    python installer/make_icon.py            write the icon
    python installer/make_icon.py FOLDER     also save each size as a PNG there

The logo is a white "A" on black, in front of the Earth in black and white. The
coastlines below are rough outlines, good enough for an icon and nothing else.
"""

import math
import struct
import sys
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor, QGuiApplication, QImage, QPainter, QPainterPath, QPen, QPolygonF
)

ICON = Path(__file__).resolve().parents[1] / "app" / "gui" / "atlas.ico"
SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)

# The point of the Earth that faces the viewer: longitude and latitude.
CENTRE = (-40.0, 12.0)

# Longitude, latitude.
LAND = {
    "north america": [
        (-168, 66), (-156, 71), (-140, 70), (-125, 70), (-110, 68), (-95, 68),
        (-94, 72), (-85, 69), (-82, 67), (-87, 64), (-94, 60), (-92, 57), (-82, 55),
        (-80, 51), (-78, 55), (-77, 60), (-73, 62), (-66, 59), (-62, 57), (-56, 53),
        (-59, 50), (-66, 50), (-64, 47), (-61, 46), (-66, 44), (-70, 43), (-70, 41),
        (-74, 40), (-76, 36), (-81, 32), (-80, 26), (-82, 28), (-84, 30), (-90, 29),
        (-97, 27), (-97, 22), (-94, 18), (-91, 19), (-87, 21), (-88, 16), (-83, 15),
        (-83, 10), (-79, 9), (-80, 7), (-85, 10), (-92, 14), (-102, 18), (-106, 23),
        (-112, 30), (-110, 24), (-117, 32), (-121, 35), (-124, 41), (-124, 48),
        (-131, 55), (-140, 60), (-152, 60), (-160, 57), (-162, 60),
    ],
    "greenland": [
        (-73, 78), (-60, 82), (-35, 83), (-18, 80), (-20, 74), (-25, 70), (-38, 66),
        (-43, 60), (-50, 62), (-54, 68), (-55, 71), (-62, 76),
    ],
    "south america": [
        (-79, 9), (-72, 12), (-62, 10), (-52, 5), (-50, 0), (-44, -3), (-35, -6),
        (-35, -9), (-39, -15), (-41, -22), (-48, -26), (-53, -33), (-58, -35),
        (-57, -38), (-62, -39), (-65, -43), (-68, -50), (-68, -55), (-74, -52),
        (-74, -42), (-71, -30), (-70, -18), (-76, -14), (-81, -5), (-78, 2),
    ],
    "africa": [
        (-6, 36), (10, 37), (11, 33), (20, 31), (25, 32), (33, 31), (35, 27),
        (39, 18), (43, 12), (51, 12), (48, 5), (41, -2), (39, -8), (40, -15),
        (35, -21), (33, -27), (28, -33), (19, -35), (15, -27), (12, -17), (13, -8),
        (9, -1), (9, 4), (4, 6), (-4, 5), (-8, 4), (-13, 8), (-17, 14), (-17, 21),
        (-13, 28), (-9, 32),
    ],
    "eurasia": [
        (-9, 43), (-9, 37), (-5, 36), (0, 39), (3, 43), (9, 44), (12, 42), (16, 38),
        (18, 40), (13, 45), (19, 42), (23, 37), (26, 41), (28, 37), (36, 36),
        (35, 31), (35, 28), (43, 13), (52, 16), (59, 22), (56, 26), (48, 30),
        (57, 27), (67, 25), (73, 18), (77, 8), (80, 15), (88, 22), (94, 16),
        (98, 9), (103, 1), (101, 12), (109, 11), (107, 20), (121, 29), (122, 39),
        (129, 35), (135, 45), (141, 53), (156, 51), (163, 60), (179, 65), (170, 70),
        (140, 73), (105, 78), (80, 73), (68, 69), (45, 67), (40, 66), (33, 67),
        (41, 67), (28, 71), (15, 68), (5, 61), (7, 58), (11, 59), (13, 55), (18, 60),
        (22, 65), (25, 65), (21, 61), (29, 60), (21, 56), (18, 54), (10, 54),
        (8, 57), (8, 54), (2, 51), (-5, 48), (-1, 46), (-2, 43),
    ],
    "britain": [(-5, 50), (1, 51), (0, 53), (-2, 56), (-3, 59), (-6, 57), (-3, 54)],
    "ireland": [(-10, 52), (-6, 52), (-6, 55), (-9, 54)],
    "iceland": [(-24, 65), (-20, 63), (-14, 65), (-16, 67), (-22, 66)],
    "cuba": [(-85, 22), (-77, 20), (-74, 20), (-80, 23)],
    "madagascar": [(44, -25), (47, -25), (50, -15), (49, -12), (44, -17)],
    "australia": [
        (114, -22), (122, -18), (130, -12), (137, -12), (140, -17), (143, -11),
        (153, -26), (150, -37), (140, -38), (131, -32), (118, -35),
    ],
    "antarctica": [(longitude, -72) for longitude in range(-180, 180, 15)],
}


def project(longitude: float, latitude: float) -> tuple[float, float, float]:
    """See the Earth from far away. The last value is negative on the far side."""
    turn = math.radians(longitude - CENTRE[0])
    angle, tilt = math.radians(latitude), math.radians(CENTRE[1])

    return (
        math.cos(angle) * math.sin(turn),
        -(math.cos(tilt) * math.sin(angle)
          - math.sin(tilt) * math.cos(angle) * math.cos(turn)),
        math.sin(tilt) * math.sin(angle)
        + math.cos(tilt) * math.cos(angle) * math.cos(turn),
    )


def land_path(radius: float, middle: QPointF) -> QPainterPath:
    land = QPainterPath()

    for coast in LAND.values():
        points = []

        for start, end in zip(coast, coast[1:] + coast[:1]):
            # Short steps keep long coasts curved.
            for step in range(8):
                part = step / 8
                x, y, depth = project(
                    start[0] + (end[0] - start[0]) * part,
                    start[1] + (end[1] - start[1]) * part,
                )

                # Land beyond the edge is laid along the edge.
                if depth < 0:
                    length = math.hypot(x, y) or 1
                    x, y = x / length, y / length

                points.append((x, y, depth))

        if all(depth < 0 for _, _, depth in points):
            continue

        shape = QPainterPath()
        shape.setFillRule(Qt.FillRule.WindingFill)
        shape.moveTo(middle.x() + points[0][0] * radius, middle.y() + points[0][1] * radius)

        for x, y, _ in points[1:]:
            shape.lineTo(middle.x() + x * radius, middle.y() + y * radius)

        shape.closeSubpath()
        land = land.united(shape)

    return land


def letter_path() -> QPainterPath:
    letter = QPainterPath()
    letter.addPolygon(QPolygonF([
        QPointF(x, y) for x, y in (
            (27, 80), (43.5, 23), (56.5, 23), (73, 80), (61, 80), (57.8, 68),
            (42.2, 68), (39, 80),
        )
    ]))
    letter.closeSubpath()
    # The opening above the bar.
    letter.addPolygon(QPolygonF([QPointF(44.9, 58), QPointF(50, 38), QPointF(55.1, 58)]))
    letter.closeSubpath()

    return letter


def draw(size: int) -> QImage:
    """The logo at one size, on a drawing 100 units wide."""
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(size / 100, size / 100)
    white, black = QColor("white"), QColor("black")

    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(black)
    painter.drawRoundedRect(QRectF(0, 0, 100, 100), 20, 20)

    small, tiny = size <= 32, size <= 20
    middle, radius = QPointF(50, 50), 43.5

    # In a tiny icon the land would only blur the letter, so the globe is a circle.
    if not tiny:
        painter.setBrush(white)
        painter.setPen(QPen(white, 0.8))  # closes hairline gaps between coasts
        painter.drawPath(land_path(radius, middle))
        # Leave out the scraps of land that would show between and below the feet.
        painter.fillRect(QRectF(38, 68, 24, 32), black)
        painter.fillRect(QRectF(20, 80, 60, 16), black)

    # A black edge around the letter keeps it clear of the land behind it.
    letter = letter_path()
    edge = 7 if small else 5
    painter.setBrush(black)
    painter.setPen(QPen(black, 2 * edge, j=Qt.PenJoinStyle.MiterJoin))
    painter.drawPath(letter)

    # The outline of the Earth goes over that edge, so the circle stays whole.
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(white, 6 if tiny else 4 if small else 2.2))
    painter.drawEllipse(middle, radius, radius)
    painter.fillPath(letter, white)
    painter.end()

    return image


def write_icon(images: list[QImage], path: Path) -> None:
    """An .ico file is a list of sizes, followed by a PNG for each."""
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = len(header) + 16 * len(images)
    body = b""

    for image in images:
        data = QByteArray()
        buffer = QBuffer(data)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buffer, "PNG")
        size = image.width() % 256  # 0 stands for 256
        header += struct.pack(
            "<BBBBHHII", size, size, 0, 0, 1, 32, data.size(), offset + len(body)
        )
        body += bytes(data)

    path.write_bytes(header + body)


def main() -> None:
    application = QGuiApplication([])  # noqa: F841 - needed for drawing
    images = [draw(size) for size in SIZES]

    if len(sys.argv) > 1:
        for image in images:
            image.save(str(Path(sys.argv[1]) / f"atlas-{image.width()}.png"))
    else:
        write_icon(images, ICON)
        print(f"Wrote {ICON}")


if __name__ == "__main__":
    main()
