# Run the local site using deployed PostgreSQL

Start Docker Desktop, then run the public application from the repository root.

```powershell
.\start.ps1
```

The launcher builds and starts the API and UI, reads POSTGRES_URL from the root
.env, and checks the site and database before printing the address. Open
[the listings](http://localhost:3000/sheriff-sales). Run the same script again
after code or credential changes. Docker Compose reuses unchanged services.

Only the web service listens on localhost. It proxies API requests, including
[the database health check](http://localhost:3000/api/v1/health). The API uses
read-only PostgreSQL sessions and enables published experimental estimates.

To stop the local services from the repository root:

```powershell
docker compose --env-file .env -f deploy/public-platform/compose.local.yaml stop
```
