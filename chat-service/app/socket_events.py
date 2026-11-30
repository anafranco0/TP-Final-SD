from flask import current_app, request
from flask_socketio import emit
from flask_socketio import join_room as sio_join_room
from flask_socketio import leave_room as sio_leave_room

from app.auth import AuthError, decode_jwt_token
from app.extensions import db, socketio
from app.models import Room
from app.services import (
    DomainError,
    add_member_to_room,
    create_message,
    get_or_create_direct_room,
    is_room_member,
)

# Maps Socket.IO session ID (request.sid) -> {"user_id": str, "username": str}
connected_users: dict[str, dict[str, str]] = {}


def _extract_socket_token(auth: dict | None) -> str | None:
    """Extract JWT from Socket.IO auth payload, query string ?token=, or header."""
    token = None
    if isinstance(auth, dict):
        token = auth.get("token")
    if not token:
        token = request.args.get("token")
    if not token:
        token = request.headers.get("Authorization")
    if isinstance(token, str) and token.lower().startswith("bearer "):
        token = token.split(" ", 1)[1].strip()
    return token


def _require_socket_user() -> dict[str, str] | None:
    user = connected_users.get(request.sid)
    if not user:
        emit("error", {"error": "Conexão não autenticada."})
        return None
    return user


def _parse_room_id(raw_room_id) -> int | None:
    if isinstance(raw_room_id, bool) or raw_room_id is None:
        return None
    try:
        return int(raw_room_id)
    except (TypeError, ValueError):
        return None


@socketio.on("connect")
def handle_connect(auth=None):
    token = _extract_socket_token(auth)
    if not token:
        return False

    try:
        user = decode_jwt_token(token, current_app.config["JWT_SECRET"])
    except AuthError:
        return False

    connected_users[request.sid] = user
    # Personal room allows delivering 1:1 private messages before the recipient joins the DM room
    sio_join_room(f"user:{user['user_id']}")

    emit(
        "connected",
        {
            "user_id": user["user_id"],
            "username": user["username"],
            "served_by": current_app.config["INSTANCE_NAME"],
        },
    )
    return True


@socketio.on("disconnect")
def handle_disconnect():
    connected_users.pop(request.sid, None)


@socketio.on("join_room")
def handle_join_room(data):
    user = _require_socket_user()
    if not user:
        return {"ok": False, "error": "Conexão não autenticada."}

    payload = data if isinstance(data, dict) else {}
    room_id = _parse_room_id(payload.get("room_id"))
    if room_id is None:
        err = {"ok": False, "error": "'room_id' inválido."}
        emit("error", err)
        return err

    room = db.session.get(Room, room_id)
    if not room:
        err = {"ok": False, "error": "Sala não encontrada."}
        emit("error", err)
        return err

    if room.is_group:
        try:
            add_member_to_room(room.id, user["user_id"], user["username"])
        except DomainError as exc:
            err = {"ok": False, "error": exc.message}
            emit("error", err)
            return err
    elif not is_room_member(room.id, user["user_id"]):
        err = {"ok": False, "error": "Acesso negado à conversa privada 1:1."}
        emit("error", err)
        return err

    sio_join_room(f"room:{room.id}")
    served_by = current_app.config["INSTANCE_NAME"]
    ack_payload = {
        "ok": True,
        "room_id": room.id,
        "room_name": room.name,
        "is_group": room.is_group,
        "served_by": served_by,
    }
    emit("joined_room", ack_payload)
    emit(
        "user_joined",
        {
            "room_id": room.id,
            "user_id": user["user_id"],
            "username": user["username"],
            "served_by": served_by,
        },
        to=f"room:{room.id}",
        include_self=False,
    )
    return ack_payload


@socketio.on("leave_room")
def handle_leave_room(data):
    user = _require_socket_user()
    if not user:
        return {"ok": False, "error": "Conexão não autenticada."}

    payload = data if isinstance(data, dict) else {}
    room_id = _parse_room_id(payload.get("room_id"))
    if room_id is None:
        err = {"ok": False, "error": "'room_id' inválido."}
        emit("error", err)
        return err

    sio_leave_room(f"room:{room_id}")
    ack_payload = {
        "ok": True,
        "room_id": room_id,
        "served_by": current_app.config["INSTANCE_NAME"],
    }
    emit("left_room", ack_payload)
    emit(
        "user_left",
        {
            "room_id": room_id,
            "user_id": user["user_id"],
            "username": user["username"],
            "served_by": current_app.config["INSTANCE_NAME"],
        },
        to=f"room:{room_id}",
        include_self=False,
    )
    return ack_payload


@socketio.on("send_message")
def handle_send_message(data):
    user = _require_socket_user()
    if not user:
        return {"ok": False, "error": "Conexão não autenticada."}

    payload = data if isinstance(data, dict) else {}
    room_id = _parse_room_id(payload.get("room_id"))
    content = payload.get("content", "")

    if room_id is None:
        err = {"ok": False, "error": "'room_id' inválido."}
        emit("error", err)
        return err

    try:
        message = create_message(
            room_id=room_id,
            sender_id=user["user_id"],
            sender_username=user["username"],
            content=content,
        )
    except DomainError as exc:
        err = {"ok": False, "error": exc.message}
        emit("error", err)
        return err

    served_by = current_app.config["INSTANCE_NAME"]
    msg_payload = message.to_dict(served_by=served_by)
    emit("new_message", msg_payload, to=f"room:{room_id}")
    return {"ok": True, "message": msg_payload}


@socketio.on("send_private_message")
def handle_send_private_message(data):
    user = _require_socket_user()
    if not user:
        return {"ok": False, "error": "Conexão não autenticada."}

    payload = data if isinstance(data, dict) else {}
    target_user_id = payload.get("target_user_id")
    target_username = payload.get("target_username")
    content = payload.get("content", "")

    try:
        room, _ = get_or_create_direct_room(
            user_id=user["user_id"],
            username=user["username"],
            target_user_id=target_user_id,
            target_username=target_username,
        )
        message = create_message(
            room_id=room.id,
            sender_id=user["user_id"],
            sender_username=user["username"],
            content=content,
        )
    except DomainError as exc:
        err = {"ok": False, "error": exc.message}
        emit("error", err)
        return err

    sio_join_room(f"room:{room.id}")

    served_by = current_app.config["INSTANCE_NAME"]
    msg_payload = message.to_dict(served_by=served_by)
    msg_payload["is_group"] = False
    msg_payload["direct_key"] = room.direct_key
    msg_payload["target_user_id"] = str(target_user_id).strip()

    # Deliver directly to both participants' personal rooms so the recipient
    # receives real-time 1:1 messages across replicas without needing prior join_room.
    target_room = f"user:{msg_payload['target_user_id']}"
    sender_room = f"user:{user['user_id']}"
    emit("new_message", msg_payload, to=target_room)
    if sender_room != target_room:
        emit("new_message", msg_payload, to=sender_room)

    return {"ok": True, "room": room.to_dict(), "message": msg_payload}
