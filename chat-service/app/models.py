from datetime import datetime, timezone

from app.extensions import db


def utc_now() -> datetime:
    """Return the current timezone-aware UTC datetime."""
    return datetime.now(timezone.utc)


def format_utc(dt: datetime | None) -> str | None:
    """Normalize naive datetimes (e.g. from SQLite) to UTC ISO-8601 strings."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


class Room(db.Model):
    __tablename__ = "rooms"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    is_group = db.Column(db.Boolean, nullable=False, default=True)
    direct_key = db.Column(db.String(160), unique=True, nullable=True, index=True)
    created_by = db.Column(db.String(64), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)

    members = db.relationship(
        "RoomMember",
        back_populates="room",
        cascade="all, delete-orphan",
        lazy="selectin",
        order_by="RoomMember.id.asc()",
    )
    messages = db.relationship(
        "Message",
        back_populates="room",
        cascade="all, delete-orphan",
        lazy="select",
    )

    def to_dict(self, include_members: bool = True) -> dict:
        data = {
            "id": self.id,
            "name": self.name,
            "is_group": self.is_group,
            "direct_key": self.direct_key,
            "created_by": self.created_by,
            "created_at": format_utc(self.created_at),
            "member_count": len(self.members),
        }
        if include_members:
            data["members"] = [m.to_dict() for m in self.members]
        return data


class RoomMember(db.Model):
    __tablename__ = "room_members"
    __table_args__ = (
        db.UniqueConstraint("room_id", "user_id", name="uq_room_member"),
    )

    id = db.Column(db.Integer, primary_key=True)
    room_id = db.Column(
        db.Integer,
        db.ForeignKey("rooms.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id = db.Column(db.String(64), nullable=False, index=True)
    username = db.Column(db.String(120), nullable=False)
    joined_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utc_now)

    room = db.relationship("Room", back_populates="members")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "room_id": self.room_id,
            "user_id": self.user_id,
            "username": self.username,
            "joined_at": format_utc(self.joined_at),
        }


class Message(db.Model):
    __tablename__ = "messages"

    id = db.Column(db.Integer, primary_key=True)
    room_id = db.Column(
        db.Integer,
        db.ForeignKey("rooms.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    sender_id = db.Column(db.String(64), nullable=False)
    sender_username = db.Column(db.String(120), nullable=False)
    content = db.Column(db.Text, nullable=False)
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        index=True,
    )

    room = db.relationship("Room", back_populates="messages")

    def to_dict(self, served_by: str | None = None) -> dict:
        data = {
            "id": self.id,
            "room_id": self.room_id,
            "sender_id": self.sender_id,
            "sender_username": self.sender_username,
            "content": self.content,
            "created_at": format_utc(self.created_at),
        }
        if served_by is not None:
            data["served_by"] = served_by
        return data
