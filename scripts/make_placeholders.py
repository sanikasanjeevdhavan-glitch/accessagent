"""Create simple placeholder SVG images for every image a demo site references."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "demo_sites"
COLORS = ["#e9c46a", "#2a9d8f", "#e76f51", "#264653", "#f4a261", "#8ab17d"]

for i, html in enumerate(sorted(ROOT.glob("*/*.html"))):
    for name in set(re.findall(r'src="([\w\-]+\.svg)"', html.read_text())):
        path = html.parent / name
        if not path.exists():
            c = COLORS[hash(name) % len(COLORS)]
            path.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="120" height="90" viewBox="0 0 120 90">'
                            f'<rect width="120" height="90" rx="8" fill="{c}"/></svg>\n')
print("placeholders written")
