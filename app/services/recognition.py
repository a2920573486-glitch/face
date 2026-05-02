from __future__ import annotations

from datetime import datetime

import cv2
import numpy as np
from sqlalchemy.orm import Session

from app.config import SNAPSHOTS_DIR, UNKNOWN_DIR
from app.models import RecognitionLog, UnknownFace


def save_snapshot(image: np.ndarray, *, status: str) -> str:
    snapshot_dir = SNAPSHOTS_DIR if status != "unknown" else UNKNOWN_DIR
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    filename = f"{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}_{status}.jpg"
    snapshot_path = snapshot_dir / filename
    success, encoded = cv2.imencode(".jpg", image)
    if not success:
        raise RuntimeError("抓拍保存失败")
    snapshot_path.write_bytes(encoded.tobytes())
    return str(snapshot_path)


def create_recognition_log(
    db: Session,
    *,
    image: np.ndarray,
    name: str,
    student_id: str | None,
    status: str,
    similarity: float | None = None,
    liveness_passed: bool = False,
    person_id: int | None = None,
) -> RecognitionLog:
    snapshot_path = save_snapshot(image, status=status)
    log = RecognitionLog(
        person_id=person_id,
        student_id=student_id,
        name=name,
        similarity=similarity,
        liveness_passed=liveness_passed,
        status=status,
        snapshot_path=snapshot_path,
    )
    db.add(log)

    if status == "unknown":
        db.add(UnknownFace(snapshot_path=snapshot_path, note="等待录入"))

    db.commit()
    db.refresh(log)
    return log


def create_demo_log(db: Session, *, name: str, student_id: str | None, status: str, similarity: float | None = None, liveness_passed: bool = False) -> RecognitionLog:
    demo_image = np.zeros((320, 320, 3), dtype=np.uint8)
    cv2.putText(demo_image, name, (28, 160), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 220, 255), 2, cv2.LINE_AA)
    return create_recognition_log(
        db,
        image=demo_image,
        name=name,
        student_id=student_id,
        status=status,
        similarity=similarity,
        liveness_passed=liveness_passed,
    )
