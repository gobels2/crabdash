"""Draws the display's icons into src/icons.h. Run it only to change an icon or its size. It needs Pillow.

The font is Font Awesome Free 5, from the LVGL in this repository. The icons are CC BY 4.0 (THIRD_PARTY_NOTICES.md).
"""
from pathlib import Path

from PIL import ImageFont

HERE = Path(__file__).resolve().parent
FONT = HERE.parents[1] / "vendor/components/lvgl__lvgl/scripts/built_in_font/FontAwesome5-Solid+Brands+Regular.woff"
ICONS = {"dashboard": (0xF3FD, 24), "herdr": (0xF120, 21), "paperclip": (0xF0C6, 24),  # name: (code, size)
         "pc": (0xF109, 17), "server": (0xF233, 17)}

text = """/* Made by ../icons.py from Font Awesome Free 5 (CC BY 4.0). One byte for each dot: 0 = nothing, 255 = solid. */
#pragma once
#include "lvgl.h"
"""
for name, (code, size) in ICONS.items():
    mask = ImageFont.truetype(str(FONT), size).getmask(chr(code), mode="L")
    (width, height), dots = mask.size, bytes(mask)
    rows = "".join("    " + ",".join(map(str, dots[y * width:][:width])) + ",\n" for y in range(height))
    text += f"""
static const uint8_t {name}_dots[] = {{
{rows}}};
static const lv_img_dsc_t icon_{name} = {{
    .header = {{.cf = LV_IMG_CF_ALPHA_8BIT, .w = {width}, .h = {height}}},
    .data_size = sizeof {name}_dots,
    .data = {name}_dots,
}};
"""
(HERE / "src" / "icons.h").write_text(text, "utf-8", newline="\n")
