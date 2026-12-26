import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import App from "./App";
import { AuthProvider } from "./auth/AuthContext";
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
import "@security/styles/security.css";
import "@monitoring/styles/monitor.css";
import "@monitoring/styles/monitor-sources.css";
import "@monitoring/styles/monitor-jobs.css";
import "@monitoring/styles/monitor-quality.css";
import "@monitoring/styles/monitor-feed.css";
import "@monitoring/styles/monitor-heatmap.css";
import "@monitoring/styles/monitor-handover.css";
import "@monitoring/styles/monitor-system.css";
import "@monitoring/styles/monitor-notifications.css";
import "@monitoring/styles/monitoring-trust.css";

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <AuthProvider>
      <BrowserRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <App />
      </BrowserRouter>
    </AuthProvider>
  </React.StrictMode>,
);
