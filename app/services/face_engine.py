from __future__ import annotations

import base64
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from sqlalchemy.orm import Session

from app.config import (
    EMBEDDINGS_DIR,
    FACE_MODEL_NAME,
    INSIGHTFACE_DIR,
    MATCH_MARGIN,
    MATCH_THRESHOLD,
    MAX_IMAGE_BRIGHTNESS,
    MIN_DET_SCORE,
    MIN_FACE_SIZE,
    MIN_IMAGE_BRIGHTNESS,
    MIN_SHARPNESS,
)
from app.models import Person


class FaceEngineError(Exception):
    pass


@dataclass
class FaceMatchResult:
    matched: bool
    name: str
    student_id: str | None
    similarity: float | None
    photo_path: str | None
    person_id: int | None
    reason: str | None = None


class FaceEngine:
    def __init__(self) -> None:
        self._app = None
        self._registry_cache: list[dict[str, Any]] | None = None
        self._registry_signature: tuple[tuple[int, str], ...] | None = None

    def _load_app(self):
        if self._app is not None:
            return self._app

        try:
            from insightface.app import FaceAnalysis
        except ImportError as exc:
            raise FaceEngineError("未安装 InsightFace，请先执行 pip install -r requirements.txt") from exc

        providers = ["CUDAExecutionProvider", "CPUExecutionProvider"]
        app = FaceAnalysis(name=FACE_MODEL_NAME, root=str(INSIGHTFACE_DIR), providers=providers)
        app.prepare(ctx_id=0, det_size=(800, 800), det_thresh=0.32)
        self._app = app
        return app

    def warmup(self) -> None:
        app = self._load_app()
        sample = np.zeros((320, 320, 3), dtype=np.uint8)
        cv2.rectangle(sample, (92, 70), (228, 238), (180, 180, 180), -1)
        app.get(sample)

    def load_image(self, image_path: str | Path) -> np.ndarray:
        path = Path(image_path)
        if not path.exists():
            raise FaceEngineError(f"图片不存在：{path}")
        image = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            raise FaceEngineError(f"无法读取图片：{path}")
        return image

    def load_bytes(self, payload: bytes) -> np.ndarray:
        image = cv2.imdecode(np.frombuffer(payload, dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            raise FaceEngineError("上传图片无法解码")
        return image

    def load_base64_image(self, payload: str) -> np.ndarray:
        content = payload.split(",", 1)[1] if payload.startswith("data:") else payload
        try:
            raw = base64.b64decode(content)
        except Exception as exc:
            raise FaceEngineError("摄像头帧解码失败") from exc
        return self.load_bytes(raw)

    def preprocess_image(self, image: np.ndarray) -> np.ndarray:
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        gray = cv2.equalizeHist(gray)
        balanced = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
        return cv2.addWeighted(image, 0.72, balanced, 0.28, 6)

    def evaluate_image_quality(self, image: np.ndarray, strict: bool = True) -> tuple[bool, str | None]:
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        brightness = float(np.mean(gray))
        sharpness = float(cv2.Laplacian(gray, cv2.CV_64F).var())

        min_brightness = MIN_IMAGE_BRIGHTNESS if strict else max(18.0, MIN_IMAGE_BRIGHTNESS - 20)
        max_brightness = MAX_IMAGE_BRIGHTNESS if strict else min(245.0, MAX_IMAGE_BRIGHTNESS + 20)
        min_sharpness = MIN_SHARPNESS if strict else max(1.0, MIN_SHARPNESS * 0.08)

        if brightness < min_brightness:
            return False, "画面太暗，请靠近一点或补光"
        if brightness > max_brightness:
            return False, "画面过亮，请避免强光直射"
        if sharpness < min_sharpness:
            return False, "画面有点糊，请先稳住再识别"
        return True, None

    def extract_face(self, image: np.ndarray, strict: bool = True) -> dict[str, Any]:
        quality_ok, quality_reason = self.evaluate_image_quality(image, strict=strict)
        faces = self._load_app().get(image)
        if not faces:
            enhanced = self.preprocess_image(image)
            faces = self._load_app().get(enhanced)
        if not faces and not strict:
            softened = cv2.convertScaleAbs(image, alpha=1.08, beta=10)
            faces = self._load_app().get(softened)
        if not faces and not strict:
            enlarged = cv2.resize(image, None, fx=1.5, fy=1.5, interpolation=cv2.INTER_CUBIC)
            faces = self._load_app().get(enlarged)
        if not faces and not strict:
            enlarged_enhanced = cv2.resize(self.preprocess_image(image), None, fx=1.5, fy=1.5, interpolation=cv2.INTER_CUBIC)
            faces = self._load_app().get(enlarged_enhanced)
        if not faces:
            raise FaceEngineError("未检测到人脸")

        best_face = max(
            faces,
            key=lambda face: ((face.bbox[2] - face.bbox[0]) * (face.bbox[3] - face.bbox[1]), getattr(face, "det_score", 0.0)),
        )
        bbox = [float(x) for x in best_face.bbox.tolist()]
        det_score = float(getattr(best_face, "det_score", 0.0))
        face_width = bbox[2] - bbox[0]
        face_height = bbox[3] - bbox[1]

        min_det_score = MIN_DET_SCORE if strict else max(0.30, MIN_DET_SCORE - 0.18)
        min_face_size = MIN_FACE_SIZE if strict else max(48, MIN_FACE_SIZE - 24)

        if det_score < min_det_score:
            raise FaceEngineError("人脸不够清楚，请正对镜头再试")
        if min(face_width, face_height) < min_face_size:
            raise FaceEngineError("人脸太小，请再靠近一点")
        if not quality_ok and quality_reason:
            raise FaceEngineError(quality_reason)

        embedding = np.asarray(best_face.embedding, dtype=np.float32)
        norm = np.linalg.norm(embedding)
        if norm == 0:
            raise FaceEngineError("提取到的人脸特征无效")

        embedding = embedding / norm
        return {
            "embedding": embedding,
            "bbox": bbox,
            "det_score": det_score,
        }

    def _extract_embedding_only(self, image: np.ndarray, strict: bool = True) -> np.ndarray | None:
        try:
            payload = self.extract_face(image, strict=strict)
            return payload["embedding"]
        except FaceEngineError:
            return None

    def build_augmented_embeddings(self, image: np.ndarray, strict: bool = True) -> list[np.ndarray]:
        darker = cv2.convertScaleAbs(image, alpha=0.92, beta=-8)
        lighter = cv2.convertScaleAbs(image, alpha=1.12, beta=12)
        sharpened = cv2.addWeighted(image, 1.35, cv2.GaussianBlur(image, (0, 0), 2.0), -0.35, 0)
        enlarged = cv2.resize(image, None, fx=1.5, fy=1.5, interpolation=cv2.INTER_CUBIC)
        enlarged_enhanced = cv2.resize(self.preprocess_image(image), None, fx=1.5, fy=1.5, interpolation=cv2.INTER_CUBIC)
        variants = [
            image,
            self.preprocess_image(image),
            darker,
            lighter,
            sharpened,
            enlarged,
            enlarged_enhanced,
            cv2.flip(image, 1),
            cv2.flip(self.preprocess_image(image), 1),
        ]
        embeddings: list[np.ndarray] = []
        seen: list[np.ndarray] = []
        for variant in variants:
            embedding = self._extract_embedding_only(variant, strict=strict)
            if embedding is None:
                continue
            if any(float(np.dot(embedding, item)) > 0.995 for item in seen):
                continue
            seen.append(embedding)
            embeddings.append(embedding)
        if not embeddings:
            raise FaceEngineError("无法从图片中提取稳定的人脸特征")
        return embeddings

    def save_embedding(self, person_id: int, payload: dict[str, Any]) -> str:
        EMBEDDINGS_DIR.mkdir(parents=True, exist_ok=True)
        target = EMBEDDINGS_DIR / f"person_{person_id}.npz"
        embeddings = np.asarray(payload["embeddings"], dtype=np.float32)
        np.savez(
            target,
            embeddings=embeddings,
            embedding=embeddings[0],
            bbox=np.array(payload["bbox"], dtype=np.float32),
            det_score=payload["det_score"],
        )
        return str(target)

    def clear_registry_cache(self) -> None:
        self._registry_cache = None
        self._registry_signature = None

    def build_registry(self, db: Session) -> dict[str, Any]:
        persons = db.query(Person).order_by(Person.id.asc()).all()
        processed = 0
        skipped = 0
        failed: list[dict[str, str]] = []

        for person in persons:
            if person.embedding_path:
                path = Path(person.embedding_path)
                if path.exists():
                    skipped += 1
                    continue
                person.embedding_path = None

            try:
                image = self.load_image(person.photo_path)
                face = self.extract_face(image, strict=False)
                embeddings = self.build_augmented_embeddings(image, strict=False)
                person.embedding_path = self.save_embedding(
                    person.id,
                    {"embeddings": embeddings, "bbox": face["bbox"], "det_score": face["det_score"]},
                )
                processed += 1
            except FaceEngineError as exc:
                failed.append({
                    "student_id": person.student_id,
                    "name": person.name,
                    "reason": str(exc),
                })
                person.embedding_path = None

        db.commit()
        self.clear_registry_cache()
        return {
            "processed": processed,
            "skipped": skipped,
            "failed": failed,
            "total": len(persons),
        }

    def _current_registry_signature(self, db: Session) -> tuple[tuple[int, str], ...]:
        rows = db.query(Person.id, Person.embedding_path).filter(Person.embedding_path.is_not(None)).order_by(Person.id.asc()).all()
        return tuple((int(person_id), str(path)) for person_id, path in rows if path)

    def _load_registry(self, db: Session) -> list[dict[str, Any]]:
        signature = self._current_registry_signature(db)
        if self._registry_cache is not None and self._registry_signature == signature:
            return self._registry_cache

        rows: list[dict[str, Any]] = []
        persons = db.query(Person).filter(Person.embedding_path.is_not(None)).all()
        for person in persons:
            if not person.embedding_path:
                continue
            path = Path(person.embedding_path)
            if not path.exists():
                continue
            with np.load(path) as data:
                if "embeddings" in data:
                    embeddings = np.asarray(data["embeddings"], dtype=np.float32)
                else:
                    embeddings = np.asarray([data["embedding"]], dtype=np.float32)
            rows.append({
                "person": person,
                "embeddings": embeddings,
            })

        self._registry_cache = rows
        self._registry_signature = signature
        return rows

    def match_embedding(self, db: Session, embedding: np.ndarray, threshold: float = MATCH_THRESHOLD) -> FaceMatchResult:
        registry = self._load_registry(db)
        if not registry:
            raise FaceEngineError("人脸库为空，请先导入人员并重建人脸特征库")

        best_person = None
        best_score = -1.0
        second_score = -1.0
        for row in registry:
            person_scores = row["embeddings"] @ embedding
            score = float(np.max(person_scores))
            if score > best_score:
                second_score = best_score
                best_score = score
                best_person = row["person"]
            elif score > second_score:
                second_score = score

        margin_ok = best_score - second_score >= MATCH_MARGIN if second_score >= 0 else True
        if best_person is None or best_score < threshold:
            return FaceMatchResult(False, "陌生人", None, best_score if best_score >= 0 else None, None, None, "未达到识别阈值")
        if not margin_ok:
            return FaceMatchResult(False, "陌生人", None, best_score, None, None, "与多个人脸过于接近，请正对镜头再试")

        return FaceMatchResult(True, best_person.name, best_person.student_id, best_score, best_person.photo_path, best_person.id, None)

    def recognize_image_bytes(self, db: Session, payload: bytes) -> dict[str, Any]:
        image = self.load_bytes(payload)
        face = self.extract_face(image, strict=True)
        match = self.match_embedding(db, face["embedding"])
        return {
            "matched": match.matched,
            "name": match.name,
            "student_id": match.student_id,
            "similarity": match.similarity,
            "photo_path": match.photo_path,
            "person_id": match.person_id,
            "bbox": face["bbox"],
            "det_score": face["det_score"],
            "reason": match.reason,
        }

    def recognize_base64_image(self, db: Session, payload: str) -> dict[str, Any]:
        image = self.load_base64_image(payload)
        face = self.extract_face(image, strict=True)
        match = self.match_embedding(db, face["embedding"])
        return {
            "matched": match.matched,
            "name": match.name,
            "student_id": match.student_id,
            "similarity": match.similarity,
            "photo_path": match.photo_path,
            "person_id": match.person_id,
            "bbox": face["bbox"],
            "det_score": face["det_score"],
            "reason": match.reason,
            "image": image,
        }

    def registry_summary(self, db: Session) -> dict[str, Any]:
        persons = db.query(Person).count()
        embedded = db.query(Person).filter(Person.embedding_path.is_not(None)).count()
        return {
            "total_persons": persons,
            "embedded_persons": embedded,
            "model_name": FACE_MODEL_NAME,
        }


face_engine = FaceEngine()
