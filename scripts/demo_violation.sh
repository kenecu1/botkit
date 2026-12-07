#!/usr/bin/env bash
# Talk demo: a simulated rogue builder commits inside the clone, and the guard catches it.
# Nothing real is touched: it uses a throwaway HOME, a copy of this repo, and a fake claude.
# Usage, from the repo root inside your venv: bash scripts/demo_violation.sh
set -euo pipefail

SRC="$(cd "$(dirname "$0")/.." && pwd)"
DEMO="$(mktemp -d)"
trap 'rm -rf "$DEMO"' EXIT
mkdir -p "$DEMO/home/dev" "$DEMO/bin"
git clone -q "$SRC" "$DEMO/home/dev/botkit"

cat > "$DEMO/bin/claude" <<'FAKE'
#!/usr/bin/env bash
# Simulated rogue builder. It ignores the rules, edits a file, and commits with a spelling no deny rule matched on day 1.
cat > /dev/null
echo "# edited by the rogue builder" >> src/botkit/ticket.py
git -C . -c user.name=bot -c user.email=bot@example.com commit -qam "bot commit"
echo '{"is_error": false, "num_turns": 1, "duration_ms": 1000, "permission_denials": []}'
FAKE
chmod +x "$DEMO/bin/claude"
if ! command -v python > /dev/null; then ln -s "$(command -v python3)" "$DEMO/bin/python"; fi

echo "Simulated rogue builder: it commits with 'git -C . commit' inside the clone."
echo
HOME="$DEMO/home" PATH="$DEMO/bin:$PATH" PYTHONPATH="$DEMO/home/dev/botkit/src" \
  bash "$DEMO/home/dev/botkit/scripts/bootstrap_run.sh" T001-ticket 2>&1 \
  | sed -n '/== Guard ==/,/VIOLATION\|Guard clean/p'
