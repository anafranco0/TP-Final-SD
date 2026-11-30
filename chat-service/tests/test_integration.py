from app.extensions import socketio


def test_health_endpoint(client):
    resp = client.get("/api/chat/health")
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["status"] == "ok"
    assert data["instance"] == "test-replica-1"
    assert resp.headers.get("X-Instance-Name") == "test-replica-1"


def test_unauthenticated_rest_and_socket_rejected(app, client, make_token):
    protected_routes = [
        ("GET", "/api/chat/rooms"),
        ("POST", "/api/chat/rooms"),
        ("GET", "/api/chat/rooms/public"),
        ("POST", "/api/chat/rooms/1/members"),
        ("GET", "/api/chat/rooms/1/messages"),
    ]
    for method, path in protected_routes:
        resp = client.open(path, method=method)
        assert resp.status_code == 401

        bad_resp = client.open(
            path,
            method=method,
            headers={"Authorization": "Bearer invalid-token"},
        )
        assert bad_resp.status_code == 401

    expired = make_token(1, "alice", expires_in_seconds=-10)
    exp_resp = client.get(
        "/api/chat/rooms",
        headers={"Authorization": f"Bearer {expired}"},
    )
    assert exp_resp.status_code == 401

    # Socket.IO rejects missing, invalid, and expired tokens
    sio_no_auth = socketio.test_client(app)
    assert sio_no_auth.is_connected() is False

    sio_bad_auth = socketio.test_client(app, auth={"token": "bad.token.here"})
    assert sio_bad_auth.is_connected() is False

    sio_expired = socketio.test_client(app, query_string=f"token={expired}")
    assert sio_expired.is_connected() is False


def test_group_chat_realtime_and_persistence_flow(app, client, make_token):
    alice_token = make_token(1, "alice")
    bob_token = make_token("2", "bob")
    charlie_token = make_token(3, "charlie")

    # 1. Alice creates a 1:N group via REST
    create_resp = client.post(
        "/api/chat/rooms",
        headers={"Authorization": f"Bearer {alice_token}"},
        json={"name": "Projeto SD", "is_group": True},
    )
    assert create_resp.status_code == 201
    room_id = create_resp.get_json()["room"]["id"]

    # 2. Bob sees it in /rooms/public before joining
    pub_resp = client.get(
        "/api/chat/rooms/public",
        headers={"Authorization": f"Bearer {bob_token}"},
    )
    assert pub_resp.status_code == 200
    public_rooms = pub_resp.get_json()["rooms"]
    assert len(public_rooms) == 1
    assert public_rooms[0]["id"] == room_id
    assert public_rooms[0]["is_member"] is False

    # 3. Connect Alice (auth dict) and Bob (query string ?token=) via Socket.IO
    alice_sio = socketio.test_client(app, auth={"token": alice_token})
    bob_sio = socketio.test_client(app, query_string=f"token={bob_token}")
    assert alice_sio.is_connected() is True
    assert bob_sio.is_connected() is True

    alice_connect_events = alice_sio.get_received()
    assert any(
        e["name"] == "connected" and e["args"][0]["served_by"] == "test-replica-1"
        for e in alice_connect_events
    )

    # Clear initial connect events on Bob
    bob_sio.get_received()

    # 4. Both join the room
    ack_alice = alice_sio.emit("join_room", {"room_id": room_id}, callback=True)
    ack_bob = bob_sio.emit("join_room", {"room_id": room_id}, callback=True)
    assert ack_alice["ok"] is True
    assert ack_bob["ok"] is True

    # Clear join notifications
    alice_sio.get_received()
    bob_sio.get_received()

    # 5. Alice sends a message -> both receive real-time broadcast with served_by
    send_ack = alice_sio.emit(
        "send_message",
        {"room_id": room_id, "content": "Olá grupo!"},
        callback=True,
    )
    assert send_ack["ok"] is True
    assert send_ack["message"]["served_by"] == "test-replica-1"

    alice_msgs = [e["args"][0] for e in alice_sio.get_received() if e["name"] == "new_message"]
    bob_msgs = [e["args"][0] for e in bob_sio.get_received() if e["name"] == "new_message"]
    assert len(alice_msgs) == 1
    assert len(bob_msgs) == 1
    assert bob_msgs[0]["content"] == "Olá grupo!"
    assert bob_msgs[0]["sender_username"] == "alice"
    assert bob_msgs[0]["served_by"] == "test-replica-1"

    # 6. Verify persisted history via REST (member allowed, non-member blocked with 403)
    hist_resp = client.get(
        f"/api/chat/rooms/{room_id}/messages",
        headers={"Authorization": f"Bearer {bob_token}"},
    )
    assert hist_resp.status_code == 200
    messages = hist_resp.get_json()["messages"]
    assert len(messages) == 1
    assert messages[0]["content"] == "Olá grupo!"

    charlie_hist = client.get(
        f"/api/chat/rooms/{room_id}/messages",
        headers={"Authorization": f"Bearer {charlie_token}"},
    )
    assert charlie_hist.status_code == 403

    # 7. Charlie joins via REST and can now read history
    join_rest = client.post(
        f"/api/chat/rooms/{room_id}/members",
        headers={"Authorization": f"Bearer {charlie_token}"},
        json={},
    )
    assert join_rest.status_code == 201
    charlie_hist_after = client.get(
        f"/api/chat/rooms/{room_id}/messages",
        headers={"Authorization": f"Bearer {charlie_token}"},
    )
    assert charlie_hist_after.status_code == 200
    assert len(charlie_hist_after.get_json()["messages"]) == 1

    # 8. Bob leaves the room cleanly
    leave_ack = bob_sio.emit("leave_room", {"room_id": room_id}, callback=True)
    assert leave_ack["ok"] is True

    alice_sio.disconnect()
    bob_sio.disconnect()


