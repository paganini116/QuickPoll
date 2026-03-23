from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent


class Config:
    DATABASE = BASE_DIR / "quickpoll.sqlite3"
    SECRET_KEY = "dev-secret-key"
    TESTING = False
