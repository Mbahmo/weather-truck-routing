import { useMemo, useState } from "react";
import PlanForm from "./PlanForm.jsx";
import RouteList from "./RouteList.jsx";
import CheckpointTable from "./CheckpointTable.jsx";
import MapView from "./MapView.jsx";
import TimeSlider from "./TimeSlider.jsx";

export default function App() {
  const [plan, setPlan] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [selectedId, setSelectedId] = useState(null);
  const [hour, setHour] = useState(0);
  const [focus, setFocus] = useState(null);

  async function submit(params) {
    setLoading(true);
    setError("");
    try {
      const resp = await fetch("/api/plan", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(params),
      });
      const data = await resp.json().catch(() => ({ error: `Server error (${resp.status}).` }));
      if (!resp.ok) throw new Error(data.error || `Server error (${resp.status}).`);
      setPlan(data);
      setSelectedId(data.recommendation.route_id);
      setHour(0);
      setFocus(null);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }

  const selected = useMemo(() => plan?.routes.find((r) => r.id === selectedId), [plan, selectedId]);

  return (
    <div className="app">
      <aside className="sidebar">
        <h1>Weather-Aware Truck Routing</h1>
        <PlanForm onSubmit={submit} loading={loading} />
        {error && <p className="error">{error}</p>}
        {plan && (
          <>
            <RouteList plan={plan} selectedId={selectedId} onSelect={setSelectedId} />
            {selected && <CheckpointTable route={selected} onFocus={setFocus} />}
          </>
        )}
      </aside>
      <main className="map-area">
        <MapView plan={plan} selectedId={selectedId} onSelect={setSelectedId} hour={hour} focus={focus} />
        {plan && <TimeSlider heatmap={plan.heatmap} hour={hour} onChange={setHour} route={selected} />}
        <Legend />
      </main>
    </div>
  );
}

function Legend() {
  return (
    <div className="legend">
      {["Low", "Moderate", "High", "Severe", "No Travel"].map((name, i) => (
        <span key={name}>
          <i className={`dot level-${i}`} /> {name}
        </span>
      ))}
    </div>
  );
}
