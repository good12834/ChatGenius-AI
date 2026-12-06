
import {
  createContext,
  useContext,
  useEffect,
  useState,
} from "react"

import api from "../services/api"

const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    const checkAuth = async () => {
      const token = localStorage.getItem("access_token")

      if (!token) {
        setLoading(false)
        return
      }

      try {
        const response = await api.get("/auth/me")
        setUser(response.data.user)
      } catch {
        localStorage.removeItem("access_token")
        setUser(null)
      } finally {
        setLoading(false)
      }
    }

    checkAuth()
  }, [])

  const register = async (formData) => {
    const response = await api.post(
      "/auth/register",
      formData
    )

    localStorage.setItem(
      "access_token",
      response.data.access_token
    )

    setUser(response.data.user)

    return response.data
  }

  const login = async (formData) => {
    const response = await api.post(
      "/auth/login",
      formData
    )

    localStorage.setItem(
      "access_token",
      response.data.access_token
    )

    setUser(response.data.user)

    return response.data
  }

  const logout = async () => {
    try {
      if (localStorage.getItem("access_token")) {
        await api.post("/auth/logout")
      }
    } catch {
      // Ignore 401 errors - token may already be invalid/revoked
      // The finally block will still clear the local state
    } finally {
      localStorage.removeItem("access_token")
      setUser(null)
    }
  }

  return (
    <AuthContext.Provider
      value={{
        user,
        loading,
        register,
        login,
        logout,
      }}
    >
      {children}
    </AuthContext.Provider>
  )
}

// eslint-disable-next-line react-refresh/only-export-components
export function useAuth() {
  const context = useContext(AuthContext)

  if (!context) {
    throw new Error(
      "useAuth must be used inside AuthProvider"
    )
  }

  return context
}
