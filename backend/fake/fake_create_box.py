"""Stand-in for the real FreeCAD script. It writes a placeholder, not real CAD."""
import json
import os
from pathlib import Path

job_dir = Path(os.environ["JOB_DIR"])
try:
    box = json.loads((job_dir / "input.json").read_text())
    (job_dir / "model.step").write_text(f"FAKE STEP for {box}\n")
    result = {"status": "success", "files": ["model.step"], "error": None}
except Exception as exc:
    result = {"status": "failed", "files": [], "error": str(exc)}
(job_dir / "result.json").write_text(json.dumps(result))