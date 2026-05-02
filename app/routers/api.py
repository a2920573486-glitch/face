from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Person, RecognitionLog, UnknownFace
from app.schemas import (
    AttendanceRosterResponse,
    FaceRecognitionResponse,
    FaceRegistryBuildResponse,
    ManualAttendanceCandidate,
    ManualAttendanceRequest,
    ManualAttendanceResponse,
    PersonCreate,
    PersonRead,
    PersonUpdateClassRequest,
    PersonUploadResponse,
    RecognitionLogRead,
    UnknownFaceConvertRequest,
    UnknownFaceRead,
    WebcamRecognitionRequest,
    WebcamRecognitionResponse,
)
from app.services.attendance import (
    build_attendance_roster,
    export_attendance_roster_excel,
    list_classes,
    manual_attendance,
    resolve_attendance_status,
    search_manual_attendance_candidates,
)
from app.services.face_engine import FaceEngineError, face_engine
from app.services.imports import (
    create_person_from_upload,
    convert_unknown_face_to_person,
    import_people_from_photos,
    sync_person_photo_from_photos,
)
from app.services.recognition import create_recognition_log

router = APIRouter(prefix="/api", tags=["api"])


@router.get("/persons", response_model=list[PersonRead])
def list_persons(db: Session = Depends(get_db)):
    return db.query(Person).order_by(Person.created_at.desc()).all()


@router.post("/persons", response_model=PersonRead)
def create_person(payload: PersonCreate, db: Session = Depends(get_db)):
    existing = db.query(Person).filter(Person.student_id == payload.student_id).first()
    if existing:
        raise HTTPException(status_code=400, detail="学号已存在")

    person = Person(
        student_id=payload.student_id,
        name=payload.name,
        class_name=payload.class_name,
        photo_path=payload.photo_path or "",
        source_type=payload.source_type,
    )
    db.add(person)
    db.commit()
    db.refresh(person)
    return person


