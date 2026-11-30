import { useState } from "react";
import { useNavigate } from "react-router-dom";
import api from "../services/api";
import "../App.css";

function Login() {
  const navigate = useNavigate();

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [message, setMessage] = useState("");

  async function handleLogin() {
    try {
      const response = await api.post("/login", {
        email,
        password,
      });

      localStorage.setItem("token", response.data.token);

      localStorage.setItem("username", response.data.user.username);
      localStorage.setItem("userId", String(response.data.user.id));

      navigate("/dashboard");
    } catch (error) {
      setMessage("Credenciais inválidas");
    }
  }

  return (
    <div className="container">
      <h1>Login</h1>

      <div className="form-group">
        <input
          placeholder="Email"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
        />

        <input
          type="password"
          placeholder="Senha"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />

        <button onClick={handleLogin}>Entrar</button>

        <p>{message}</p>
      </div>
      <p>
        Não possui conta?
        <a href="/register"> Cadastre-se</a>
      </p>
    </div>
  );
}

export default Login;
