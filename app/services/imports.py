from pathlib import Path
from uuid import uuid4

from sqlalchemy.orm import Session

from app.config import PHOTOS_DIR
from app.models import Person, UnknownFace
from app.services.face_engine import FaceEngineError, face_engine
from app.services.parsers import find_photo_by_student_id, iter_photo_files, parse_person_filename


DEFAULT_CLASS_NAME = "默认班级"
WEB_UPLOADS_DIR = PHOTOS_DIR / "web_uploads"


def import_people_from_photos(db: Session) -> dict:
    created = 0
    duplicates = 0
    updated = 0
    failed: list[str] = []

    for photo in iter_photo_files(Path(PHOTOS_DIR)):
        student_id, name = parse_person_filename(photo.name)
        existing = db.query(Person).filter(Person.student_id == student_id).first()
        if existing:
            if Path(existing.photo_path) != photo:
                existing.photo_path = str(photo)
                existing.name = name
                existing.embedding_path = None
                updated += 1
            else:
                duplicates += 1
            continue

        person = Person(
            student_id=student_id,
            name=name,
            class_name=DEFAULT_CLASS_NAME,
            photo_path=str(photo),
            source_type="photos_import",
        )
        db.add(person)
        created += 1

    db.commit()
    return {"created": created, "duplicates": duplicates, "updated": updated, "failed": failed}


def _build_embedding_for_person(person: Person) -> None:
    image = face_engine.load_image(person.photo_path)
    face = face_engine.extract_face(image)
    embeddings = face_engine.build_augmented_embeddings(image)
    person.embedding_path = face_engine.save_embedding(
        person.id,
        {"embeddings": embeddings, "bbox": face["bbox"], "det_score": face["det_score"]},
    )


def sync_person_photo_from_photos(person: Person) -> bool:
    matched_photo = find_photo_by_student_id(Path(PHOTOS_DIR), person.student_id)
    if not matched_photo or Path(person.photo_path) == matched_photo:
        return False
    person.photo_path = str(matched_photo)
    person.embedding_path = None
    return True


def convert_unknown_face_to_person(
    db: Session,
    *,
    unknown_id: int,
    student_id: str,
    name: str,
    class_name: str,
) -> Person:
    existing = db.query(Person).filter(Person.student_id == student_id).first()
    if existing:
        raise ValueError("学号已存在")

    unknown = db.query(UnknownFace).filter(UnknownFace.id == unknown_id).first()
    if not unknown:
        raise ValueError("陌生人记录不存在")
    if unknown.converted_to_person:
        raise ValueError("该陌生人记录已转录入")

    person = Person(
        student_id=student_id,
        name=name,
        class_name=class_name or DEFAULT_CLASS_NAME,
        photo_path=unknown.snapshot_path,
        source_type="unknown_convert",
    )
    db.add(person)
    db.flush()

    try:
        _build_embedding_for_person(person)
    except FaceEngineError:
        db.rollback()
        raise

    unknown.converted_to_person = True
    unknown.converted_person_id = person.id
    unknown.note = (unknown.note or "") + ("；" if unknown.note else "") + f"已转录入 {student_id}-{name}"

    db.commit()
    db.refresh(person)
    face_engine.clear_registry_cache()
    return person


def create_person_from_upload(
    db: Session,
    *,
    student_id: str,
    name: str,
    class_name: str,
    payload: bytes,
    filename: str,
) -> Person:
    if db.query(Person).filter(Person.student_id == student_id).first():
        raise ValueError("学号已存在")

    suffix = Path(filename or "upload.jpg").suffix.lower() or ".jpg"
    if suffix not in {".jpg", ".jpeg", ".png", ".webp"}:
        suffix = ".jpg"

    WEB_UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    target = WEB_UPLOADS_DIR / f"{student_id}_{uuid4().hex}{suffix}"
    target.write_bytes(payload)

    person = Person(
        student_id=student_id,
        name=name,
        class_name=class_name or DEFAULT_CLASS_NAME,
        photo_path=str(target),
        source_type="web_upload",
    )
    db.add(person)
    db.flush()

    try:
        _build_embedding_for_person(person)
    except FaceEngineError as exc:
        db.rollback()
        if target.exists():
            target.unlink(missing_ok=True)
        raise exc

    db.commit()
    db.refresh(person)
    face_engine.clear_registry_cache()
    return person
