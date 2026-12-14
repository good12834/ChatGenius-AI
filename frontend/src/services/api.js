
import axios from "axios"

const rawBaseUrl =
  import.meta.env.VITE_API_URL || "http://127.0.0.1:5000/api"

// Defensive: a stray leading/trailing space or slash in VITE_API_URL would
// otherwise produce malformed paths such as "//chat/regenerate".
const baseURL = rawBaseUrl.trim().replace(/\/+$/, "")

const api = axios.create({
  baseURL,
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
