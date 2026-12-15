# Verification Record — Order #1808

- **Verified At (UTC)**: `2026-12-15T16:03:31.195092+00:00`
- **Clean-Machine Docker Compose Fresh Boot**: `PASS` (port `28080`)
- **All Checks Passed**: `true`

## Executed Steps
- `docker_compose_up`: exit `0` (digest `http200`)
- `health:http://127.0.0.1:28080/healthz`: exit `0` (digest `http200`)
- `smoke:bash deploy/curl_ac1_smoke.sh http://127.0.0.1:28080`: exit `0` (digest `9389a1b290c965d2`)
