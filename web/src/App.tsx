import Dashboard from "./components/Dashboard"
import FollowDashboard from "./components/FollowDashboard"

function App() {
  const params = new URLSearchParams(window.location.search)
  const view = params.get("view")
  const isFollowView = view === "follow" || window.location.pathname.includes("follow")

  return (
    <div className="dark">
      {isFollowView ? <FollowDashboard /> : <Dashboard />}
    </div>
  )
}

export default App
