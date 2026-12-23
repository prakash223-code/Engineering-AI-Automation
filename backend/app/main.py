"""Backend API: accepts box jobs and runs them one at a time."""
import json
import logging
import os
import shlex
import subprocess
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

BACKEND_DIR = Path(__file__).resolve().parents[1]
JOBS_DIR = Path(os.getenv("JOBS_DIR", BACKEND_DIR / "jobs")).resolve()
# Set BOX_COMMAND to switch from the fake script to the real FreeCAD one.
FAKE_SCRIPT = BACKEND_DIR / "fake" / "fake_create_box.py"
BOX_COMMAND = os.getenv("BOX_COMMAND", shlex.join([sys.executable, str(FAKE_SCRIPT)]))
TIMEOUT_S = int(os.getenv("JOB_TIMEOUT_S", "300"))

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("backend")
app = FastAPI(title="Engineering AI Automation")
queue = ThreadPoolExecutor(max_workers=1)  # one engineering job at a time


class BoxRequest(BaseModel):
    length_mm: float = Field(gt=0, allow_inf_nan=False)
    width_mm: float = Field(gt=0, allow_inf_nan=False)
    height_mm: float = Field(gt=0, allow_inf_nan=False)


def save_status(job_dir: Path, status: str, files=(), error=None) -> dict:
    data = {"job_id": job_dir.name, "status": status,
            "files": list(files), "error": error}
    tmp = job_dir / "job.tmp"
    tmp.write_text(json.dumps(data))
    tmp.replace(job_dir / "job.json")  # atomic, so readers never see half a file
    return data


def run_job(job_dir: Path) -> None:
    try:
        save_status(job_dir, "running")
        with open(job_dir / "run.log", "w") as logfile:
            done = subprocess.run(
                shlex.split(BOX_COMMAND), env={**os.environ, "JOB_DIR": str(job_dir)},
                cwd=job_dir, stdout=logfile, stderr=subprocess.STDOUT, timeout=TIMEOUT_S)
        result = json.loads((job_dir / "result.json").read_text())
        ok = done.returncode == 0 and result["status"] == "success"
        error = None if ok else result.get("error") or f"exit code {done.returncode}"
        save_status(job_dir, "success" if ok else "failed", result.get("files", []), error)
    except Exception as exc:
        log.exception("Job %s failed", job_dir.name)
        save_status(job_dir, "failed", error=f"{type(exc).__name__}: {exc}")


@app.post("/jobs/box", status_code=202)
def create_box_job(box: BoxRequest) -> dict:
    job_dir = JOBS_DIR / str(uuid.uuid4())
    job_dir.mkdir(parents=True)
    (job_dir / "input.json").write_text(box.model_dump_json(indent=2))
    status = save_status(job_dir, "queued")
    queue.submit(run_job, job_dir)
    return status


@app.get("/jobs/{job_id}")
def get_job(job_id: uuid.UUID) -> dict:
    path = JOBS_DIR / str(job_id) / "job.json"
    if not path.is_file():
        raise HTTPException(404, "Job not found")
    return json.loads(path.read_text())


@app.get("/jobs/{job_id}/files/{name}")
def download_file(job_id: uuid.UUID, name: str) -> FileResponse:
    job = get_job(job_id)
    job_dir = (JOBS_DIR / str(job_id)).resolve()
    path = (job_dir / name).resolve()
    # Serve only files the job reported, and only from inside its own folder.
    if name not in job["files"] or path.parent != job_dir or not path.is_file():
        raise HTTPException(404, "File not found")
    return FileResponse(path, filename=name)


@app.get("/", include_in_schema=False)
def web_page() -> FileResponse:
    return FileResponse(BACKEND_DIR.parent / "frontend" / "index.html")