import os
from dotenv import load_dotenv

load_dotenv()


def get_database_uri():
    database_url = os.getenv("DATABASE_URL")

    if database_url:
        if database_url.startswith("postgres://"):
            return database_url.replace(
                "postgres://",
                "postgresql+psycopg://",
                1
            )

        if database_url.startswith("postgresql://"):
            return database_url.replace(
                "postgresql://",
                "postgresql+psycopg://",
                1
            )

        return database_url

    if os.getenv("VERCEL"):
        return "sqlite:////tmp/examprep.db"

    return "sqlite:///examprep.db"


class Config:
    SECRET_KEY = os.getenv(
        "SECRET_KEY",
        "dev-secret-key-change-later"
    )

    SQLALCHEMY_DATABASE_URI = get_database_uri()
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = (
        {
            "pool_pre_ping": True,
            "pool_recycle": 300
        }
        if SQLALCHEMY_DATABASE_URI.startswith("postgresql")
        else {}
    )

    GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
    GEMINI_MODEL = os.getenv("GEMINI_MODEL")
    GEMINI_FALLBACK_MODEL = os.getenv("GEMINI_FALLBACK_MODEL")