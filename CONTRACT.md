# Contrato de Integração — Parte A (Auth & Front-end React) ↔ Parte B (Chat Service)

Este documento define o contrato exato entre o **Serviço de Autenticação / Front-end React (Parte A)** e o **Microsserviço de Chat (Parte B)** através do gateway **Nginx** (`http://localhost:8080`).

---

## 1. Contrato de Autenticação JWT

O `chat-service` **não** consulta o banco do serviço de autenticação (microsserviços desacoplados). A confiança é baseada exclusivamente na assinatura do token JWT:

- **Algoritmo:** `HS256`
- **Chave secreta (`JWT_SECRET`):** variável de ambiente compartilhada entre `auth-service` e `chat-service`.
  - Padrão de desenvolvimento: `super-secret-sd-key-change-in-prod`
- **Claims obrigatórias no payload:**
  - `user_id`: `int` ou `string` não vazia (ex.: `1` ou `"1"`)
  - `username`: `string` não vazia (ex.: `"alice"`)
  - `exp` (recomendado): timestamp de expiração em UTC

Exemplo de payload JWT:
```json
{
  "user_id": 42,
  "username": "alice",
  "iat": 1760000000,
  "exp": 1760003600
}
```

### Como enviar o token
- **Rotas REST (`/api/chat/*`):** header HTTP `Authorization: Bearer <token>`
- **WebSocket / Socket.IO (`/socket.io/`):**
  - Preferencial: `auth: { token: "<token>" }` no handshake do `socket.io-client`
  - Alternativo: query string `?token=<token>`

Tokens ausentes, inválidos ou expirados retornam `401 Unauthorized` no REST e recusam o handshake (`connect` retorna `false`) no Socket.IO.

---

## 2. Rotas REST (`/api/chat`)

Todas as respostas incluem o header `X-Instance-Name` (e `X-Served-By` via Nginx) indicando qual réplica processou a requisição.

### `GET /api/chat/health` (Pública)
Retorna o status da réplica:
```json
{
  "status": "ok",
  "service": "chat-service",
  "instance": "chat-replica-1"
}
```

### `POST /api/chat/rooms` (JWT obrigatório)
Cria um grupo **1:N** ou cria/reutiliza uma conversa privada **1:1**.

**Grupo 1:N (`201 Created`):**
```json
// Request
{
  "name": "Grupo Sistemas Distribuídos",
  "is_group": true,
  "members": [
    { "user_id": "2", "username": "bob" }
  ]
}
```
```json
// Response (201)
{
  "created": true,
  "served_by": "chat-replica-1",
  "room": {
    "id": 1,
    "name": "Grupo Sistemas Distribuídos",
    "is_group": true,
    "direct_key": null,
    "created_by": "1",
    "created_at": "2026-11-28T16:00:00+00:00",
    "member_count": 2,
    "members": [
      { "id": 1, "room_id": 1, "user_id": "1", "username": "alice", "joined_at": "..." },
      { "id": 2, "room_id": 1, "user_id": "2", "username": "bob", "joined_at": "..." }
    ]
  }
}
```

**Conversa Privada 1:1 (`201 Created` na primeira vez, `200 OK` se já existir):**
```json
// Request
{
  "is_group": false,
  "target_user_id": "2",
  "target_username": "bob"
}
```

### `GET /api/chat/rooms` (JWT obrigatório)
Lista todas as conversas (grupos 1:N e chats privados 1:1) em que o usuário autenticado participa.
```json
{
  "rooms": [ ... ],
  "served_by": "chat-replica-2"
}
```

### `GET /api/chat/rooms/public` (JWT obrigatório)
Lista todos os grupos públicos (`is_group: true`) disponíveis para entrar, com `is_member` e `member_count`.
```json
{
  "rooms": [
    {
      "id": 1,
      "name": "Grupo Sistemas Distribuídos",
      "is_group": true,
      "direct_key": null,
      "created_by": "1",
      "created_at": "2026-11-28T16:00:00+00:00",
      "member_count": 2,
      "is_member": false
    }
  ],
  "served_by": "chat-replica-1"
}
```

