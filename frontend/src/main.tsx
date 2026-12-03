import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import App from "./App";
import "./styles/tokens.css";
import "./styles/app.css";
import "./styles/components.css";
import "./styles/dashboard.css";
import "./styles/incidents.css";
import "./styles/incident-detail.css";
import "./styles/evidence.css";
import "./styles/sources.css";
import "./styles/rules.css";
import "./styles/reports.css";
import "./styles/settings.css";
import "./styles/security.css";
import "./styles/monitor.css";
import "./styles/monitor-sources.css";
import "./styles/monitor-jobs.css";
import "./styles/monitor-quality.css";
import "./styles/monitor-feed.css";
import "./styles/monitor-heatmap.css";
import "./styles/monitor-handover.css";
import "./styles/monitor-system.css";
import "./styles/monitor-notifications.css";
import "./styles/monitoring-trust.css";

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <BrowserRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <App />
    </BrowserRouter>
  </React.StrictMode>,
);
