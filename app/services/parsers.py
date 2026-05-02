from pathlib import Path
import re
from typing import Iterable

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}


def parse_person_filename(filename: str) -> tuple[str, str]:
    stem = Path(filename).stem.strip()
    normalized = re.sub(r"[，,\-—_]+", " ", stem)
    normalized = re.sub(r"\s+", " ", normalized).strip()

    student_id_match = re.search(r"\d{6,}", normalized)
    student_id = student_id_match.group(0) if student_id_match else "UNKNOWN"
    name = re.sub(r"\d{6,}", "", normalized)
    name = re.sub(r"\s+", "", name)
    if not name:
        name = "未命名"
    return student_id, name


def iter_photo_files(directory: Path) -> Iterable[Path]:
    if not directory.exists():
        return []
    return [path for path in directory.iterdir() if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS]


def find_photo_by_student_id(directory: Path, student_id: str) -> Path | None:
    if not student_id or student_id == "UNKNOWN":
        return None
    for path in iter_photo_files(directory):
        parsed_student_id, _ = parse_person_filename(path.name)
        if parsed_student_id == student_id:
            return path
    return None