### `POST /api/chat/rooms/<room_id>/members` (JWT obrigatório)
Adiciona participante a um grupo 1:N. Se o body vier vazio `{}`, adiciona o próprio usuário autenticado.
- Retorna `201` se adicionado, `200` se já era membro.
- Retorna **`400 Bad Request`** caso `room_id` seja uma conversa privada **1:1**.
```json
// Request opcional (ou {} para entrar no grupo)
{
  "user_id": "3",
  "username": "charlie"
}
```

### `GET /api/chat/rooms/<room_id>/messages` (JWT obrigatório)
Retorna o histórico cronológico persistido da sala (`limit` padrão `100`, `offset` padrão `0`).
- Retorna `403 Forbidden` se o usuário não for membro da sala.
```json
{
  "room_id": 1,
  "messages": [
    {
      "id": 10,
      "room_id": 1,
      "sender_id": "1",
      "sender_username": "alice",
      "content": "Olá pessoal!",
      "created_at": "2026-11-28T16:01:00+00:00"
    }
  ],
  "served_by": "chat-replica-2"
}
```

---

## 3. Eventos Socket.IO (`/socket.io/`)

### Cliente → Servidor

| Evento | Payload | Descrição |
| :--- | :--- | :--- |
| `connect` | `auth: { token }` ou `?token=` | Autentica o socket e inscreve na sala pessoal `user:<user_id>`. |
| `join_room` | `{ "room_id": 1 }` | Entra em um grupo 1:N (adiciona como membro no banco automaticamente) ou em uma sala 1:1 da qual já faça parte. |
| `leave_room` | `{ "room_id": 1 }` | Sai da sala Socket.IO. |
| `send_message` | `{ "room_id": 1, "content": "Oi!" }` | Persiste a mensagem no PostgreSQL e faz broadcast `new_message` via Redis para todos na sala. |
| `send_private_message` | `{ "target_user_id": "2", "target_username": "bob", "content": "Oi!" }` | Cria/reutiliza sala 1:1, persiste e entrega `new_message` em tempo real para remetente e destinatário. |

### Servidor → Cliente

| Evento | Payload |
| :--- | :--- |
| `connected` | `{ "user_id": "1", "username": "alice", "served_by": "chat-replica-1" }` |
| `joined_room` | `{ "ok": true, "room_id": 1, "room_name": "...", "is_group": true, "served_by": "..." }` |
| `user_joined` | `{ "room_id": 1, "user_id": "2", "username": "bob", "served_by": "..." }` |
| `left_room` | `{ "ok": true, "room_id": 1, "served_by": "..." }` |
| `user_left` | `{ "room_id": 1, "user_id": "2", "username": "bob", "served_by": "..." }` |
| `new_message` | `{ "id": 10, "room_id": 1, "sender_id": "1", "sender_username": "alice", "content": "Oi!", "created_at": "...", "served_by": "chat-replica-2" }` |
| `error` | `{ "ok": false, "error": "Mensagem de erro" }` |

---

## 4. Snippet Pronto para React (`socket.io-client`)

```javascript
import { io } from "socket.io-client";

const SOCKET_URL = import.meta.env.VITE_SOCKET_URL || "http://localhost:8080";

export function createChatSocket(jwtToken) {
  const socket = io(SOCKET_URL, {
    transports: ["websocket"],
    auth: {
      token: jwtToken,
    },
  });

  socket.on("connected", (info) => {
    console.log("Conectado ao chat na réplica:", info.served_by);
  });

  socket.on("new_message", (msg) => {
    console.log(`[Sala ${msg.room_id} | ${msg.served_by}] ${msg.sender_username}: ${msg.content}`);
  });

  socket.on("error", (err) => {
    console.error("Erro Socket.IO:", err.error);
  });

  return socket;
}

// Exemplos de uso:
// socket.emit("join_room", { room_id: 1 }, (ack) => console.log(ack));
// socket.emit("send_message", { room_id: 1, content: "Olá!" }, (ack) => console.log(ack));
// socket.emit("send_private_message", { target_user_id: "2", target_username: "bob", content: "Oi Bob!" });
```

---

## 5. Encaixe da Parte A no Docker Compose e Nginx

1. **Docker Compose (`docker-compose.yml`):** descomente os serviços `auth-service` e `frontend` na rede `chat_network` garantindo a mesma variável `JWT_SECRET`.
2. **Nginx (`nginx/nginx.conf`):** descomente `upstream auth_backend`, `upstream frontend_app`, `location /api/auth/` e `location /`.
