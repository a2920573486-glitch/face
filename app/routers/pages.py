from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.config import BASE_DIR
from app.database import SessionLocal
from app.models import Person, RecognitionLog, UnknownFace
from app.services.attendance import build_attendance_roster, list_classes, signed_today_count

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")


def _stats() -> dict:
    db: Session = SessionLocal()
    try:
        roster = build_attendance_roster(db)
        return {
            "total_people": db.query(Person).count(),
            "embedded_people": db.query(Person).filter(Person.embedding_path.is_not(None)).count(),
            "signed_today": signed_today_count(db),
            "unsigned_today": roster["unsigned_count"],
            "unknown_count": db.query(UnknownFace).count(),
            "camera_status": "浏览器待授权",
            "classes": list_classes(db),
        }
    finally:
        db.close()


def _asset_url(file_path: str | None) -> str | None:
    if not file_path:
        return None
    try:
        path = Path(file_path).resolve()
        relative = path.relative_to(BASE_DIR)
    except Exception:
        return None
    relative_url = "/".join(relative.parts)
    if relative.parts and relative.parts[0] == "photos":
        return f"/photos/{'/'.join(relative.parts[1:])}"
    if relative.parts and relative.parts[0] == "data":
        return f"/data/{'/'.join(relative.parts[1:])}"
    return f"/{relative_url}"


@router.get("/", response_class=HTMLResponse)
def dashboard(request: Request):
    return templates.TemplateResponse("dashboard.html", {"request": request, "stats": _stats()})


@router.get("/persons", response_class=HTMLResponse)
def persons_page(request: Request):
    db: Session = SessionLocal()
    try:
        persons = db.query(Person).order_by(Person.created_at.desc()).all()
        return templates.TemplateResponse("persons.html", {"request": request, "persons": persons, "stats": _stats()})
    finally:
        db.close()


@router.get("/logs", response_class=HTMLResponse)
def logs_page(request: Request):
    db: Session = SessionLocal()
    try:
        logs = db.query(RecognitionLog).order_by(RecognitionLog.created_at.desc()).limit(100).all()
        return templates.TemplateResponse("logs.html", {"request": request, "logs": logs, "stats": _stats()})
    finally:
        db.close()


@router.get("/import-center", response_class=HTMLResponse)
def import_center_page(request: Request):
    db: Session = SessionLocal()
    try:
        unknown_faces = db.query(UnknownFace).order_by(UnknownFace.created_at.desc()).limit(50).all()
        items = [
            {
                "id": item.id,
                "snapshot_path": item.snapshot_path,
                "snapshot_url": _asset_url(item.snapshot_path),
                "note": item.note,
                "converted_to_person": item.converted_to_person,
                "converted_person_id": item.converted_person_id,
            }
            for item in unknown_faces
        ]
        return templates.TemplateResponse("import_center.html", {"request": request, "unknown_faces": items, "stats": _stats()})
    finally:
        db.close()
