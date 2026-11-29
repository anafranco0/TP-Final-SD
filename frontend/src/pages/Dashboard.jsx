import { useNavigate } from "react-router-dom";

function Dashboard() {
  const navigate = useNavigate();

  const token = localStorage.getItem("token");

  function openChat() {
    navigate("/chat");
  }

  return (
    <div className="container">
      <h1>Dashboard</h1>

      <p>Usuário autenticado!</p>

      <button onClick={openChat}>Abrir Chat</button>

      <br />
      <br />

      <textarea value={token} readOnly rows={8} cols={50} />
    </div>
  );
}

export default Dashboard;
