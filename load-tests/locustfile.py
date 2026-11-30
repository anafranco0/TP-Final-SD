import os
import random
import threading
import time
from collections import Counter
from datetime import datetime, timedelta, timezone

import jwt
import requests
import socketio
from locust import HttpUser, between, events, task

JWT_SECRET = os.getenv("JWT_SECRET", "super-secret-sd-key-change-in-prod")
AUTH_URL = os.getenv("AUTH_URL", "").strip().rstrip("/")
NUM_GROUPS = int(os.getenv("NUM_GROUPS", "20"))
TARGET_USERS = int(os.getenv("TARGET_USERS", "100"))

_state_lock = threading.Lock()
_user_counter = 0
_group_ids: list[int] = []

_rest_by_replica: Counter = Counter()
_ws_connect_by_replica: Counter = Counter()
_ws_messages_by_replica: Counter = Counter()


def _record_rest_replica(response) -> None:
    replica = None
    try:
        data = response.json()
        if isinstance(data, dict):
            replica = data.get("served_by") or data.get("instance")
    except Exception:
        pass
    if not replica:
        replica = response.headers.get("X-Instance-Name") or response.headers.get(
            "X-Served-By"
        )
    if replica:
        with _state_lock:
            _rest_by_replica[replica] += 1


def _generate_local_jwt(user_id: int, username: str) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "user_id": user_id,
        "username": username,
        "iat": now,
        "exp": now + timedelta(hours=2),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm="HS256")


def _obtain_jwt(user_id: int, username: str) -> tuple[str, str]:
    """Authenticate via Parte A (AUTH_URL) if set, otherwise mint a valid local JWT."""
    if not AUTH_URL:
        return str(user_id), _generate_local_jwt(user_id, username)

    password = f"LoadTestPass!{user_id}"
    email = f"{username}@loadtest.local"
    try:
        requests.post(
            f"{AUTH_URL}/register",
            json={"username": username, "email": email, "password": password},
            timeout=5,
        )
    except requests.RequestException:
        pass

    login_resp = requests.post(
        f"{AUTH_URL}/login",
        json={"username": username, "email": email, "password": password},
        timeout=5,
    )
    login_resp.raise_for_status()
    data = login_resp.json()
    token = data.get("token") or data.get("access_token")
    resolved_id = str(data.get("user_id") or data.get("user", {}).get("id") or user_id)
    return resolved_id, token


def _ensure_load_groups(base_url: str) -> None:
    """Create or reuse NUM_GROUPS (default 20) chat groups before traffic starts."""
    global _group_ids
    with _state_lock:
        if len(_group_ids) >= NUM_GROUPS:
            return

    _, admin_token = _obtain_jwt(999999, "load-admin")
    headers = {"Authorization": f"Bearer {admin_token}"}
    base = base_url.rstrip("/")

    existing_ids: list[int] = []
    try:
        resp = requests.get(f"{base}/api/chat/rooms/public", headers=headers, timeout=10)
        if resp.ok:
            _record_rest_replica(resp)
            for room in resp.json().get("rooms", []):
                if str(room.get("name", "")).startswith("LoadGroup-"):
                    existing_ids.append(room["id"])
    except requests.RequestException:
        pass

    created_ids = list(existing_ids)
    for idx in range(len(created_ids) + 1, NUM_GROUPS + 1):
        try:
            r = requests.post(
                f"{base}/api/chat/rooms",
                headers=headers,
                json={"name": f"LoadGroup-{idx:02d}", "is_group": True},
                timeout=10,
            )
            if r.ok:
                _record_rest_replica(r)
                created_ids.append(r.json()["room"]["id"])
        except requests.RequestException:
            pass

    with _state_lock:
        _group_ids = created_ids[:NUM_GROUPS]


@events.test_start.add_listener
def on_test_start(environment, **kwargs):
    if environment.host:
        _ensure_load_groups(environment.host)


@events.test_stop.add_listener
def on_test_stop(environment, **kwargs):
    def _print_counter(title: str, counter: Counter):
        total = sum(counter.values())
        print(f"\n--- {title} (total={total}) ---")
        if total == 0:
            print("  (nenhum registro)")
            return
        for replica, count in sorted(counter.items()):
            pct = (count / total) * 100
            print(f"  {replica}: {count} ({pct:.1f}%)")

    print("\n============================================================")
    print("RELATÓRIO DE BALANCEAMENTO E DISTRIBUIÇÃO ENTRE RÉPLICAS")
    print("============================================================")
    _print_counter("Requisições REST por réplica", _rest_by_replica)
    _print_counter("Conexões WebSocket por réplica", _ws_connect_by_replica)
    _print_counter("Mensagens WebSocket por réplica", _ws_messages_by_replica)
    print("============================================================\n")


