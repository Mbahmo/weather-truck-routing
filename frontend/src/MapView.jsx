import { useEffect, useRef, useState } from "react";
import maplibregl from "maplibre-gl";
import { LEVELS, LEVEL_COLORS, dateTime, duration } from "./format.js";

const STYLE = "https://tiles.openfreemap.org/styles/positron";
const EMPTY = { type: "FeatureCollection", features: [] };
const SELECTED = "#1d4ed8";
const OTHER = "#94a3b8";

const levelColor = (value) => ["match", value, 0, LEVEL_COLORS[0], 1, LEVEL_COLORS[1], 2, LEVEL_COLORS[2], 3, LEVEL_COLORS[3], LEVEL_COLORS[4]];
const isSelected = (id) => ["==", ["get", "routeId"], id ?? -1];

// Heatmap cells carry one risk property per forecast hour (h0..h48), so moving the slider is a
// single paint-property change evaluated on the GPU: no new data, no React re-render of the map.
function heatFeatures(heatmap) {
  const r = heatmap.cell_deg / 2;
  return {
    type: "FeatureCollection",
    features: heatmap.cells.map((c, i) => {
      const properties = { i };
      c.risk.forEach((level, h) => (properties[`h${h}`] = level));
      const ring = [[c.lon - r, c.lat - r], [c.lon + r, c.lat - r], [c.lon + r, c.lat + r], [c.lon - r, c.lat + r], [c.lon - r, c.lat - r]];
      return { type: "Feature", properties, geometry: { type: "Polygon", coordinates: [ring] } };
    }),
  };
}

function routeFeatures(routes) {
  return {
    type: "FeatureCollection",
    features: routes.map((r) => ({ type: "Feature", properties: { routeId: r.id }, geometry: { type: "LineString", coordinates: r.geometry } })),
  };
}

function checkpointFeatures(routes) {
  return {
    type: "FeatureCollection",
    features: routes.flatMap((r) =>
      r.checkpoints.map((cp, idx) => ({
        type: "Feature",
        properties: { routeId: r.id, idx, level: cp.level },
        geometry: { type: "Point", coordinates: [cp.lon, cp.lat] },
      })),
    ),
  };
}

function checkpointHtml(route, cp) {
  return `<div class="popup">
    <strong>${route.label} · mile ${Math.round(cp.mile)}</strong>
    <div>ETA ${dateTime(cp.eta)}</div>
    <div>Wind ${Math.round(cp.wind_mph)} mph (gusts ${Math.round(cp.gust_mph)})</div>
    <div>Rain ${cp.rain_in_hr.toFixed(2)} in/hr · Snow ${cp.snow_in_hr.toFixed(1)} in/hr</div>
    <div><span class="pill level-${cp.level}">${cp.level_name}</span></div>
    ${cp.reasons.map((r) => `<div class="reason">${r}</div>`).join("")}
  </div>`;
}

// Truck position at time t, interpolated between checkpoint ETAs.
function truckPosition(route, t) {
  const cps = route.checkpoints;
  const times = cps.map((cp) => new Date(cp.eta).getTime());
  if (t <= times[0]) return [cps[0].lon, cps[0].lat];
  const i = times.findIndex((x) => x > t);
  if (i === -1) return [cps.at(-1).lon, cps.at(-1).lat];
  const f = (t - times[i - 1]) / (times[i] - times[i - 1]);
  return [cps[i - 1].lon + f * (cps[i].lon - cps[i - 1].lon), cps[i - 1].lat + f * (cps[i].lat - cps[i - 1].lat)];
}

