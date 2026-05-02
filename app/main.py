from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.config import DATA_DIR, EMBEDDINGS_DIR, EXPORTS_DIR, INSIGHTFACE_DIR, PHOTOS_DIR, RUNTIME_DIR, SNAPSHOTS_DIR, UNKNOWN_DIR
from app.database import SessionLocal, init_db
from app.models import Person
from app.routers.api import router as api_router
from app.routers.pages import router as pages_router
from app.services.face_engine import face_engine
from app.services.recognition import create_demo_log

app = FastAPI(title="Human Check", version="0.1.0")

for directory in (DATA_DIR, PHOTOS_DIR, SNAPSHOTS_DIR, UNKNOWN_DIR, EMBEDDINGS_DIR, EXPORTS_DIR, INSIGHTFACE_DIR, RUNTIME_DIR):
    Path(directory).mkdir(parents=True, exist_ok=True)

init_db()
face_engine.warmup()

app.mount("/static", StaticFiles(directory="app/static"), name="static")
app.mount("/photos", StaticFiles(directory=str(PHOTOS_DIR)), name="photos")
app.mount("/data", StaticFiles(directory=str(DATA_DIR)), name="data")
app.include_router(pages_router)
app.include_router(api_router)


@app.get("/health")
def health_check():
    return {"status": "ok"}


@app.post("/api/demo-log")
def demo_log():
    db = SessionLocal()
    try:
        person_count = db.query(Person).count()
        log = create_demo_log(
            db,
            name="陌生人" if person_count == 0 else "测试签到",
            student_id=None if person_count == 0 else "DEMO-SIGNED",
            status="unknown" if person_count == 0 else "signed",
            similarity=None if person_count == 0 else 0.921,
            liveness_passed=person_count > 0,
        )
        return {
            "id": log.id,
            "name": log.name,
            "status": log.status,
        }
    finally:
        db.close()
