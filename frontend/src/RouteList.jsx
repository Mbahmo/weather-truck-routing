import { LEVELS, LEVEL_COLORS, dateTime, duration, miles } from "./format.js";

export default function RouteList({ plan, selectedId, onSelect }) {
  // Keep A/B/C order so cards don't jump around; the recommended one is badged.
  const routes = [...plan.routes].sort((a, b) => a.id - b.id);
  return (
    <section>
      <p className="trip">
        {plan.origin.name} → {plan.destination.name}
      </p>
      <p className="recommendation">
        <strong>Recommended: {plan.routes[0].label}.</strong> {plan.recommendation.reason}
      </p>
      {routes.map((r) => (
        <RouteCard key={r.id} route={r} selected={r.id === selectedId} onClick={() => onSelect(r.id)} />
      ))}
    </section>
  );
}

function RouteCard({ route, selected, onClick }) {
  const byLevel = route.summary.miles_by_level;
  return (
    <button type="button" className={`route-card${selected ? " selected" : ""}`} onClick={onClick}>
      <div className="route-head">
        <strong>{route.label}</strong>
        {route.recommended && <span className="badge">Recommended</span>}
        <span className="rank">#{route.rank + 1}</span>
      </div>
      <div className="route-stats">
        <span>{miles(route.distance_mi)}</span>
        <span>{duration(route.duration_s)}</span>
        <span>Arrive {dateTime(route.arrival)}</span>
      </div>
      <div className="risk-bar" title="Miles by risk level">
        {LEVELS.map((name, i) =>
          byLevel[name] > 0 ? (
            <i key={name} style={{ flex: byLevel[name], background: LEVEL_COLORS[i] }} title={`${name}: ${byLevel[name]} mi`} />
          ) : null,
        )}
      </div>
      <div className="route-stats small">
        <span>Severe {byLevel.Severe} mi</span>
        <span>High {byLevel.High} mi</span>
        <span>Avg risk {route.summary.avg_risk.toFixed(2)}</span>
      </div>
      {byLevel["No Travel"] > 0 && <p className="warn">{byLevel["No Travel"]} mi rated No Travel for this load</p>}
    </button>
  );
}
