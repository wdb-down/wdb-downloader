"""Membuat icon.ico multi-ukuran dari icon.png (butuh Pillow)."""
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
SUMBER = ROOT / "icon.png"
TUJUAN = ROOT / "icon.ico"

img = Image.open(SUMBER).convert("RGBA")
img.save(TUJUAN, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print(f"OK: {TUJUAN} ({TUJUAN.stat().st_size} byte)")
