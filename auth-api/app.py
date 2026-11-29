from flask import Flask
from flask_cors import CORS
from flask_socketio import SocketIO

from config import Config

from routes.auth import auth_bp

from extensions import db
from extensions import jwt

from socket_events import register_socket_events

app = Flask(__name__)

CORS(app)

app.config.from_object(Config)

db.init_app(app)
jwt.init_app(app)

socketio = SocketIO(
    app,
    cors_allowed_origins="*"
)

app.register_blueprint(auth_bp)

register_socket_events(socketio)

@app.route("/")
def home():
    return {
        "status": "API funcionando"
    }

with app.app_context():
    db.create_all()

if __name__ == "__main__":
    socketio.run(
        app,
        debug=True
    )