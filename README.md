# TP-Final-SD - Sistema de Chat Distribuído

Projeto da disciplina de Sistemas Distribuídos com autenticação via JWT (`auth-api`), front-end em React (`frontend`), microsserviço de chat em Flask/Socket.IO replicado em duas instâncias (`chat-service`), Redis para sincronização entre réplicas, PostgreSQL para persistência e Nginx fazendo o balanceamento de carga.

## Pré-requisitos

- **Docker Desktop** instalado e aberto (não precisa instalar PostgreSQL, Redis, Nginx nem Node.js na máquina)
- **Git**
- **Python 3.11+** (só se for rodar os testes do `pytest` ou o `Locust` fora do Docker)

## Como rodar o projeto completo

1. Clone o repositório e entre na pasta:

```bash
git clone <url-do-repositorio>
cd TP-Final-SD
```

2. Suba todos os serviços com o Docker Compose (garanta que o Docker Desktop já está aberto):

```bash
docker compose up --build -d
```

Na primeira vez demora um pouco porque baixa as imagens e compila o front-end e os serviços Python.

3. Confira se todos os 7 containers subiram (`postgres`, `redis`, `auth-api`, `chat-service-1`, `chat-service-2`, `frontend` e `nginx`):

```bash
docker compose ps
```

4. Acesse no navegador:

```text
http://localhost:8080
```

Para testar conversa entre dois usuários ao mesmo tempo, abra uma janela normal e uma janela anônima em `http://localhost:8080`, cadastre dois usuários em `/register`, faça login e entre no chat pelo Dashboard.

## Testar o balanceamento e alta disponibilidade

Para ver o Nginx alternando entre as duas réplicas (`chat-replica-1` e `chat-replica-2`), abra `http://localhost:8080/api/chat/health` algumas vezes ou rode no PowerShell:

```powershell
1..6 | ForEach-Object { (Invoke-RestMethod http://localhost:8080/api/chat/health).instance }
```

Para simular a queda de uma réplica e testar a tolerância a falhas:

```powershell
docker compose stop chat-service-1
```

O chat continua funcionando normalmente pela `chat-replica-2`. Para ligar a réplica 1 de volta:

```powershell
docker compose start chat-service-1
```

## Rodar os testes unitários e de integração (`pytest`)

Os testes do `chat-service` usam SQLite em memória e rodam sem precisar do Docker.

**Windows (PowerShell):**

```powershell
cd chat-service
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -v
```

**Linux / macOS:**

```bash
cd chat-service
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest -v
```

## Rodar o teste de carga (`Locust`)

Com o `docker compose` rodando na porta `8080`, crie o ambiente virtual na pasta `load-tests`:

```powershell
cd load-tests
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Para rodar com 100 usuários simultâneos e 20 grupos durante 60 segundos usando a `auth-api`:

```powershell
$env:AUTH_URL = "http://localhost:8080/api/auth"
.\.venv\Scripts\locust.exe -f locustfile.py --headless -u 100 -r 20 -t 60s --host http://localhost:8080
```

No final da execução aparece o resumo com quantas requisições e mensagens cada réplica atendeu.

## Parar os containers

```bash
docker compose down
```

Se quiser limpar também os dados salvos no banco do PostgreSQL:

```bash
docker compose down -v
```
