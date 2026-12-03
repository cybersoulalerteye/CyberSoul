# Monitoring module

The Monitoring module owns the operator-facing monitoring routes and their
shared status, metric, and trust components.

## Layout

- `src/pages/` — Dashboard, source health, jobs, quality, feed, heatmap,
  handover, system health, and notification monitoring pages.
- `src/components/` — reusable monitoring components such as status badges,
  metric definitions, and evidence-boundary notices.
- `src/styles/` — styles used by Monitoring routes.

The frontend shell in `../frontend/` registers these pages and supplies shared
UI primitives and mock records. Vite and TypeScript resolve those imports with
the `@monitoring` and `@frontend` aliases.

Monitoring screens use mock data labeled as prototype data. Operational copy
must distinguish review labels from model accuracy and recorded video
processing from live camera connectivity.