export default function MapView({ plan, selectedId, onSelect, hour, focus }) {
  const container = useRef(null);
  const mapRef = useRef(null);
  const planRef = useRef(plan);
  const onSelectRef = useRef(onSelect);
  const labels = useRef([]);
  const truck = useRef(null);
  const popup = useRef(null);
  const [ready, setReady] = useState(false);
  const [hoverCell, setHoverCell] = useState(null);
  planRef.current = plan;
  onSelectRef.current = onSelect;

  useEffect(() => {
    const map = new maplibregl.Map({ container: container.current, style: STYLE, center: [-98, 39], zoom: 3.5 });
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
    popup.current = new maplibregl.Popup({ maxWidth: "280px" });
    map.on("load", () => {
      const firstLabel = map.getStyle().layers.find((l) => l.type === "symbol")?.id;
      map.addSource("heat", { type: "geojson", data: EMPTY });
      map.addLayer({ id: "heat", type: "fill", source: "heat", paint: { "fill-antialias": false } }, firstLabel);
      map.addSource("routes", { type: "geojson", data: EMPTY });
      map.addLayer({
        id: "routes-casing", type: "line", source: "routes",
        layout: { "line-join": "round", "line-cap": "round" },
        paint: { "line-color": "#fff", "line-width": 8 },
      });
      map.addLayer({ id: "routes", type: "line", source: "routes", layout: { "line-join": "round", "line-cap": "round" } });
      map.addSource("checkpoints", { type: "geojson", data: EMPTY });
      map.addLayer({
        id: "checkpoints", type: "circle", source: "checkpoints",
        paint: { "circle-color": levelColor(["get", "level"]), "circle-stroke-color": "#fff", "circle-stroke-width": 1.5 },
      });

      map.on("click", "routes", (e) => onSelectRef.current(e.features[0].properties.routeId));
      map.on("click", "checkpoints", (e) => {
        const { routeId, idx } = e.features[0].properties;
        const route = planRef.current.routes.find((r) => r.id === routeId);
        onSelectRef.current(routeId);
        popup.current.setLngLat(e.lngLat).setHTML(checkpointHtml(route, route.checkpoints[idx])).addTo(map);
      });
      for (const layer of ["routes", "checkpoints"]) {
        map.on("mouseenter", layer, () => (map.getCanvas().style.cursor = "pointer"));
        map.on("mouseleave", layer, () => (map.getCanvas().style.cursor = ""));
      }
      map.on("mousemove", "heat", (e) => setHoverCell(e.features[0].properties.i));
      map.on("mouseleave", "heat", () => setHoverCell(null));
      setReady(true);
    });
    mapRef.current = map;
    return () => map.remove();
  }, []);

  // New plan: replace data, labels, and zoom to the trip.
  useEffect(() => {
    const map = mapRef.current;
    if (!ready) return;
    popup.current.remove();
    labels.current.forEach((m) => m.remove());
    labels.current = [];
    map.getSource("heat").setData(plan ? heatFeatures(plan.heatmap) : EMPTY);
    map.getSource("routes").setData(plan ? routeFeatures(plan.routes) : EMPTY);
    map.getSource("checkpoints").setData(plan ? checkpointFeatures(plan.routes) : EMPTY);
    if (!plan) return;

    const bounds = new maplibregl.LngLatBounds();
    plan.routes.forEach((r) => r.geometry.forEach((c) => bounds.extend(c)));
    map.fitBounds(bounds, { padding: { top: 60, bottom: 160, left: 60, right: 60 }, duration: 800 });

    for (const r of plan.routes) {
      // Stagger labels along each route so they don't stack where routes overlap.
      const at = r.geometry[Math.floor(r.geometry.length * (0.3 + 0.2 * r.id))];
      const el = document.createElement("button");
      el.className = "route-label";
      el.dataset.routeId = r.id;
      const sev = r.summary.miles_by_level.Severe + r.summary.miles_by_level["No Travel"];
      el.innerHTML = `<b>${r.label}${r.recommended ? " ★" : ""}</b> ${duration(r.duration_s)} · ${Math.round(sev)} severe mi`;
      el.onclick = (e) => {
        e.stopPropagation();
        onSelectRef.current(r.id);
      };
      labels.current.push(new maplibregl.Marker({ element: el }).setLngLat(at).addTo(map));
    }
  }, [ready, plan]);

  // Selection: restyle only.
  useEffect(() => {
    const map = mapRef.current;
    if (!ready) return;
    const sel = isSelected(selectedId);
    map.setPaintProperty("routes", "line-color", ["case", sel, SELECTED, OTHER]);
    map.setPaintProperty("routes", "line-width", ["case", sel, 5, 3]);
    map.setLayoutProperty("routes", "line-sort-key", ["case", sel, 1, 0]);
    map.setLayoutProperty("routes-casing", "line-sort-key", ["case", sel, 1, 0]);
    map.setPaintProperty("checkpoints", "circle-radius", ["case", sel, 6, 3.5]);
    map.setPaintProperty("checkpoints", "circle-opacity", ["case", sel, 1, 0.6]);
    map.setPaintProperty("checkpoints", "circle-stroke-opacity", ["case", sel, 1, 0.6]);
    map.setLayoutProperty("checkpoints", "circle-sort-key", ["case", sel, 1, 0]);
    labels.current.forEach((m) => m.getElement().classList.toggle("selected", Number(m.getElement().dataset.routeId) === selectedId));
  }, [ready, selectedId, plan]);

  // Slider: one paint update for the heatmap.
  useEffect(() => {
    if (!ready) return;
    const level = ["get", `h${hour}`];
    mapRef.current.setPaintProperty("heat", "fill-color", levelColor(level));
    mapRef.current.setPaintProperty("heat", "fill-opacity", ["match", level, 0, 0.08, 0.45]);
  }, [ready, hour]);

  // Truck marker for the selected route at slider time.
  useEffect(() => {
    const route = plan?.routes.find((r) => r.id === selectedId);
    if (!ready || !route) {
      truck.current?.remove();
      truck.current = null;
      return;
    }
    const t = new Date(plan.heatmap.start).getTime() + hour * 3600_000;
    if (!truck.current) {
      const el = document.createElement("div");
      el.className = "truck-marker";
      el.textContent = "🚚";
      truck.current = new maplibregl.Marker({ element: el }).setLngLat([0, 0]).addTo(mapRef.current);
    }
    truck.current.setLngLat(truckPosition(route, t));
  }, [ready, plan, selectedId, hour]);

  // Checkpoint table click: fly there and open its popup.
  useEffect(() => {
    if (!ready || !focus) return;
    const route = plan.routes.find((r) => r.id === focus.routeId);
    mapRef.current.flyTo({ center: [focus.lon, focus.lat], zoom: Math.max(mapRef.current.getZoom(), 8) });
    popup.current.setLngLat([focus.lon, focus.lat]).setHTML(checkpointHtml(route, focus)).addTo(mapRef.current);
  }, [ready, focus, plan]);

  const cell = plan && hoverCell != null ? plan.heatmap.cells[hoverCell] : null;
  return (
    <>
      <div ref={container} className="map" />
      {cell && (
        <div className="hover-info">
          Corridor weather +{hour}h: wind {cell.wind[hour]} mph · rain {cell.rain[hour]} in/hr · snow {cell.snow[hour]} in/hr ·{" "}
          <b style={{ color: LEVEL_COLORS[cell.risk[hour]] }}>{LEVELS[cell.risk[hour]]}</b>
        </div>
      )}
    </>
  );
}