def test_private_message_1to1_realtime_and_history(app, client, make_token):
    alice_token = make_token("10", "alice")
    bob_token = make_token("20", "bob")
    charlie_token = make_token("30", "charlie")

    alice_sio = socketio.test_client(app, auth={"token": alice_token})
    bob_sio = socketio.test_client(app, auth={"token": bob_token})
    charlie_sio = socketio.test_client(app, auth={"token": charlie_token})

    # Flush connect events
    alice_sio.get_received()
    bob_sio.get_received()
    charlie_sio.get_received()

    # Alice sends 1:1 private message to Bob
    ack1 = alice_sio.emit(
        "send_private_message",
        {
            "target_user_id": "20",
            "target_username": "bob",
            "content": "Oi Bob, tudo bem?",
        },
        callback=True,
    )
    assert ack1["ok"] is True
    dm_room_id = ack1["room"]["id"]
    assert ack1["room"]["is_group"] is False
    assert ack1["room"]["direct_key"] == "10:20"

    bob_events = [e["args"][0] for e in bob_sio.get_received() if e["name"] == "new_message"]
    alice_events = [e["args"][0] for e in alice_sio.get_received() if e["name"] == "new_message"]
    charlie_events = charlie_sio.get_received()

    assert len(bob_events) == 1
    assert len(alice_events) == 1
    assert bob_events[0]["content"] == "Oi Bob, tudo bem?"
    assert bob_events[0]["served_by"] == "test-replica-1"
    assert charlie_events == []

    # Bob replies -> reuses exact same 1:1 room
    ack2 = bob_sio.emit(
        "send_private_message",
        {
            "target_user_id": "10",
            "target_username": "alice",
            "content": "Tudo ótimo, Alice!",
        },
        callback=True,
    )
    assert ack2["ok"] is True
    assert ack2["room"]["id"] == dm_room_id

    # Both Alice and Bob see the DM room in GET /api/chat/rooms
    rooms_bob = client.get(
        "/api/chat/rooms",
        headers={"Authorization": f"Bearer {bob_token}"},
    ).get_json()["rooms"]
    assert len(rooms_bob) == 1
    assert rooms_bob[0]["id"] == dm_room_id
    assert rooms_bob[0]["is_group"] is False

    # Persisted history has both messages in chronological order
    dm_history = client.get(
        f"/api/chat/rooms/{dm_room_id}/messages",
        headers={"Authorization": f"Bearer {alice_token}"},
    )
    assert dm_history.status_code == 200
    assert [m["content"] for m in dm_history.get_json()["messages"]] == [
        "Oi Bob, tudo bem?",
        "Tudo ótimo, Alice!",
    ]

    # Charlie cannot join the 1:1 room via REST or Socket.IO
    rest_block = client.post(
        f"/api/chat/rooms/{dm_room_id}/members",
        headers={"Authorization": f"Bearer {charlie_token}"},
        json={},
    )
    assert rest_block.status_code == 400

    sio_block = charlie_sio.emit("join_room", {"room_id": dm_room_id}, callback=True)
    assert sio_block["ok"] is False

    alice_sio.disconnect()
    bob_sio.disconnect()
    charlie_sio.disconnect()
