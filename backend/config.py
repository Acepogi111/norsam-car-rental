import os

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Config:
    SECRET_KEY = os.getenv("JWT_SECRET", "dev-only-secret-change-me-32-chars-min!!")
    JWT_HOURS = int(os.getenv("JWT_HOURS", "8"))
    BCRYPT_ROUNDS = int(os.getenv("BCRYPT_ROUNDS", "12"))
    DB_ENGINE = os.getenv("DB_ENGINE", "sqlite")  # "sqlite" (default) or "mysql"
    MYSQL_HOST = os.getenv("MYSQL_HOST", "127.0.0.1")
    MYSQL_PORT = int(os.getenv("MYSQL_PORT", "3306"))
    MYSQL_USER = os.getenv("MYSQL_USER", "root")
    MYSQL_PASSWORD = os.getenv("MYSQL_PASSWORD", "")
    MYSQL_DB = os.getenv("MYSQL_DB", "norsam")
    MYSQL_SSL = os.getenv("MYSQL_SSL", "0")  # set to 1 for cloud MySQL / TiDB (TLS required)
    DB_PATH = os.getenv("DB_PATH", os.path.join(BASE_DIR, "data", "norsam.db"))
    UPLOAD_DIR = os.getenv("UPLOAD_DIR", os.path.join(BASE_DIR, "data", "uploads"))
    LOG_DIR = os.getenv("LOG_DIR", os.path.join(BASE_DIR, "logs"))
    REDIS_URL = os.getenv("REDIS_URL", "")
    RABBITMQ_URL = os.getenv("RABBITMQ_URL", "")
    BROKER_MODE = os.getenv("BROKER_MODE", "auto")  # auto | sync (tests)
    SEMAPHORE_API_KEY = os.getenv("SEMAPHORE_API_KEY", "")
    TRACCAR_URL = os.getenv("TRACCAR_URL", "")
    TRACCAR_USER = os.getenv("TRACCAR_USER", "")
    TRACCAR_PASS = os.getenv("TRACCAR_PASS", "")
    DEPOSIT = 1000
    MAX_RETRIES = 3
    CACHE_TTL = 60
    MAX_UPLOAD_BYTES = 3 * 1024 * 1024
    GEOFENCE_KM = 30
    HOME = (12.4986, 124.6372)  # Catarman, Northern Samar
    SEED = os.getenv("SEED", "1") == "1"
    TESTING = False
