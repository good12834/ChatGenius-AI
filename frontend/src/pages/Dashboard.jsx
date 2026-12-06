import { useNavigate } from "react-router-dom"

import { useAuth } from "../context/AuthContext"
import ChatDashboard from "./ChatDashboard"

export default function Dashboard  () {
  const { user, logout } = useAuth()
  const navigate = useNavigate()

  const handleLogout = async () => {
    await logout()
    navigate("/login", { replace: true })
  }

  return (
    <ChatDashboard
      user={user}
      onLogout={handleLogout}
    />
  )
}