@router.post("/persons/upload", response_model=PersonUploadResponse)
async def create_person_with_upload(
    student_id: str = Form(...),
    name: str = Form(...),
    class_name: str = Form("默认班级"),
    unknown_id: int | None = Form(default=None),
    file: UploadFile | None = File(default=None),
    db: Session = Depends(get_db),
):
    try:
        clean_student_id = student_id.strip()
        clean_name = name.strip()
        clean_class_name = class_name.strip() or "默认班级"

        if unknown_id is not None:
            person = convert_unknown_face_to_person(
                db,
                unknown_id=unknown_id,
                student_id=clean_student_id,
                name=clean_name,
                class_name=clean_class_name,
            )
        else:
            if file is None:
                raise HTTPException(status_code=400, detail="请上传图片文件，或选择一条陌生人抓拍记录")
            if not file.content_type or not file.content_type.startswith("image/"):
                raise HTTPException(status_code=400, detail="请上传图片文件")

            payload = await file.read()
            person = create_person_from_upload(
                db,
                student_id=clean_student_id,
                name=clean_name,
                class_name=clean_class_name,
                payload=payload,
                filename=file.filename or "upload.jpg",
            )

        return {
            "id": person.id,
            "student_id": person.student_id,
            "name": person.name,
            "class_name": person.class_name,
            "photo_path": person.photo_path,
            "source_type": person.source_type,
            "embedding_path": person.embedding_path,
            "registry_ready": bool(person.embedding_path),
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FaceEngineError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.patch("/persons/{person_id}/class", response_model=PersonRead)
def update_person_class(person_id: int, payload: PersonUpdateClassRequest, db: Session = Depends(get_db)):
    person = db.query(Person).filter(Person.id == person_id).first()
    if not person:
        raise HTTPException(status_code=404, detail="人员不存在")
    person.class_name = payload.class_name.strip() or "默认班级"
    db.commit()
    db.refresh(person)
    return person


@router.delete("/persons/{person_id}")
def delete_person(person_id: int, db: Session = Depends(get_db)):
    person = db.query(Person).filter(Person.id == person_id).first()
    if not person:
        raise HTTPException(status_code=404, detail="人员不存在")
    db.delete(person)
    db.commit()
    return {"message": "删除成功"}


@router.post("/import/photos")
def import_photos(db: Session = Depends(get_db)):
    return import_people_from_photos(db)


@router.post("/face-registry/rebuild", response_model=FaceRegistryBuildResponse)
def rebuild_face_registry(db: Session = Depends(get_db)):
    try:
        synced = 0
        for person in db.query(Person).all():
            if sync_person_photo_from_photos(person):
                synced += 1
        if synced:
            db.commit()
        return face_engine.build_registry(db)
    except FaceEngineError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/face-registry/summary")
def face_registry_summary(db: Session = Depends(get_db)):
    return face_engine.registry_summary(db)


@router.get("/attendance/classes")
def attendance_classes(db: Session = Depends(get_db)):
    return {"classes": list_classes(db)}


@router.get("/attendance/roster", response_model=AttendanceRosterResponse)
def attendance_roster(
    date: str | None = Query(default=None),
    class_name: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    return build_attendance_roster(db, target_date=date, class_name=class_name)


@router.get("/attendance/export")
def attendance_export(
    date: str | None = Query(default=None),
    class_name: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    file_path = export_attendance_roster_excel(db, target_date=date, class_name=class_name)
    return FileResponse(path=file_path, filename=file_path.name, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@router.post("/attendance/manual", response_model=ManualAttendanceResponse)
def create_manual_attendance(payload: ManualAttendanceRequest, db: Session = Depends(get_db)):
    try:
        return manual_attendance(db, payload.keyword)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/attendance/manual-candidates", response_model=list[ManualAttendanceCandidate])
def list_manual_attendance_candidates(keyword: str = Query(default=""), db: Session = Depends(get_db)):
    return search_manual_attendance_candidates(db, keyword)


@router.post("/recognize/image", response_model=FaceRecognitionResponse)
async def recognize_uploaded_image(file: UploadFile = File(...), db: Session = Depends(get_db)):
    if not file.content_type or not file.content_type.startswith("image/"):
        raise HTTPException(status_code=400, detail="请上传图片文件")

    payload = await file.read()
    try:
        result = face_engine.recognize_image_bytes(db, payload)
        status = resolve_attendance_status(db, result["student_id"], result["matched"])
        image = face_engine.load_bytes(payload)
        create_recognition_log(
            db,
            image=image,
            person_id=result["person_id"],
            name=result["name"],
            student_id=result["student_id"],
            status=status,
            similarity=result["similarity"],
            liveness_passed=result["matched"],
        )
        result["status"] = status
        return result
    except FaceEngineError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/recognize/webcam", response_model=WebcamRecognitionResponse)
def recognize_webcam_frame(payload: WebcamRecognitionRequest, db: Session = Depends(get_db)):
    try:
        result = face_engine.recognize_base64_image(db, payload.image_base64)

        if payload.mode == "attendance":
            if not payload.liveness_passed:
                raise HTTPException(status_code=400, detail="活体检测未通过，不能签到")
            status = resolve_attendance_status(db, result["student_id"], result["matched"])
            create_recognition_log(
                db,
                image=result["image"],
                person_id=result["person_id"],
                name=result["name"],
                student_id=result["student_id"],
                status=status,
                similarity=result["similarity"],
                liveness_passed=True,
            )
        else:
            status = "await_liveness" if result["matched"] else "unknown"
            if not result["matched"] and payload.capture_unknown:
                create_recognition_log(
                    db,
                    image=result["image"],
                    person_id=None,
                    name=result["name"],
                    student_id=result["student_id"],
                    status="unknown",
                    similarity=result["similarity"],
                    liveness_passed=False,
                )

        return {
            "matched": result["matched"],
            "name": result["name"],
            "student_id": result["student_id"],
            "similarity": result["similarity"],
            "status": status,
            "bbox": result["bbox"],
            "det_score": result["det_score"],
            "reason": result.get("reason"),
        }
    except FaceEngineError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/logs", response_model=list[RecognitionLogRead])
def list_logs(db: Session = Depends(get_db)):
    return db.query(RecognitionLog).order_by(RecognitionLog.created_at.desc()).limit(50).all()


@router.get("/unknown", response_model=list[UnknownFaceRead])
def list_unknown_faces(db: Session = Depends(get_db)):
    return db.query(UnknownFace).order_by(UnknownFace.created_at.desc()).limit(50).all()


@router.post("/unknown/{unknown_id}/convert", response_model=PersonRead)
def convert_unknown_face(unknown_id: int, payload: UnknownFaceConvertRequest, db: Session = Depends(get_db)):
    try:
        return convert_unknown_face_to_person(
            db,
            unknown_id=unknown_id,
            student_id=payload.student_id,
            name=payload.name,
            class_name=payload.class_name,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FaceEngineError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
