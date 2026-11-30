import { useState, useEffect, useRef, useCallback } from "react";
import { authApi, chatApi } from "../services/api";
import { createChatSocket } from "../services/socket";

function formatDateTime(isoString) {
  if (!isoString) return "";
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleString("pt-BR", {
    day: "2-digit",
    month: "2-digit",
    year: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function Chat() {
  const token = localStorage.getItem("token");
  const username = localStorage.getItem("username") || "Usuário";
  const userId = localStorage.getItem("userId") || "";

  const [message, setMessage] = useState("");
  const [messages, setMessages] = useState([]);
  const [selectedChat, setSelectedChat] = useState("");
  const [selectedRoom, setSelectedRoom] = useState(null);
  const [selectedTarget, setSelectedTarget] = useState(null);
  const [participants, setParticipants] = useState([]);
  const [newGroup, setNewGroup] = useState("");
  const [selectedGroupMembers, setSelectedGroupMembers] = useState([]);
  const [groups, setGroups] = useState([]);
  const [conversations, setConversations] = useState([]);

  const socketRef = useRef(null);
  const activeRoomIdRef = useRef(null);

  const loadChatLists = useCallback(async () => {
    if (!token) return;
    try {
      const [usersRes, roomsRes] = await Promise.all([
        authApi.get("/users"),
        chatApi.get("/rooms"),
      ]);
      setConversations(
        (usersRes.data.users || []).filter(
          (u) => String(u.id) !== String(userId)
        )
      );
      setGroups((roomsRes.data.rooms || []).filter((r) => r.is_group));
    } catch (err) {
      console.error("Erro ao carregar conversas:", err);
    }
  }, [token, userId]);

  const loadRoomParticipants = useCallback(async (roomId) => {
    if (!token || !roomId) return;
    try {
      const res = await chatApi.get("/rooms");
      const found = (res.data.rooms || []).find((r) => r.id === roomId);
      setParticipants(found?.members || []);
    } catch (err) {
      console.error("Erro ao carregar participantes:", err);
    }
  }, [token]);

  useEffect(() => {
    if (!token) return;

    loadChatLists();
    const intervalId = setInterval(loadChatLists, 5000);

    const socket = createChatSocket(token);
    socketRef.current = socket;

    socket.on("new_message", (data) => {
      if (data.room_id !== activeRoomIdRef.current) {
        loadChatLists();
        return;
      }

      const formatted = {
        id: data.id,
        user: data.sender_username,
        text: data.content,
        createdAt: data.created_at,
        sender: String(data.sender_id) === String(userId) ? "me" : "other",
      };

      setMessages((prev) => {
        if (prev.some((m) => m.id === formatted.id)) return prev;
        return [...prev, formatted];
      });
    });

    socket.on("user_joined", (data) => {
      if (data?.room_id === activeRoomIdRef.current) {
        loadRoomParticipants(data.room_id);
      }
    });

    return () => {
      clearInterval(intervalId);
      socket.disconnect();
      socketRef.current = null;
    };
  }, [token, userId, loadChatLists, loadRoomParticipants]);

  async function openRoom(room, displayTitle, targetUser = null) {
    setSelectedChat(displayTitle);
    setSelectedRoom(room);
    setSelectedTarget(targetUser);
    activeRoomIdRef.current = room.id;

    if (room.is_group) {
      if (room.members) {
        setParticipants(room.members);
      }
      loadRoomParticipants(room.id);
    } else {
      setParticipants([]);
    }

    if (socketRef.current?.connected) {
      socketRef.current.emit("join_room", { room_id: room.id });
    }

    try {
      const res = await chatApi.get(`/rooms/${room.id}/messages`);
      setMessages(
        (res.data.messages || []).map((m) => ({
          id: m.id,
          user: m.sender_username,
          text: m.content,
          createdAt: m.created_at,
          sender: String(m.sender_id) === String(userId) ? "me" : "other",
        }))
      );
    } catch (err) {
      console.error("Erro ao buscar histórico:", err);
    }
  }

  async function selectPrivateChat(targetUser) {
    try {
      const res = await chatApi.post("/rooms", {
        is_group: false,
        target_user_id: targetUser.id,
        target_username: targetUser.username,
      });
      await openRoom(res.data.room, targetUser.username, targetUser);
    } catch (err) {
      console.error("Erro ao abrir conversa privada:", err);
    }
  }

  async function selectGroup(group) {
    await openRoom(group, group.name);
  }

  function sendMessage() {
    if (!message.trim() || !selectedRoom || !socketRef.current) return;

    if (selectedRoom.is_group) {
      socketRef.current.emit("send_message", {
        room_id: selectedRoom.id,
        content: message.trim(),
      });
    } else if (selectedTarget) {
      socketRef.current.emit("send_private_message", {
        target_user_id: selectedTarget.id,
        target_username: selectedTarget.username,
        content: message.trim(),
      });
    }

    setMessage("");
  }

  function toggleGroupMember(id) {
    const strId = String(id);
    setSelectedGroupMembers((prev) =>
      prev.includes(strId)
        ? prev.filter((item) => item !== strId)
        : [...prev, strId]
    );
  }

  async function createGroup() {
    if (!newGroup.trim()) return;

    const members = conversations
      .filter((u) => selectedGroupMembers.includes(String(u.id)))
      .map((u) => ({ user_id: u.id, username: u.username }));

    try {
      const res = await chatApi.post("/rooms", {
        name: newGroup.trim(),
        is_group: true,
        members,
      });
      setNewGroup("");
      setSelectedGroupMembers([]);
      await loadChatLists();
      if (res.data.room) {
        setParticipants(res.data.room.members || []);
        await openRoom(res.data.room, res.data.room.name);
      }
    } catch (err) {
      console.error("Erro ao criar grupo:", err);
    }
  }

  return (
    <div className="chat-container">
      <aside className="sidebar">
        <h2>Conversas</h2>

        <input
          type="text"
          placeholder="Nome do grupo"
          value={newGroup}
          onChange={(e) => setNewGroup(e.target.value)}
        />

        {conversations.length > 0 && (
          <div className="member-picker">
            <div className="member-picker-title">Participantes do grupo:</div>
            {conversations.map((chatUser) => (
              <label key={chatUser.id} className="member-option">
                <input
                  type="checkbox"
                  checked={selectedGroupMembers.includes(String(chatUser.id))}
                  onChange={() => toggleGroupMember(chatUser.id)}
                />
                <span>{chatUser.username}</span>
              </label>
            ))}
          </div>
        )}

        <button className="group-button" onClick={createGroup}>
          Criar Grupo
        </button>

        <h3>Privadas</h3>

        <ul>
          {conversations.map((chatUser) => (
            <li
              key={chatUser.id}
              onClick={() => selectPrivateChat(chatUser)}
              className={selectedChat === chatUser.username ? "active-chat" : ""}
            >
              {chatUser.username}
            </li>
          ))}
        </ul>

        <h3>Grupos</h3>

        <ul>
          {groups.map((group) => (
            <li
              key={group.id}
              onClick={() => selectGroup(group)}
              className={selectedRoom?.id === group.id ? "active-chat" : ""}
            >
              {group.name}
            </li>
          ))}
        </ul>
      </aside>

      <main className="chat-main">
        <div className="chat-header">
          <h2>{selectedChat || `Olá, ${username}`}</h2>
          {selectedRoom?.is_group && participants.length > 0 && (
            <small style={{ opacity: 0.75 }}>
              Participantes ({participants.length}):{" "}
              {participants.map((p) => p.username).join(", ")}
            </small>
          )}
        </div>

        <div className="messages">
          {messages.map((msg) => (
            <div key={msg.id} className={`message ${msg.sender}`}>
              <strong>{msg.user}</strong>
              {msg.createdAt && (
                <small style={{ opacity: 0.75, marginLeft: "8px", fontSize: "0.75em" }}>
                  {formatDateTime(msg.createdAt)}
                </small>
              )}

              <br />

              {msg.text}
            </div>
          ))}
        </div>

        <div className="message-input">
          <input
            type="text"
            placeholder="Digite sua mensagem..."
            value={message}
            onChange={(e) => setMessage(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && sendMessage()}
          />

          <button onClick={sendMessage}>Enviar</button>
        </div>
      </main>
    </div>
  );
}

export default Chat;
