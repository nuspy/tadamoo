"""python build_radar.py: puts radar_data.json into radar_template.html and writes radar_modelli.html (the interactive chart, one file)."""
import json
from pathlib import Path

here = Path(__file__).resolve().parent
page = (here / "radar_template.html").read_text(encoding="utf-8").replace("__DATA__", json.dumps(json.loads((here / "radar_data.json").read_text(encoding="utf-8")), ensure_ascii=False))
(here / "radar_modelli.html").write_text(page, encoding="utf-8")
print("radar_modelli.html written")
