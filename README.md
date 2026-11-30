# Sistema de Chat Distribuído — TP Final (Parte A + Parte B)

Sistema completo de chat distribuído em tempo real integrado com **Nginx** (`least_conn`), **Auth API (Parte A)**, **2 réplicas do Chat Service (Parte B)**, **Redis 7 Pub/Sub**, **PostgreSQL 16** e **Front-end React**.

---

## Arquitetura Integrada

```text
Navegador / Locust (http://localhost:8080)
          │
          ▼
     Nginx (8080:80)
      ├── /               ──► frontend (React + Vite)
      ├── /api/auth/      ──► auth-api (Flask + JWT HS256)
      ├── /api/chat/      ──► chat-service-1 / chat-service-2 (least_conn)
      └── /socket.io/     ──► chat-service-1 / chat-service-2 (WebSocket)
                                       │
                        ┌──────────────┴──────────────┐
                        ▼                             ▼
                  PostgreSQL 16                    Redis 7
            (users, rooms, messages)      (Pub/Sub entre réplicas)
```

---

## 1. Como Rodar Tudo com Docker (Recomendado)

Na raiz do projeto:

```powershell
docker compose up --build -d
```

Verifique se os 7 containers subiram saudáveis:

```powershell
docker compose ps
```

Acesse a aplicação no navegador:
- **Front-end React:** http://localhost:8080
- **Health do Chat (balanceado):** http://localhost:8080/api/chat/health

> **Teste rápido com 2 usuários:** abra `http://localhost:8080` em duas janelas (uma normal e uma anônima), cadastre 2 usuários em `/register`, faça login e crie um grupo 1:N ou clique em um usuário para conversar 1:1 em tempo real.

---

## 2. Rodar Testes Automatizados (`pytest`)

Os testes unitários e de integração da Parte B usam `sqlite:///:memory:` e rodam sem Docker:

```powershell
cd chat-service
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -v
```

---

## 3. Testar Alta Disponibilidade (Failover)

Com o Docker Compose rodando:

```powershell
# Simular queda da réplica 1
docker compose stop chat-service-1

# O sistema continua respondendo pela réplica 2
1..4 | ForEach-Object { (Invoke-RestMethod http://localhost:8080/api/chat/health).instance }

# Subir a réplica 1 novamente
docker compose start chat-service-1
```

---

## 4. Teste de Carga e Concorrência (Locust — 100 usuários e 20 grupos)

Com o Docker Compose no ar em `http://localhost:8080`:

```powershell
cd load-tests
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

**Integrado com a Parte A (`auth-api` emitindo os tokens reais):**
```powershell
$env:AUTH_URL = "http://localhost:8080/api/auth"
.\.venv\Scripts\locust.exe -f locustfile.py --headless -u 100 -r 20 -t 60s --host http://localhost:8080
```

**Testando apenas a Parte B (JWT local via `JWT_SECRET`):**
```powershell
$env:AUTH_URL = ""
.\.venv\Scripts\locust.exe -f locustfile.py --headless -u 100 -r 20 -t 60s --host http://localhost:8080
```

Ao final, o script exibe o relatório de quantas requisições REST, conexões WebSocket e mensagens foram atendidas por `chat-replica-1` vs `chat-replica-2`.

---

## 5. Desligar o Ambiente

```powershell
docker compose down      # Para os containers mantendo o banco
docker compose down -v   # Para os containers e apaga o volume do banco
```
