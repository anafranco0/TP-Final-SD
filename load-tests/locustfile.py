from locust import HttpUser, between, events, task  # must come first for gevent monkey-patching

import os
import random
import threading
import time
from collections import Counter
from datetime import datetime, timedelta, timezone

import jwt
import requests
import socketio

JWT_SECRET = os.getenv("JWT_SECRET", "super-secret-sd-key-change-in-prod")
AUTH_URL = os.getenv("AUTH_URL", "").strip().rstrip("/")
NUM_GROUPS = int(os.getenv("NUM_GROUPS", "20"))
TARGET_USERS = int(os.getenv("TARGET_USERS", "100"))

_state_lock = threading.Lock()
_user_counter = 0
_group_ids: list[int] = []
_active_peers: list[tuple[str, str]] = []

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


def _record_ws_message_replica(payload) -> None:
    if isinstance(payload, dict):
        replica = payload.get("served_by") or (payload.get("message") or {}).get("served_by")
        if replica:
            with _state_lock:
                _ws_messages_by_replica[replica] += 1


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
    last_exc = None

    for attempt in range(2):
        try:
            requests.post(
                f"{AUTH_URL}/register",
                json={"username": username, "email": email, "password": password},
                timeout=30,
            )
            login_resp = requests.post(
                f"{AUTH_URL}/login",
                json={"username": username, "email": email, "password": password},
                timeout=30,
            )
            login_resp.raise_for_status()
            data = login_resp.json()
            token = data.get("token") or data.get("access_token")
            resolved_id = str(
                data.get("user_id") or data.get("user", {}).get("id") or user_id
            )
            return resolved_id, token
        except requests.RequestException as exc:
            last_exc = exc
            if attempt == 0:
                time.sleep(0.5)

    raise RuntimeError(f"Falha ao autenticar {username} em {AUTH_URL}: {last_exc}")


def _ensure_load_groups(base_url: str) -> None:
    """Create or reuse NUM_GROUPS (default 20) chat groups before traffic starts."""
    global _group_ids
    with _state_lock:
        if len(_group_ids) >= NUM_GROUPS:
            return

    try:
        _, admin_token = _obtain_jwt(999999, "load-admin")
    except Exception as exc:
        print(f"[locustfile] Aviso: não foi possível criar grupos iniciais ({exc})")
        return

    headers = {"Authorization": f"Bearer {admin_token}"}
    base = base_url.rstrip("/")

    existing_ids: list[int] = []
    try:
        resp = requests.get(f"{base}/api/chat/rooms/public", headers=headers, timeout=15)
        if resp.ok:
            _record_rest_replica(resp)
            for room in resp.json().get("rooms", []):
                if str(room.get("name", "")).startswith("LoadGroup-"):
                    existing_ids.append(room["id"])
    except requests.RequestException as exc:
        print(f"[locustfile] Aviso: erro ao listar grupos públicos ({exc})")

    created_ids = list(existing_ids)
    for idx in range(len(created_ids) + 1, NUM_GROUPS + 1):
        try:
            r = requests.post(
                f"{base}/api/chat/rooms",
                headers=headers,
                json={"name": f"LoadGroup-{idx:02d}", "is_group": True},
                timeout=15,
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
        self.sio = None
        self.ready = False
        self.headers = {}
        self.room_id = None

        with _state_lock:
            _user_counter += 1
            seq = _user_counter

        self.numeric_id = seq
        self.username = f"loaduser_{seq}"

        start_auth = time.perf_counter()
        try:
            self.user_id, self.token = _obtain_jwt(seq, self.username)
        except Exception as exc:
            elapsed_ms = (time.perf_counter() - start_auth) * 1000
            self.environment.events.request.fire(
                request_type="POST",
                name="/api/auth/login",
                response_time=elapsed_ms,
                response_length=0,
                exception=exc,
            )
            return

        self.headers = {"Authorization": f"Bearer {self.token}"}
        with _state_lock:
            _active_peers.append((self.user_id, self.username))

        if not _group_ids and self.host:
            _ensure_load_groups(self.host)

        with _state_lock:
            groups_snapshot = list(_group_ids)
        if not groups_snapshot:
            return
        self.room_id = random.choice(groups_snapshot)

        self.sio = socketio.Client(reconnection=True, logger=False, engineio_logger=False)

        @self.sio.on("connected")
        def _on_connected(data):
            replica = (data or {}).get("served_by")
            if replica:
                with _state_lock:
                    _ws_connect_by_replica[replica] += 1

        @self.sio.on("new_message")
        def _on_new_message(data):
            _record_ws_message_replica(data)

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
            self.sio.call("join_room", {"room_id": self.room_id}, timeout=10)
        except Exception:
            pass

        self.ready = True

    @task(5)
    def send_group_message(self):
        if not self.ready or not self.sio or not self.sio.connected:
            return
        start_ts = time.perf_counter()
        try:
            ack = self.sio.call(
                "send_message",
                {
                    "room_id": self.room_id,
                    "content": f"Mensagem de carga de {self.username} em {time.time():.3f}",
                },
                timeout=10,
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
        if not self.ready or not self.room_id:
            return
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
        if not self.ready or not self.sio or not self.sio.connected:
            return

        with _state_lock:
            candidates = [p for p in _active_peers if p[0] != str(self.user_id)]

        if candidates:
            target_id, target_username = random.choice(candidates)
        else:
            peer_num = random.randint(1, max(2, TARGET_USERS))
            if str(peer_num) == str(self.user_id):
                peer_num = (peer_num % TARGET_USERS) + 1
            target_id, target_username = str(peer_num), f"loaduser_{peer_num}"

        start_ts = time.perf_counter()
        try:
            ack = self.sio.call(
                "send_private_message",
                {
                    "target_user_id": target_id,
                    "target_username": target_username,
                    "content": f"DM de {self.username} para {target_username}",
                },
                timeout=10,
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
        if not self.ready:
            return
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
            if self.sio and self.sio.connected:
                self.sio.disconnect()
        except Exception:
            pass
