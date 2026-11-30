from flask import Blueprint, current_app, g, jsonify, request

from app.auth import jwt_required
from app.services import (
    DomainError,
    add_member_to_room,
    create_group_room,
    get_or_create_direct_room,
    get_room_messages,
    list_public_groups,
    list_user_rooms,
)

chat_bp = Blueprint("chat", __name__, url_prefix="/api/chat")


@chat_bp.errorhandler(DomainError)
def handle_domain_error(exc: DomainError):
    return jsonify({"error": exc.message}), exc.status_code


@chat_bp.get("/health")
def health_check():
    """Return service status and replica instance name."""
    return (
        jsonify(
            {
                "status": "ok",
                "service": "chat-service",
                "instance": current_app.config["INSTANCE_NAME"],
            }
        ),
        200,
    )


@chat_bp.post("/rooms")
@jwt_required
def create_room():
    """Create a 1:N group room or create/reuse a 1:1 private conversation."""
    data = request.get_json(silent=True) or {}
    user = g.current_user
    is_group = data.get("is_group", True)

    if not isinstance(is_group, bool):
        return jsonify({"error": "'is_group' deve ser booleano."}), 400

    if is_group:
        room = create_group_room(
            name=data.get("name", ""),
            creator_id=user["user_id"],
            creator_username=user["username"],
            initial_members=data.get("members"),
        )
        return (
            jsonify(
                {
                    "room": room.to_dict(),
                    "created": True,
                    "served_by": current_app.config["INSTANCE_NAME"],
                }
            ),
            201,
        )

    target_user_id = data.get("target_user_id")
    if target_user_id is None:
        return jsonify({"error": "'target_user_id' é obrigatório para chat 1:1."}), 400

    room, created = get_or_create_direct_room(
        user_id=user["user_id"],
        username=user["username"],
        target_user_id=target_user_id,
        target_username=data.get("target_username"),
    )
    return (
        jsonify(
            {
                "room": room.to_dict(),
                "created": created,
                "served_by": current_app.config["INSTANCE_NAME"],
            }
        ),
        201 if created else 200,
    )


@chat_bp.get("/rooms")
@jwt_required
def get_my_rooms():
    """List all rooms (1:1 and 1:N) the authenticated user belongs to."""
    user = g.current_user
    rooms = list_user_rooms(user["user_id"])
    return (
        jsonify(
            {
                "rooms": [room.to_dict() for room in rooms],
                "served_by": current_app.config["INSTANCE_NAME"],
            }
        ),
        200,
    )


@chat_bp.get("/rooms/public")
@jwt_required
def get_public_rooms():
    """List all public 1:N groups available to join."""
    user = g.current_user
    groups = list_public_groups()
    serialized = []
    for group in groups:
        item = group.to_dict(include_members=False)
        item["is_member"] = any(m.user_id == user["user_id"] for m in group.members)
        serialized.append(item)

    return (
        jsonify(
            {
                "rooms": serialized,
                "served_by": current_app.config["INSTANCE_NAME"],
            }
        ),
        200,
    )


@chat_bp.post("/rooms/<int:room_id>/members")
@jwt_required
def add_room_member(room_id: int):
    """Add the current user (or specified user) to a 1:N group room."""
    data = request.get_json(silent=True) or {}
    user = g.current_user

    target_id = data.get("user_id", user["user_id"])
    target_username = data.get("username")
    if target_username is None and str(target_id) == user["user_id"]:
        target_username = user["username"]

    room, member, added = add_member_to_room(
        room_id=room_id,
        user_id=target_id,
        username=target_username or "",
    )
    return (
        jsonify(
            {
                "room": room.to_dict(),
                "member": member.to_dict(),
                "added": added,
                "served_by": current_app.config["INSTANCE_NAME"],
            }
        ),
        201 if added else 200,
    )


@chat_bp.get("/rooms/<int:room_id>/messages")
@jwt_required
def list_room_messages(room_id: int):
    """Return chronological persisted history for a room (members only)."""
    user = g.current_user
    try:
        limit = int(request.args.get("limit", 100))
        offset = int(request.args.get("offset", 0))
    except ValueError:
        return jsonify({"error": "'limit' e 'offset' devem ser inteiros."}), 400

    messages = get_room_messages(
        room_id=room_id,
        user_id=user["user_id"],
        limit=limit,
        offset=offset,
    )
    return (
        jsonify(
            {
                "room_id": room_id,
                "messages": [msg.to_dict() for msg in messages],
                "served_by": current_app.config["INSTANCE_NAME"],
            }
        ),
        200,
    )
