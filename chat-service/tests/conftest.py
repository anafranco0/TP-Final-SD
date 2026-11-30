import pytest

from app import create_app
from app.auth import generate_jwt_token
from app.extensions import db
from app.socket_events import connected_users


@pytest.fixture
def app():
    test_app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "JWT_SECRET": "test-secret-key-at-least-32-bytes-long",
            "INSTANCE_NAME": "test-replica-1",
            "REDIS_URL": None,
            "SOCKETIO_ASYNC_MODE": "threading",
        }
    )

    connected_users.clear()
    yield test_app
    connected_users.clear()

    with test_app.app_context():
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def make_token(app):
    def _make_token(user_id, username, expires_in_seconds=3600, secret=None):
        return generate_jwt_token(
            user_id=user_id,
            username=username,
            secret=secret or app.config["JWT_SECRET"],
            expires_in_seconds=expires_in_seconds,
        )

    return _make_token
