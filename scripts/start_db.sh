set -euo pipefail
NAME=appapi_db
PORT=5434
VOL=appapi_pgdata
DB=veeam_portal_prod
USER=veeam_portal_prod
PASS=veeamProd951753

if ! docker ps -a --format '{{.Names}}' | grep -qx "$NAME"; then
  docker run -d --name "$NAME" \
    --restart unless-stopped \
    -e POSTGRES_DB="$DB" \
    -e POSTGRES_USER="$USER" \
    -e POSTGRES_PASSWORD="$PASS" \
    -p ${PORT}:5432 \
    -v ${VOL}:/var/lib/postgresql/data \
    postgres:15
else
  docker start "$NAME" >/dev/null || true
  docker update --restart unless-stopped "$NAME" >/dev/null
fi

for i in {1..30}; do
  if PGPASSWORD="$PASS" psql -h 127.0.0.1 -p "$PORT" -U "$USER" -d "$DB" -c 'SELECT 1;' >/dev/null 2>&1; then
    echo "✅ Postgres en $PORT listo."
    exit 0
  fi
  sleep 1
done
echo "❌ Postgres en $PORT no respondió a tiempo"; exit 1
