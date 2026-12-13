# Frontend (HTML · CSS · JS)

No build step. Two ways to run:

- **With the backend** (simplest): `make dev` → http://localhost:8000
- **Standalone** (team workflow): `make backend` in one tab, `make frontend` in another → http://localhost:5173

| File | Purpose |
|---|---|
| `index.html` | Page structure |
| `assets/css/styles.css` | Styles |
| `assets/js/config.js` | API address per environment |
| `assets/js/api.js` | `fetch` wrapper + formatting helpers |
| `assets/js/app.js` | Assistant, invoice audit, evaluation report, tickets |