class ChatLoadUser(HttpUser):
    wait_time = between(1.0, 2.5)

    def on_start(self):
        global _user_counter
        with _state_lock:
            _user_counter += 1
            seq = _user_counter

        self.numeric_id = seq
        self.username = f"loaduser_{seq}"
        self.user_id, self.token = _obtain_jwt(seq, self.username)
        self.headers = {"Authorization": f"Bearer {self.token}"}

        if not _group_ids and self.host:
            _ensure_load_groups(self.host)

        with _state_lock:
            groups_snapshot = list(_group_ids)
        self.room_id = random.choice(groups_snapshot) if groups_snapshot else 1

        self.sio = socketio.Client(reconnection=True, logger=False, engineio_logger=False)

        @self.sio.on("connected")
        def _on_connected(data):
            replica = (data or {}).get("served_by")
            if replica:
                with _state_lock:
                    _ws_connect_by_replica[replica] += 1

        @self.sio.on("new_message")
        def _on_new_message(data):
            replica = (data or {}).get("served_by")
            if replica:
                with _state_lock:
                    _ws_messages_by_replica[replica] += 1

        start_ts = time.perf_counter()
        try:
            self.sio.connect(
                self.host,
                auth={"token": self.token},
                transports=["websocket"],
                wait_timeout=10,
            )
            elapsed_ms = (time.perf_counter() - start_ts) * 1000
            self.environment.events.request.fire(
                request_type="WS",
                name="ws_connect",
                response_time=elapsed_ms,
                response_length=0,
                exception=None,
            )
        except Exception as exc:
            elapsed_ms = (time.perf_counter() - start_ts) * 1000
            self.environment.events.request.fire(
                request_type="WS",
                name="ws_connect",
                response_time=elapsed_ms,
                response_length=0,
                exception=exc,
            )
            return

        # Join chosen group via REST + WebSocket
        with self.client.post(
            f"/api/chat/rooms/{self.room_id}/members",
            headers=self.headers,
            json={},
            name="/api/chat/rooms/[id]/members",
            catch_response=True,
        ) as resp:
            if resp.status_code in (200, 201):
                _record_rest_replica(resp)
                resp.success()
            else:
                resp.failure(f"Status inesperado ao entrar no grupo: {resp.status_code}")

        try:
            self.sio.call("join_room", {"room_id": self.room_id}, timeout=5)
        except Exception:
            pass

    @task(5)
    def send_group_message(self):
        if not self.sio.connected:
            return
        start_ts = time.perf_counter()
        try:
            ack = self.sio.call(
                "send_message",
                {
                    "room_id": self.room_id,
                    "content": f"Mensagem de carga de {self.username} em {time.time():.3f}",
                },
                timeout=5,
            )
            elapsed_ms = (time.perf_counter() - start_ts) * 1000
            if isinstance(ack, dict) and ack.get("ok"):
                self.environment.events.request.fire(
                    request_type="WS",
                    name="ws_send_message",
                    response_time=elapsed_ms,
                    response_length=len(str(ack)),
                    exception=None,
                )
            else:
                raise RuntimeError(f"Ack inválido: {ack}")
        except Exception as exc:
            elapsed_ms = (time.perf_counter() - start_ts) * 1000
            self.environment.events.request.fire(
                request_type="WS",
                name="ws_send_message",
                response_time=elapsed_ms,
                response_length=0,
                exception=exc,
            )

    @task(2)
    def read_group_history(self):
        with self.client.get(
            f"/api/chat/rooms/{self.room_id}/messages?limit=30",
            headers=self.headers,
            name="/api/chat/rooms/[id]/messages",
            catch_response=True,
        ) as resp:
            if resp.status_code == 200:
                _record_rest_replica(resp)
                resp.success()
            else:
                resp.failure(f"Erro ao ler histórico: {resp.status_code}")

    @task(2)
    def send_private_message(self):
        if not self.sio.connected:
            return
        peer_id = random.randint(1, max(2, TARGET_USERS))
        if str(peer_id) == str(self.user_id):
            peer_id = (peer_id % TARGET_USERS) + 1

        start_ts = time.perf_counter()
        try:
            ack = self.sio.call(
                "send_private_message",
                {
                    "target_user_id": str(peer_id),
                    "target_username": f"loaduser_{peer_id}",
                    "content": f"DM de {self.username} para loaduser_{peer_id}",
                },
                timeout=5,
            )
            elapsed_ms = (time.perf_counter() - start_ts) * 1000
            if isinstance(ack, dict) and ack.get("ok"):
                self.environment.events.request.fire(
                    request_type="WS",
                    name="ws_send_private_message",
                    response_time=elapsed_ms,
                    response_length=len(str(ack)),
                    exception=None,
                )
            else:
                raise RuntimeError(f"Ack inválido DM: {ack}")
        except Exception as exc:
            elapsed_ms = (time.perf_counter() - start_ts) * 1000
            self.environment.events.request.fire(
                request_type="WS",
                name="ws_send_private_message",
                response_time=elapsed_ms,
                response_length=0,
                exception=exc,
            )

    @task(1)
    def list_user_rooms(self):
        with self.client.get(
            "/api/chat/rooms",
            headers=self.headers,
            name="/api/chat/rooms",
            catch_response=True,
        ) as resp:
            if resp.status_code == 200:
                _record_rest_replica(resp)
                resp.success()
            else:
                resp.failure(f"Erro ao listar salas: {resp.status_code}")

    def on_stop(self):
        try:
            if self.sio.connected:
                self.sio.disconnect()
        except Exception:
            pass
