from datetime import datetime, timedelta, timezone

import pytest

from app.auth import AuthError, decode_jwt_token, generate_jwt_token
from app.extensions import db
from app.models import Message, Room
from app.services import (
    DomainError,
    add_member_to_room,
    create_group_room,
    create_message,
    get_or_create_direct_room,
    get_room_messages,
)


def test_jwt_valid_int_and_str_user_id():
    secret = "unit-secret-key-at-least-32-bytes"

    token_int = generate_jwt_token(user_id=42, username="alice", secret=secret)
    claims_int = decode_jwt_token(token_int, secret)
    assert claims_int == {"user_id": "42", "username": "alice"}

    token_str = generate_jwt_token(user_id="user-abc", username="bob", secret=secret)
    claims_str = decode_jwt_token(token_str, secret)
    assert claims_str == {"user_id": "user-abc", "username": "bob"}


def test_jwt_invalid_and_missing_claims():
    secret = "unit-secret-key-at-least-32-bytes"
    token = generate_jwt_token(user_id=1, username="alice", secret=secret)

    with pytest.raises(AuthError):
        decode_jwt_token(token, "wrong-secret-key-at-least-32-bytes")

    with pytest.raises(AuthError):
        decode_jwt_token("not.a.jwt", secret)

    with pytest.raises(AuthError):
        decode_jwt_token("", secret)

    import jwt

    no_uid = jwt.encode({"username": "alice"}, secret, algorithm="HS256")
    with pytest.raises(AuthError):
        decode_jwt_token(no_uid, secret)

    no_uname = jwt.encode({"user_id": 1}, secret, algorithm="HS256")
    with pytest.raises(AuthError):
        decode_jwt_token(no_uname, secret)

    bool_uid = jwt.encode({"user_id": True, "username": "alice"}, secret, algorithm="HS256")
    with pytest.raises(AuthError):
        decode_jwt_token(bool_uid, secret)


def test_jwt_expired():
    secret = "unit-secret-key-at-least-32-bytes"
    expired_token = generate_jwt_token(
        user_id=10,
        username="alice",
        secret=secret,
        expires_in_seconds=-30,
    )
    with pytest.raises(AuthError, match="expirado"):
        decode_jwt_token(expired_token, secret)


def test_create_and_persist_group_room(app):
    with app.app_context():
        room = create_group_room(
            name="Sistemas Distribuidos",
            creator_id="1",
            creator_username="alice",
            initial_members=[{"user_id": 2, "username": "bob"}],
        )

        persisted = db.session.get(Room, room.id)
        assert persisted is not None
        assert persisted.name == "Sistemas Distribuidos"
        assert persisted.is_group is True
        assert persisted.direct_key is None
        assert len(persisted.members) == 2
        assert {m.user_id for m in persisted.members} == {"1", "2"}


def test_direct_room_idempotency(app):
    with app.app_context():
        room1, created1 = get_or_create_direct_room("10", "alice", "2", "bob")
        room2, created2 = get_or_create_direct_room("2", "bob", "10", "alice")

        assert created1 is True
        assert created2 is False
        assert room1.id == room2.id
        assert room1.is_group is False
        assert room1.direct_key == "10:2"
        assert Room.query.filter_by(is_group=False).count() == 1

        with pytest.raises(DomainError) as exc_info:
            get_or_create_direct_room("10", "alice", "10", "alice")
        assert exc_info.value.status_code == 400


def test_block_third_member_on_direct_room(app, client, make_token):
    with app.app_context():
        room, _ = get_or_create_direct_room("1", "alice", "2", "bob")
        room_id = room.id

        with pytest.raises(DomainError) as exc_info:
            add_member_to_room(room_id, "3", "charlie")
        assert exc_info.value.status_code == 400

    token_charlie = make_token("3", "charlie")
    resp = client.post(
        f"/api/chat/rooms/{room_id}/members",
        headers={"Authorization": f"Bearer {token_charlie}"},
        json={},
    )
    assert resp.status_code == 400
    assert "1:1" in resp.get_json()["error"]


def test_message_persistence_and_chronological_order(app):
    with app.app_context():
        room = create_group_room("Geral", "1", "alice")

        t0 = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
        m_late = Message(
            room_id=room.id,
            sender_id="1",
            sender_username="alice",
            content="Segunda mensagem",
            created_at=t0 + timedelta(seconds=10),
        )
        m_early = Message(
            room_id=room.id,
            sender_id="1",
            sender_username="alice",
            content="Primeira mensagem",
            created_at=t0,
        )
        db.session.add_all([m_late, m_early])
        db.session.commit()

        create_message(room.id, "1", "alice", "Terceira mensagem")

        history = get_room_messages(room.id, "1")
        assert [m.content for m in history] == [
            "Primeira mensagem",
            "Segunda mensagem",
            "Terceira mensagem",
        ]
        assert history[0].to_dict()["created_at"].endswith("+00:00")
