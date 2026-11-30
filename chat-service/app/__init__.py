import time

from flask import Flask
from flask_cors import CORS
from sqlalchemy.exc import IntegrityError, OperationalError

from app.config import Config
from app.extensions import db, socketio
from app.routes import chat_bp


def create_app(test_config: dict | None = None) -> Flask:
    """Application factory for the distributed chat microservice."""
    flask_app = Flask(__name__)
    flask_app.config.from_object(Config)

    if test_config:
        flask_app.config.update(test_config)

    cors_origins = flask_app.config.get("CORS_ORIGINS", "*")
    CORS(flask_app, resources={r"/api/*": {"origins": cors_origins}})

    db.init_app(flask_app)

    socketio_kwargs = {
        "cors_allowed_origins": cors_origins,
    }
    if flask_app.config.get("REDIS_URL"):
        socketio_kwargs["message_queue"] = flask_app.config["REDIS_URL"]
    if flask_app.config.get("SOCKETIO_ASYNC_MODE"):
        socketio_kwargs["async_mode"] = flask_app.config["SOCKETIO_ASYNC_MODE"]

    socketio.init_app(flask_app, **socketio_kwargs)

    flask_app.register_blueprint(chat_bp)

    # Register Socket.IO event handlers once on import
    from app import socket_events  # noqa: F401

    @flask_app.after_request
    def add_instance_header(response):
        response.headers["X-Instance-Name"] = flask_app.config["INSTANCE_NAME"]
        return response

    with flask_app.app_context():
        _create_tables_with_retry(flask_app)

    return flask_app


def _create_tables_with_retry(app: Flask, max_attempts: int = 5) -> None:
    """Create database tables, tolerating startup race conditions between replicas."""
    from app import models  # noqa: F401

    if app.config.get("TESTING"):
        db.create_all()
        return

    for attempt in range(1, max_attempts + 1):
        try:
            db.create_all()
            return
        except (OperationalError, IntegrityError):
            db.session.rollback()
            if attempt == max_attempts:
                raise
            time.sleep(1.5)
