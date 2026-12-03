# CyberSoul AlertEye

AlertEye is organized into three top-level areas:

| Folder | Contents |
| --- | --- |
| `frontend/` | React application shell, shared UI components, and shared mock data. |
| `security/` | Security/authentication service code and the Security module UI. |
| `monitoring/` | Monitoring pages, shared monitoring guardrail components, and their styles. |

The frontend shell loads the Security and Monitoring modules through the
`@security` and `@monitoring` aliases configured in Vite and TypeScript. Shared
frontend code is available to both modules through `@frontend`.

## Run the frontend

```powershell
cd frontend
npm install
npm run dev
```

## Build the frontend

```powershell
cd frontend
npm run build
```

## Security service

Security service dependencies and authentication code are under `security/`.
See [security/README-01-jwt-auth.md](security/README-01-jwt-auth.md) for the
authentication module notes.
