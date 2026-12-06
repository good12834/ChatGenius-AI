
import axios from "axios"

const api = axios.create({
  baseURL:
    import.meta.env.VITE_API_URL ||
    "http://127.0.0.1:5000/api",

  headers: {
    "Content-Type": "application/json",
  },

  timeout: 30000,
})

// Automatically attach the JWT to protected requests.
api.interceptors.request.use((config) => {
  const token = localStorage.getItem("access_token")

  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }

  return config
})

export default api
