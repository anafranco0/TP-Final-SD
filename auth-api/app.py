import time

from flask import Flask
from flask_cors import CORS
from flask_socketio import SocketIO
from sqlalchemy.exc import IntegrityError, OperationalError

from config import Config
from extensions import db, jwt
from routes.auth import auth_bp
from socket_events import register_socket_events

app = Flask(__name__)

CORS(app)

app.config.from_object(Config)

db.init_app(app)
jwt.init_app(app)

socketio = SocketIO(app, cors_allowed_origins="*")

app.register_blueprint(auth_bp)

register_socket_events(socketio)


@app.route("/")
def home():
    return {"status": "API funcionando"}


def _init_db_with_retry(max_attempts: int = 5) -> None:
    import models  # noqa: F401

    for attempt in range(1, max_attempts + 1):
        try:
            db.create_all()
            return
        except (OperationalError, IntegrityError):
            db.session.rollback()
            if attempt == max_attempts:
                raise
            time.sleep(1.5)


with app.app_context():
    _init_db_with_retry()

if __name__ == "__main__":
    socketio.run(app, debug=True)
