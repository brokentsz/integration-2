#!/usr/bin/env bash
# Acceptance tests T1-T12 and experiments R3.2-R3.5 for Practice 2.
# Usage: bash scripts/acceptance.sh   (from the repository root, stack running)
set -u
export MSYS_NO_PATHCONV=1   # Git Bash on Windows: do not rewrite /run/... paths
P="docker compose"
API=localhost:8000
ORDER='{"client_name":"John Smith","gr_liv_area":1800,"total_bsmt_sf":1000,"garage_area":500,"year_built":2005,"overall_qual":7,"ms_zoning":"RL"}'
hr(){ echo; echo "===== $*"; }
code(){ curl -s -o /dev/null -w '%{http_code}' "$@"; }

hr "T1 docker compose config (secrets / forecast ports)"
$P config | grep -A6 '^secrets:'
echo "db_password value present in config? -> $($P config | grep -c "$(cat secrets/db_password)")"
echo "forecast-api ports section: $($P config --format json | python -c 'import json,sys; print(json.load(sys.stdin)["services"]["forecast-api"].get("ports"))')"

hr "T2 env of orders-api contains no secret values"
$P exec -T orders-api env | sort | grep -v -E '^(PATH|HOME|HOSTNAME|LANG|GPG_KEY|PYTHON)' 
echo "matches db_password: $($P exec -T orders-api env | grep -c "$(cat secrets/db_password)"), matches jwt key: $($P exec -T orders-api env | grep -c "$(cat secrets/jwt_secret_key)")"
echo "secret files inside container:"; $P exec -T orders-api ls -l /run/secrets/

hr "T4 forecast-api not published"
curl -s -m 3 http://localhost:8001/health; echo " exit=$?"

hr "T5 register"
U="user$RANDOM"
curl -s -w ' [%{http_code}]\n' -X POST $API/auth/register -H 'Content-Type: application/json' -d "{\"username\":\"$U\",\"password\":\"S3cret-pass\"}"
echo "duplicate -> $(code -X POST $API/auth/register -H 'Content-Type: application/json' -d "{\"username\":\"$U\",\"password\":\"S3cret-pass\"}")"
echo "short password -> $(code -X POST $API/auth/register -H 'Content-Type: application/json' -d '{"username":"bob","password":"short"}')"
echo "privilege field is_active=false -> $(code -X POST $API/auth/register -H 'Content-Type: application/json' -d '{"username":"eve123","password":"S3cret-pass","is_active":false}')"

hr "T6 login valid / wrong password / unknown user"
TOKEN=$(curl -s -X POST $API/auth/login -d "username=$U&password=S3cret-pass" | python -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')
echo "token: ${TOKEN:0:40}..."
echo "payload: $(echo "$TOKEN" | cut -d. -f2 | tr '_-' '/+' | base64 -d 2>/dev/null)"
curl -s -w ' [%{http_code}]\n' -X POST $API/auth/login -d "username=$U&password=wrong-pass"
curl -s -w ' [%{http_code}]\n' -X POST $API/auth/login -d "username=nobody_here&password=wrong-pass"
curl -s -w ' [%{http_code}]\n' $API/auth/me -H "Authorization: Bearer $TOKEN"

hr "T7 GET /orders without token"
curl -s -i $API/orders | grep -E 'HTTP/|www-authenticate|detail'

hr "T8 POST /orders with token"
R=$(curl -s -w ' [%{http_code}]' -X POST $API/orders -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' -d "$ORDER"); echo "$R"
OID=$(echo "$R" | python -c 'import json,sys; print(json.loads(sys.stdin.read().rsplit(" [",1)[0])["id"])')

hr "T9 PATCH property params"
curl -s -w ' [%{http_code}]\n' -X PATCH $API/orders/$OID -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' -d '{"gr_liv_area":2500,"overall_qual":9}'

hr "T10 DELETE"
echo "DELETE -> $(code -X DELETE $API/orders/$OID -H "Authorization: Bearer $TOKEN")"
echo "GET after delete -> $(code $API/orders/$OID -H "Authorization: Bearer $TOKEN")"
echo "health anonymous -> $(code $API/health)"
echo "tampered token -> $(code $API/auth/me -H "Authorization: Bearer ${TOKEN%?}x")"
NONE=$(printf '{"alg":"none","typ":"JWT"}' | base64 | tr -d '=\n' | tr '/+' '_-').$(echo "$TOKEN" | cut -d. -f2).
echo "alg:none token -> $(code $API/auth/me -H "Authorization: Bearer $NONE")"

hr "T11 / R3.2 rotate jwt_secret_key"
echo "before rotation /auth/me -> $(code $API/auth/me -H "Authorization: Bearer $TOKEN")"
cp secrets/jwt_secret_key /tmp/jwt_backup
openssl rand -base64 48 | tr -d '\r\n' > secrets/jwt_secret_key     # in-place write (same inode)
$P restart orders-api >/dev/null 2>&1; sleep 6
echo "after rotation, old token /auth/me -> $(code $API/auth/me -H "Authorization: Bearer $TOKEN")"
NEW=$(curl -s -X POST $API/auth/login -d "username=$U&password=S3cret-pass" | python -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')
echo "after rotation, new token /auth/me -> $(code $API/auth/me -H "Authorization: Bearer $NEW")"
TOKEN=$NEW

hr "T12 / R3.5 forecast-api stopped"
$P stop forecast-api >/dev/null 2>&1
curl -s -w ' [%{http_code} %{time_total}s]\n' -X POST $API/orders -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' -d "$ORDER"
$P start forecast-api >/dev/null 2>&1
