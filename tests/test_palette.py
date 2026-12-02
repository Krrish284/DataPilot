"""Guards the design rule: no blue (or cyan, teal, indigo) in the app's own interface files."""
import colorsys
import re
import unittest
from pathlib import Path

STATIC = Path(__file__).resolve().parent.parent / "static"


class PaletteTest(unittest.TestCase):
    def test_no_blue(self):
        bad = []
        for name in ("app.css", "app.js", "blocks.js", "index.html"):
            text = (STATIC / name).read_text(encoding="utf-8").replace("%23", "#")
            colours = []
            for m in re.findall(r"#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b", text):
                h = m if len(m) == 6 else "".join(c * 2 for c in m)
                colours.append(("#" + m, [int(h[i:i + 2], 16) for i in (0, 2, 4)]))
            for m in re.finditer(r"rgba?\((\d+),\s*(\d+),\s*(\d+)", text):
                colours.append((m.group(0), [int(x) for x in m.groups()]))
            colours += [(m, [int(x) for x in m.split(",")]) for m in re.findall(r'"(\d+,\d+,\d+)"', text)]
            for label, (r, g, b) in colours:
                hue, _, sat = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
                # Hue 160-285 degrees covers teal through indigo. Greys must not lean blue either.
                if (160 <= hue * 360 <= 285 and sat > 0.05 and max(r, g, b) - min(r, g, b) > 6):
                    bad.append(f"{name}: {label}")
            self.assertIsNone(re.search(r"(?<![\w-])(blue|navy|cyan|teal|indigo|royalblue|skyblue)(?![\w-])\s*[;\"')]", text), name)
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()
