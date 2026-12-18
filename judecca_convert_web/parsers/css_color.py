"""CSS color and length parsing utilities shared by CSS, HTML, and JS Canvas converters."""

from __future__ import annotations

import colorsys
import re
from typing import Optional

NAMED_COLORS = {
    "black": 0x000000,
    "white": 0xFFFFFF,
    "red": 0xFF0000,
    "green": 0x008000,
    "lime": 0x00FF00,
    "blue": 0x0000FF,
    "yellow": 0xFFFF00,
    "cyan": 0x00FFFF,
    "aqua": 0x00FFFF,
    "magenta": 0xFF00FF,
    "fuchsia": 0xFF00FF,
    "gray": 0x808080,
    "grey": 0x808080,
    "silver": 0xC0C0C0,
    "maroon": 0x800000,
    "olive": 0x808000,
    "purple": 0x800080,
    "teal": 0x008080,
    "navy": 0x000080,
    "orange": 0xFFA500,
    "crimson": 0xDC143C,
    "coral": 0xFF7F50,
    "gold": 0xFFD700,
    "indigo": 0x4B0082,
    "violet": 0xEE82EE,
    "pink": 0xFFC0CB,
    "salmon": 0xFA8072,
    "tomato": 0xFF6347,
    "skyblue": 0x87CEEB,
    "steelblue": 0x4682B4,
    "royalblue": 0x4169E1,
    "dodgerblue": 0x1E90FF,
    "midnightblue": 0x191970,
    "slategray": 0x708090,
    "darkslategray": 0x2F4F4F,
    "lightgray": 0xD3D3D3,
    "whitesmoke": 0xF5F5F5,
    "ivory": 0xFFFFF0,
    "beige": 0xF5F5DC,
    "brown": 0xA52A2A,
    "chocolate": 0xD2691E,
    "darkgreen": 0x006400,
    "forestgreen": 0x228B22,
    "seagreen": 0x2E8B57,
    "turquoise": 0x40E0D0,
    "orchid": 0xDA70D6,
    "plum": 0xDDA0DD,
}


def parse_css_color(value: str) -> Optional[int]:
    """Parse CSS color string (#rgb, #rrggbb, rgb(), rgba(), hsl(), named) into 0xRRGGBB."""
    if not value:
        return None
    s = value.strip().lower()
    if s in ("transparent", "none", "inherit", "initial", "unset"):
        return None

    # Shorthand background property may contain multiple tokens: e.g. "#111624 no-repeat"
    for part in re.split(r"\s+(?![^(]*\))", s):
        if part in NAMED_COLORS:
            return NAMED_COLORS[part]
        if part.startswith("#"):
            h = part[1:]
            if len(h) in (3, 4) and all(c in "0123456789abcdef" for c in h):
                r = int(h[0] * 2, 16)
                g = int(h[1] * 2, 16)
                b = int(h[2] * 2, 16)
                return (r << 16) | (g << 8) | b
            if len(h) in (6, 8) and all(c in "0123456789abcdef" for c in h):
                return int(h[:6], 16)
        m_rgb = re.match(r"rgba?\(\s*([0-9.]+)\s*[,\s]\s*([0-9.]+)\s*[,\s]\s*([0-9.]+)", part)
        if m_rgb:
            r = max(0, min(255, int(float(m_rgb.group(1)))))
            g = max(0, min(255, int(float(m_rgb.group(2)))))
            b = max(0, min(255, int(float(m_rgb.group(3)))))
            return (r << 16) | (g << 8) | b
        m_hsl = re.match(r"hsla?\(\s*([0-9.]+)\s*[,\s]\s*([0-9.]+)%\s*[,\s]\s*([0-9.]+)%", part)
        if m_hsl:
            h_deg = (float(m_hsl.group(1)) % 360.0) / 360.0
            sat = max(0.0, min(1.0, float(m_hsl.group(2)) / 100.0))
            lit = max(0.0, min(1.0, float(m_hsl.group(3)) / 100.0))
            rf, gf, bf = colorsys.hls_to_rgb(h_deg, lit, sat)
            return (int(rf * 255) << 16) | (int(gf * 255) << 8) | int(bf * 255)

    return None


def parse_css_length(value: str, parent_px: int = 800, default: int = 0) -> int:
    """Parse CSS length (px, %, rem, em, vw, vh, unitless) into integer pixels."""
    if not value:
        return default
    s = value.strip().lower()
    if s in ("auto", "none", "inherit"):
        return default
    # Take first token for shorthand like `padding: 16px 24px`
    tok = s.split()[0]
    m = re.match(r"^(-?[0-9]+(?:\.[0-9]+)?)(px|%|rem|em|vw|vh|pt)?$", tok)
    if not m:
        return default
    num = float(m.group(1))
    unit = m.group(2) or "px"
    if unit == "px":
        return int(round(num))
    if unit == "%":
        return int(round(parent_px * num / 100.0))
    if unit in ("rem", "em"):
        return int(round(num * 16.0))
    if unit == "pt":
        return int(round(num * 1.333))
    if unit in ("vw", "vh"):
        return int(round(parent_px * num / 100.0))
    return int(round(num))
