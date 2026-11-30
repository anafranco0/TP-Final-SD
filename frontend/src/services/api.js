import axios from "axios";

function attachAuthToken(instance) {
  instance.interceptors.request.use((config) => {
    const token = localStorage.getItem("token");
    if (token) {
      config.headers.Authorization = `Bearer ${token}`;
    }
    return config;
  });
  return instance;
}

export const authApi = attachAuthToken(
  axios.create({
    baseURL: import.meta.env.VITE_AUTH_API_URL || "/api/auth",
  })
);

export const chatApi = attachAuthToken(
  axios.create({
    baseURL: import.meta.env.VITE_CHAT_API_URL || "/api/chat",
  })
);

export default authApi;
