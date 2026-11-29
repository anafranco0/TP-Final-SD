from flask import Blueprint
from flask import request
from flask import jsonify

from models import User
from extensions import db

from werkzeug.security import (
    generate_password_hash,
    check_password_hash
)

from flask_jwt_extended import (
    create_access_token
)

auth_bp = Blueprint("auth", __name__)

@auth_bp.route("/register", methods=["POST"])
def register():

    data = request.get_json()

    username = data.get("username")
    email = data.get("email")
    password = data.get("password")

    if not username or not email or not password:
        return jsonify({
            "error": "Todos os campos são obrigatórios"
        }), 400

    email_exists = User.query.filter_by(
        email=email
    ).first()

    if email_exists:
        return jsonify({
            "error": "Email já cadastrado"
        }), 400

    username_exists = User.query.filter_by(
        username=username
    ).first()

    if username_exists:
        return jsonify({
            "error": "Usuário já existe"
        }), 400

    hashed_password = generate_password_hash(password)

    user = User(
        username=username,
        email=email,
        password=hashed_password
    )

    db.session.add(user)
    db.session.commit()

    return jsonify({
        "message": "Usuário criado com sucesso"
    }), 201

@auth_bp.route("/login", methods=["POST"])
def login():

    data = request.get_json()

    email = data.get("email")
    password = data.get("password")

    if not email or not password:
        return jsonify({
            "error": "Email e senha obrigatórios"
        }), 400

    user = User.query.filter_by(
        email=email
    ).first()

    if not user:
        return jsonify({
            "error": "Credenciais inválidas"
        }), 401

    if not check_password_hash(
        user.password,
        password
    ):
        return jsonify({
            "error": "Credenciais inválidas"
        }), 401

    token = create_access_token(
        identity=str(user.id)
    )

    return jsonify({
        "token": token,
        "user": user.to_dict()
    }), 200

from flask_jwt_extended import jwt_required
from flask_jwt_extended import get_jwt_identity
@auth_bp.route("/profile", methods=["GET"])
@jwt_required()
def profile():

    user_id = get_jwt_identity()

    return jsonify({
        "message": "Acesso autorizado",
        "user_id": user_id
    }), 200