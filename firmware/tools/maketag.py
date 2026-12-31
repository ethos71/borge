#!/usr/bin/env python3
"""Print sheet for borgE's AprilTag (tag36h11, id 0): the open-source fiducial marker the
parking view uses to find borgE and which way it faces, from any camera angle.

  python3 firmware/tools/maketag.py [out.pdf]     # default ~/borge/camera/borge-apriltag.pdf

Print at 100 % (no "fit to page"). The sheet has the tag at 4, 5 and 6 cm (black square
size), each with its white margin and a FRONT arrow: cut one out with the margin, stick it
flat on top of borgE with the arrow pointing to borgE's front. Needs opencv and Pillow.
"""
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

DPI = 300
TAG_ID = 0


def mm(v):
    return int(round(v / 25.4 * DPI))


def tag_image(px):
    d = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_APRILTAG_36h11)
    # 36h11: 6x6 data + 1 black border + 1 white border = 10 cells; OpenCV draws 8 (black
    # border included), so the white margin is added by the sheet
    return cv2.aruco.generateImageMarker(d, TAG_ID, px, borderBits=1)


def sheet(out):
    W, H = mm(210), mm(297)                      # A4; fits US Letter at 100 % too
    page = Image.new("L", (W, H), 255)
    dr = ImageDraw.Draw(page)
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", mm(4))
    except OSError:
        font = ImageFont.load_default()
    dr.text((mm(15), mm(12)), "borgE AprilTag (tag36h11 id 0). Print at 100 %. Cut along the grey line,", fill=0, font=font)
    dr.text((mm(15), mm(18)), "stick flat on top of borgE, arrow to borgE's front. Any one of the three sizes.", fill=0, font=font)
    def block(cm, x, y):
        s = mm(cm * 10)
        m = s // 4                                # white margin: more than one cell all round
        dr.rectangle([x - m, y, x + s + m, y + s + 2 * m + mm(8)], outline=170, width=3)   # cut line
        dr.polygon([(x + s // 2, y + mm(1)), (x + s // 2 - mm(3), y + mm(6)), (x + s // 2 + mm(3), y + mm(6))], fill=0)
        dr.text((x + s // 2 + mm(4), y + mm(1)), "FRONT", fill=0, font=font)
        page.paste(Image.fromarray(tag_image(s)), (x, y + m + mm(4)))
        dr.text((x - m, y + s + 2 * m + mm(9)), f"{cm} cm", fill=0, font=font)
    block(6, (W - mm(60)) // 2, mm(32))
    block(5, mm(35), mm(160))
    block(4, mm(130), mm(160))
    page.save(out, "PDF", resolution=DPI)
    return out


if __name__ == "__main__":
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.home() / "borge" / "camera" / "borge-apriltag.pdf"
    print(sheet(out))
