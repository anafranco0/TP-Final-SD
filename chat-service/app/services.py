from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import Message, Room, RoomMember


class DomainError(Exception):
    """Domain validation or state error mapped to an HTTP status code."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def make_direct_key(user_a_id: str | int, user_b_id: str | int) -> str:
    """Build a deterministic canonical key from two sorted user IDs."""
    pair = sorted([str(user_a_id).strip(), str(user_b_id).strip()])
    return f"{pair[0]}:{pair[1]}"


def _normalize_user_id(value) -> str:
    if isinstance(value, bool) or value is None:
        raise DomainError("'user_id' inválido.", 400)
    normalized = str(value).strip()
    if not normalized:
        raise DomainError("'user_id' não pode ser vazio.", 400)
    return normalized


def create_group_room(
    name: str,
    creator_id: str,
    creator_username: str,
    initial_members: list[dict] | None = None,
) -> Room:
    """Create a 1:N group room and register the creator (and optional members)."""
    clean_name = (name or "").strip()
    if not clean_name:
        raise DomainError("O nome do grupo é obrigatório.", 400)

    room = Room(
        name=clean_name[:120],
        is_group=True,
        direct_key=None,
        created_by=creator_id,
    )
    db.session.add(room)
    db.session.flush()

    seen_ids = {creator_id}
    db.session.add(
        RoomMember(
            room_id=room.id,
            user_id=creator_id,
            username=creator_username,
        )
    )

    for member in initial_members or []:
        if not isinstance(member, dict):
            continue
        raw_id = member.get("user_id")
        if raw_id is None or isinstance(raw_id, bool):
            continue
        member_id = str(raw_id).strip()
        if not member_id or member_id in seen_ids:
            continue
        seen_ids.add(member_id)
        member_name = str(member.get("username") or f"user-{member_id}").strip()
        db.session.add(
            RoomMember(
                room_id=room.id,
                user_id=member_id,
                username=member_name[:120],
            )
        )

    db.session.commit()
    db.session.refresh(room)
    return room


def get_or_create_direct_room(
    user_id: str,
    username: str,
    target_user_id: str | int,
    target_username: str | None = None,
) -> tuple[Room, bool]:
    """Create or return the unique 1:1 room for two users."""
    target_id = _normalize_user_id(target_user_id)
    if target_id == user_id:
        raise DomainError("Não é possível criar conversa privada consigo mesmo.", 400)

    key = make_direct_key(user_id, target_id)
    existing = Room.query.filter_by(direct_key=key).first()
    if existing:
        return existing, False

    clean_target_name = (target_username or "").strip() or f"user-{target_id}"
    room = Room(
        name=f"DM {username} & {clean_target_name}"[:120],
        is_group=False,
        direct_key=key,
        created_by=user_id,
    )
    try:
        db.session.add(room)
        db.session.flush()
        db.session.add(RoomMember(room_id=room.id, user_id=user_id, username=username))
        db.session.add(
            RoomMember(
                room_id=room.id,
                user_id=target_id,
                username=clean_target_name[:120],
            )
        )
        db.session.commit()
        db.session.refresh(room)
        return room, True
    except IntegrityError:
        db.session.rollback()
        existing = Room.query.filter_by(direct_key=key).first()
        if existing:
            return existing, False
        raise


def add_member_to_room(
    room_id: int,
    user_id: str | int,
    username: str,
) -> tuple[Room, RoomMember, bool]:
    """Add a participant to a 1:N group room. Rejects 1:1 direct rooms with 400."""
    room = db.session.get(Room, room_id)
    if not room:
        raise DomainError("Sala não encontrada.", 404)

    if not room.is_group:
        raise DomainError(
            "Não é permitido adicionar participantes em uma conversa privada 1:1.",
            400,
        )

    member_id = _normalize_user_id(user_id)
    clean_username = (username or "").strip() or f"user-{member_id}"

    existing = RoomMember.query.filter_by(room_id=room.id, user_id=member_id).first()
    if existing:
        return room, existing, False

    member = RoomMember(
        room_id=room.id,
        user_id=member_id,
        username=clean_username[:120],
    )
    try:
        db.session.add(member)
        db.session.commit()
        db.session.refresh(room)
        return room, member, True
    except IntegrityError:
        db.session.rollback()
        existing = RoomMember.query.filter_by(room_id=room.id, user_id=member_id).first()
        if existing:
            return room, existing, False
        raise


def is_room_member(room_id: int, user_id: str) -> bool:
    return (
        RoomMember.query.filter_by(room_id=room_id, user_id=user_id).first()
        is not None
    )


def list_user_rooms(user_id: str) -> list[Room]:
    """List all 1:1 and 1:N rooms where the user is a member."""
    return (
        Room.query.join(RoomMember, Room.id == RoomMember.room_id)
        .filter(RoomMember.user_id == user_id)
        .order_by(Room.created_at.desc(), Room.id.desc())
        .all()
    )


def list_public_groups() -> list[Room]:
    """List all 1:N group rooms available to join."""
    return (
        Room.query.filter_by(is_group=True)
        .order_by(Room.created_at.desc(), Room.id.desc())
        .all()
    )


def create_message(
    room_id: int,
    sender_id: str,
    sender_username: str,
    content: str,
) -> Message:
    """Validate membership and persist a chat message."""
    clean_content = (content or "").strip() if isinstance(content, str) else ""
    if not clean_content:
        raise DomainError("O conteúdo da mensagem não pode ser vazio.", 400)

    room = db.session.get(Room, room_id)
    if not room:
        raise DomainError("Sala não encontrada.", 404)

    if not is_room_member(room_id, sender_id):
        raise DomainError("Usuário não é membro desta sala.", 403)

    message = Message(
        room_id=room_id,
        sender_id=sender_id,
        sender_username=sender_username,
        content=clean_content,
    )
    db.session.add(message)
    db.session.commit()
    db.session.refresh(message)
    return message


def get_room_messages(
    room_id: int,
    user_id: str,
    limit: int = 100,
    offset: int = 0,
) -> list[Message]:
    """Return chronological message history only if the user is a room member."""
    room = db.session.get(Room, room_id)
    if not room:
        raise DomainError("Sala não encontrada.", 404)

    if not is_room_member(room_id, user_id):
        raise DomainError("Acesso negado: você não é membro desta sala.", 403)

    safe_limit = max(1, min(limit, 500))
    safe_offset = max(0, offset)
    return (
        Message.query.filter_by(room_id=room_id)
        .order_by(Message.created_at.asc(), Message.id.asc())
        .offset(safe_offset)
        .limit(safe_limit)
        .all()
    )
