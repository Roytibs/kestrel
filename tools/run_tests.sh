#!/usr/bin/env bash
# Run every test suite headless and report each one; exit non-zero if any fails.
#
#   tools/run_tests.sh            # with python3
#   PYTHON=.venv/bin/python tools/run_tests.sh
#
# A suite passes when it exits with 0 and prints "TOUS LES TESTS OK".
set -u
cd "$(dirname "$0")/.."
PYTHON=${PYTHON:-python3}
export QT_QPA_PLATFORM=offscreen
# the suites run in the user's session: never restart its desktop portal
export KESTREL_NO_PORTAL_RESTART=1
# nor talk to the user's running Kestrel (folders opened from outside, instance.py)
export KESTREL_SERVICE="org.kestrel.Test.K$$"
SUITES="test_i18n test_english test_app test_dirmodel test_tree test_fileops test_behaviour test_previews_search test_shortcuts test_options test_network"
failed=""
for t in $SUITES; do
    log=$(mktemp)
    start=$(date +%s)
    timeout 600 "$PYTHON" -I "tests/$t.py" >"$log" 2>&1
    code=$?
    secs=$(( $(date +%s) - start ))
    if [ $code -eq 0 ] && grep -q "TOUS LES TESTS OK" "$log"; then
        printf 'ok    %-22s %4ss\n' "$t" "$secs"
    else
        printf 'FAIL  %-22s %4ss (code %s)\n' "$t" "$secs" "$code"
        grep -E "^FAIL|Traceback|Error|assert" "$log" | head -20 | sed 's/^/      /'
        if [ -n "${GITHUB_ACTIONS:-}" ]; then
            echo "::group::$t (sortie complète)"; cat "$log"; echo "::endgroup::"
        fi
        failed="$failed $t"
    fi
    rm -f "$log"
done
if [ -n "$failed" ]; then
    echo "Échecs :$failed"
    exit 1
fi
echo "Toutes les suites passent."
