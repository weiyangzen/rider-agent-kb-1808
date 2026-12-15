#!/usr/bin/env bash
set -euo pipefail

BASE_URL="${1:-http://127.0.0.1:28080}"

echo "[1/5] Checking /healthz and /openapi.json on ${BASE_URL}..."
curl -fsS "${BASE_URL}/healthz" | grep -q '"status":"ok"'
curl -fsS "${BASE_URL}/openapi.json" | grep -q '/api/v1/agent/sessions'

echo "[2/5] Running AC 1 colloquial 7-slot enrollment flow..."
SID=$(curl -fsS -X POST "${BASE_URL}/api/v1/agent/sessions" \
  -H "Content-Type: application/json" \
  -d '{"source_channel":"boss_zhipin","city":"shanghai"}' \
  | python3 -c "import json,sys; print(json.load(sys.stdin)['session_id'])")

curl -fsS -X POST "${BASE_URL}/api/v1/agent/sessions/${SID}/messages" \
  -H "Content-Type: application/json" \
  -d '{"text":"我叫陈志强，电话 13812345678，1996年05月出生"}' >/dev/null

curl -fsS -X POST "${BASE_URL}/api/v1/agent/sessions/${SID}/messages" \
  -H "Content-Type: application/json" \
  -d '{"text":"我想在上海浦东新区做全职专送"}' >/dev/null

R7=$(curl -fsS -X POST "${BASE_URL}/api/v1/agent/sessions/${SID}/messages" \
  -H "Content-Type: application/json" \
  -d '{"text":"我有自己的电动车，明天就能到岗，之前干过两年外卖配送"}')

echo "$R7" | python3 -c "
import json, sys
d = json.load(sys.stdin)
assert d['progress']['done'] == 7 and d['progress']['total'] == 7, d
print('AC1_PROGRESS_7_OF_7_OK')
"

echo "[3/5] Verifying AC 5 policy citation from live pgvector KB..."
POL=$(curl -fsS -X POST "${BASE_URL}/api/v1/agent/sessions/${SID}/messages" \
  -H "Content-Type: application/json" \
  -d '{"text":"请问上海骑手健康证怎么办理和报销？"}')

echo "$POL" | python3 -c "
import json, sys
d = json.load(sys.stdin)
assert len(d['citations']) >= 1 and '出处' in d['reply'], d
print('AC5_PGVECTOR_CITATION_OK:', d['citations'][0]['doc_name'], d['citations'][0]['version'])
"

echo "[4/5] Verifying AC 3 under-18 end_minor termination..."
SID_M=$(curl -fsS -X POST "${BASE_URL}/api/v1/agent/sessions" \
  -H "Content-Type: application/json" \
  -d '{"source_channel":"kuaishou","city":"shanghai"}' \
  | python3 -c "import json,sys; print(json.load(sys.stdin)['session_id'])")

RM=$(curl -fsS -X POST "${BASE_URL}/api/v1/agent/sessions/${SID_M}/messages" \
  -H "Content-Type: application/json" \
  -d '{"text":"我叫小周，2010年08月出生"}')

echo "$RM" | python3 -c "
import json, sys
d = json.load(sys.stdin)
assert 'end_minor' in d['actions'], d
print('AC3_END_MINOR_OK')
"

echo "[5/5] Verifying AC 8 daily QA report..."
curl -fsS "${BASE_URL}/api/v1/agent/qa/daily-report" | python3 -c "
import json, sys
d = json.load(sys.stdin)
assert d['total_turns'] >= 1 and d['violation_count'] == 0 and d['completed_7of7_sessions'] >= 1, d
print('AC8_DAILY_QA_OK:', d)
"

echo "ALL_CURL_SMOKE_CHECKS_PASSED"
