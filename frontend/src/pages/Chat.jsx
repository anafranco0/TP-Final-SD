import { useState, useEffect } from "react";
import socket from "../services/socket";

function Chat() {
  const username = localStorage.getItem("username") || "Usuário";

  const [message, setMessage] = useState("");

  const [messages, setMessages] = useState([
    {
      id: 1,
      user: "João",
      text: "Olá!",
      sender: "other",
    },
    {
      id: 2,
      user: username,
      text: "Tudo bem?",
      sender: "me",
    },
  ]);

  const [selectedChat, setSelectedChat] = useState("João");

  const [newGroup, setNewGroup] = useState("");

  const [groups, setGroups] = useState(["Grupo Sistemas", "Grupo Projeto"]);

  const conversations = ["João", "Maria"];

  useEffect(() => {
    socket.on("receive_message", (data) => {
      setMessages((prev) => [...prev, data]);
    });

    return () => {
      socket.off("receive_message");
    };
  }, []);

  function sendMessage() {
    if (!message.trim()) return;

    socket.emit("send_message", {
      id: Date.now(),
      user: username,
      text: message,
      sender: "me",
    });

    setMessage("");
  }

  function createGroup() {
    if (!newGroup.trim()) return;

    setGroups([...groups, newGroup]);

    setNewGroup("");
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

        <button className="group-button" onClick={createGroup}>
          Criar Grupo
        </button>

        <h3>Privadas</h3>

        <ul>
          {conversations.map((chat) => (
            <li
              key={chat}
              onClick={() => setSelectedChat(chat)}
              className={selectedChat === chat ? "active-chat" : ""}
            >
              {chat}
            </li>
          ))}
        </ul>

        <h3>Grupos</h3>

        <ul>
          {groups.map((group) => (
            <li
              key={group}
              onClick={() => setSelectedChat(group)}
              className={selectedChat === group ? "active-chat" : ""}
            >
              {group}
            </li>
          ))}
        </ul>
      </aside>

      <main className="chat-main">
        <div className="chat-header">
          <h2>{selectedChat}</h2>
        </div>

        <div className="messages">
          {messages.map((msg) => (
            <div key={msg.id} className={`message ${msg.sender}`}>
              <strong>{msg.user}</strong>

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
