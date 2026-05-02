from pydantic import BaseModel, ConfigDict


class PersonBase(BaseModel):
    student_id: str
    name: str
    class_name: str | None = None


class ManualAttendanceRequest(BaseModel):
    keyword: str


class ManualAttendanceResponse(BaseModel):
    name: str
    student_id: str
    class_name: str | None = None
    status: str
    signed_at: str


class ManualAttendanceCandidate(BaseModel):
    student_id: str
    name: str
    class_name: str | None = None


class PersonCreate(PersonBase):
    photo_path: str | None = None
    source_type: str = "manual"


class PersonUpdateClassRequest(BaseModel):
    class_name: str


class PersonRead(PersonBase):
    id: int
    photo_path: str
    source_type: str
    embedding_path: str | None = None

    model_config = ConfigDict(from_attributes=True)


class PersonUploadResponse(PersonRead):
    registry_ready: bool = False


class RecognitionLogRead(BaseModel):
    id: int
    student_id: str | None
    name: str
    similarity: float | None
    liveness_passed: bool
    status: str
    snapshot_path: str | None

    model_config = ConfigDict(from_attributes=True)


class FaceRegistryBuildResponse(BaseModel):
    total: int
    processed: int
    skipped: int = 0
    failed: list[dict[str, str]]


class FaceRecognitionResponse(BaseModel):
    matched: bool
    name: str
    student_id: str | None
    similarity: float | None
    photo_path: str | None
    bbox: list[float]
    det_score: float
    status: str
    reason: str | None = None


class WebcamRecognitionRequest(BaseModel):
    image_base64: str
    mode: str = "preview"
    liveness_passed: bool = False
    capture_unknown: bool = False


class WebcamRecognitionResponse(BaseModel):
    matched: bool
    name: str
    student_id: str | None
    similarity: float | None
    status: str
    bbox: list[float]
    det_score: float
    reason: str | None = None


class AttendanceRosterItem(BaseModel):
    student_id: str
    name: str
    class_name: str | None = None
    signed_at: str | None = None
    status: str | None = None


class AttendanceRosterResponse(BaseModel):
    date: str
    class_name: str | None
    total: int
    signed_count: int
    unsigned_count: int
    signed: list[AttendanceRosterItem]
    unsigned: list[AttendanceRosterItem]


class UnknownFaceConvertRequest(BaseModel):
    student_id: str
    name: str
    class_name: str


class UnknownFaceRead(BaseModel):
    id: int
    snapshot_path: str
    note: str | None
    converted_to_person: bool
    converted_person_id: int | None = None
    snapshot_url: str | None = None

    model_config = ConfigDict(from_attributes=True)
