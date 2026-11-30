import { io } from "socket.io-client";

export function createChatSocket(token) {
  const url = import.meta.env.VITE_SOCKET_URL || window.location.origin;
  return io(url, {
    transports: ["websocket"],
    auth: { token },
  });
}
