import { dateTime } from "./format.js";

// Where the selected route's truck is at slider time, from checkpoint ETAs.
function truckStatus(route, time) {
  const cps = route.checkpoints;
  const t = time.getTime();
  if (t < new Date(cps[0].eta).getTime()) return `${route.label}: not departed yet`;
  if (t >= new Date(cps.at(-1).eta).getTime()) return `${route.label}: arrived`;
  const next = cps.findIndex((cp) => new Date(cp.eta).getTime() > t);
  const cp = cps[next - 1];
  return `${route.label}: past mile ${Math.round(cp.mile)}, conditions there: ${cp.level_name}`;
}

export default function TimeSlider({ heatmap, hour, onChange, route }) {
  const time = new Date(new Date(heatmap.start).getTime() + hour * 3600_000);
  return (
    <div className="slider">
      <div className="slider-head">
        <strong>Forecast +{hour}h</strong> <span>{dateTime(time)}</span>
        {route && <span className="truck">{truckStatus(route, time)}</span>}
      </div>
      <input
        type="range"
        min={0}
        max={heatmap.hours - 1}
        value={hour}
        onChange={(e) => onChange(Number(e.target.value))}
        aria-label="Forecast hour"
      />
      <div className="slider-scale">
        <span>Departure</span>
        <span>+24h</span>
        <span>+48h</span>
      </div>
    </div>
  );
}
