import { useState } from "react";

// datetime-local wants "YYYY-MM-DDTHH:mm" in local time.
function nextHourLocal() {
  const d = new Date();
  d.setHours(d.getHours() + 1, 0, 0, 0);
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}

export default function PlanForm({ onSubmit, loading }) {
  const [form, setForm] = useState({
    origin: "Denver, CO",
    destination: "Salt Lake City, UT",
    departure: nextHourLocal(),
    load_lb: 35000,
    interval_miles: 25,
  });
  const set = (key) => (e) => setForm({ ...form, [key]: e.target.value });

  function submit(e) {
    e.preventDefault();
    onSubmit({
      ...form,
      departure: new Date(form.departure).toISOString(),
      load_lb: Number(form.load_lb),
      interval_miles: Number(form.interval_miles),
    });
  }

  return (
    <form className="plan-form" onSubmit={submit}>
      <label>
        Origin
        <input required maxLength={200} value={form.origin} onChange={set("origin")} />
      </label>
      <label>
        Destination
        <input required maxLength={200} value={form.destination} onChange={set("destination")} />
      </label>
      <label>
        Departure
        <input required type="datetime-local" value={form.departure} onChange={set("departure")} />
      </label>
      <div className="row">
        <label>
          Load (lb)
          <input required type="number" min={0} max={120000} step={500} value={form.load_lb} onChange={set("load_lb")} />
        </label>
        <label>
          Weather every
          <select value={form.interval_miles} onChange={set("interval_miles")}>
            <option value={10}>10 mi</option>
            <option value={25}>25 mi</option>
            <option value={50}>50 mi</option>
          </select>
        </label>
      </div>
      <button type="submit" disabled={loading}>
        {loading ? "Planning routes…" : "Plan routes"}
      </button>
    </form>
  );
}
