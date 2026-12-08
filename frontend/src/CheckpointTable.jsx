import { dateTime } from "./format.js";

export default function CheckpointTable({ route, onFocus }) {
  return (
    <details className="checkpoints" open>
      <summary>
        {route.label} checkpoints ({route.checkpoints.length})
      </summary>
      <table>
        <thead>
          <tr>
            <th>Mile</th>
            <th>ETA</th>
            <th>Wind</th>
            <th>Rain</th>
            <th>Snow</th>
            <th>Risk</th>
          </tr>
        </thead>
        <tbody>
          {route.checkpoints.map((cp) => (
            <tr key={cp.mile} onClick={() => onFocus({ ...cp, routeId: route.id })} title={cp.reasons.join("\n")}>
              <td>{Math.round(cp.mile)}</td>
              <td>{dateTime(cp.eta)}</td>
              <td>{Math.round(cp.wind_mph)}</td>
              <td>{cp.rain_in_hr.toFixed(2)}</td>
              <td>{cp.snow_in_hr.toFixed(1)}</td>
              <td>
                <span className={`pill level-${cp.level}`}>{cp.level_name}</span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="hint">Wind mph, rain/snow in/hr at the truck's ETA. Click a row to show it on the map.</p>
    </details>
  );
}
