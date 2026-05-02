from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
PHOTOS_DIR = BASE_DIR / "photos"
DATA_DIR = BASE_DIR / "data"
SNAPSHOTS_DIR = DATA_DIR / "snapshots"
UNKNOWN_DIR = DATA_DIR / "unknown"
EMBEDDINGS_DIR = DATA_DIR / "embeddings"
EXPORTS_DIR = DATA_DIR / "exports"
INSIGHTFACE_DIR = DATA_DIR / "insightface"
RUNTIME_DIR = DATA_DIR / "runtime"
DATABASE_PATH = DATA_DIR / "app.db"
FACE_MODEL_NAME = "buffalo_l"
MATCH_THRESHOLD = 0.46
MATCH_MARGIN = 0.03
MIN_FACE_SIZE = 72
MIN_DET_SCORE = 0.55
MIN_IMAGE_BRIGHTNESS = 52
MAX_IMAGE_BRIGHTNESS = 215
MIN_SHARPNESS = 22.0
