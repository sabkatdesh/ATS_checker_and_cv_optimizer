#!/usr/bin/env bash
# Checks a built server image: scripts/check_image.sh <image>
set -euo pipefail
image=$1
root=$(cd "$(dirname "$0")/.." && pwd)

fail() { echo "FAIL: $*" >&2; exit 1; }

echo "refuses to boot with no settings"
# These two are given because they are refused on their own, before the list of missing settings.
if out=$(docker run --rm -e ENV=prod -e API__CORS_ORIGINS=https://app.example.com \
  -e REDIS__URL=redis://127.0.0.1:6379/0 "$image" 2>&1); then
  fail "it started"
fi
grep -q "DB__DSN" <<<"$out" || fail "the missing setting is not named"

echo "boots with made-up staging settings"
cid=$(docker run -d -p 18000:8000 \
  -e ENV=staging \
  -e "DB__DSN=postgresql://app_backend.x:x@127.0.0.1:5432/postgres?sslmode=require" \
  -e AUTH__SUPABASE_URL=https://example.supabase.co -e SUPABASE_SECRET_KEY=not-a-key \
  -e API__CORS_ORIGINS=https://app.example.com -e API__CLIENT_IP_HEADER=X-Real-IP \
  -e BONUS__HASH_PEPPER=not-a-secret-pepper-for-the-image-check \
  -e QUEUE__SSE_CAP_S=840 -e REDIS__URL=redis://127.0.0.1:6379/0 \
  -e LLM__DEFAULT_PROVIDER=fake "$image")
trap 'docker rm -f "$cid" >/dev/null' EXIT
for _ in $(seq 30); do curl -fs http://127.0.0.1:18000/health && break; sleep 1; done
curl -fs http://127.0.0.1:18000/health >/dev/null || { docker logs "$cid"; fail "/health"; }

echo "renders a Latin and a Bangla CV"
docker run --rm -v "$root/scripts/image_render_smoke.py:/smoke.py:ro" \
  -v "$root/tests/fixtures/cv_view:/fixtures:ro" "$image" python /smoke.py /fixtures

echo "carries nothing it should not and runs as a plain user"
docker run --rm "$image" sh -c '
  for p in tests .env .git .local-docs frontend; do [ ! -e "/srv/$p" ] || exit 1; done
  [ "$(id -u)" = 10001 ]' || fail "extra files or wrong user"

size=$(docker image inspect "$image" --format '{{.Size}}')
echo "size: $((size / 1000000)) MB"
[ "$size" -lt 700000000 ] || fail "larger than 700 MB"
echo "image ok"
