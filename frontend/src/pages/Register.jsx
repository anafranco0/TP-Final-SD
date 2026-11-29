import { useState } from "react";
import api from "../services/api";
import "../App.css";

function Register() {
  const [username, setUsername] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [message, setMessage] = useState("");

  async function handleRegister() {
    try {
      await api.post("/register", {
        username,
        email,
        password,
      });

      setMessage("Usuário cadastrado com sucesso!");
    } catch (error) {
      setMessage("Erro ao cadastrar usuário.");
    }
  }

  return (
    <div className="container">
      <h1>Cadastro</h1>

      <div className="form-group">
        <input
          placeholder="Usuário"
          value={username}
          onChange={(e) => setUsername(e.target.value)}
        />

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

        <button onClick={handleRegister}>Cadastrar</button>

        <p>{message}</p>
      </div>
      <p>
        Já possui conta?
        <a href="/"> Entrar</a>
      </p>
    </div>
  );
}

export default Register;
