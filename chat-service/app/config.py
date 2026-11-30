import os


class Config:
    """Application configuration loaded from environment variables."""

    JWT_SECRET = os.getenv("JWT_SECRET", "super-secret-sd-key-change-in-prod")
    SQLALCHEMY_DATABASE_URI = os.getenv("DATABASE_URL", "sqlite:///chat_local.db")
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    REDIS_URL = os.getenv("REDIS_URL") or None
    INSTANCE_NAME = os.getenv("INSTANCE_NAME", "chat-local")
    CORS_ORIGINS = os.getenv("CORS_ORIGINS", "*")
    SOCKETIO_ASYNC_MODE = os.getenv("SOCKETIO_ASYNC_MODE") or None
