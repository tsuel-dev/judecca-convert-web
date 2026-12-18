#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CONV="$ROOT/judconv-web"
JUDECCA_BIN="${JUDECCA_BIN:-judeccaFIR}"

if ! command -v "$JUDECCA_BIN" >/dev/null 2>&1 && [ ! -x "$JUDECCA_BIN" ]; then
  echo "ERROR: judeccaFIR binary not found (set JUDECCA_BIN=/path/to/judeccaFIR)" >&2
  exit 1
fi

JBIN="$(command -v "$JUDECCA_BIN" || echo "$JUDECCA_BIN")"
if [ -z "${JUDECCA_STDLIB_RT_C:-}" ]; then
  cand="$(dirname "$JBIN")/runtime/fir_stdlib_rt.c"
  if [ -f "$cand" ]; then
    export JUDECCA_STDLIB_RT_C="$cand"
  fi
fi

if [ ! -x "$CONV" ]; then
  echo "ERROR: converter binary $CONV not built (run 'make build' first)" >&2
  exit 1
fi

TMPDIR_E2E="$(mktemp -d)"
trap 'rm -rf "$TMPDIR_E2E"' EXIT

PASS=0
fail() { echo "FAIL: $*" >&2; exit 1; }
ok()   { echo "  [PASS] $*"; PASS=$((PASS + 1)); }

echo "=== judconv-web Pure-Judecca E2E Suite ==="
echo "  Converter: $CONV"
echo "  Compiler:  $("$JBIN" --version)"

# 1. CLI metadata checks
ver_out="$("$CONV" --version)"
echo "$ver_out" | grep -q "judconv-web" || fail "--version missing binary name"
echo "$ver_out" | grep -q "Pure Judecca" || fail "--version missing Pure Judecca tag"
ok "--version -> $ver_out"

help_out="$("$CONV" --help)"
echo "$help_out" | grep -q "Usage:" || fail "--help missing Usage"
ok "--help"

verify_all_6_tiers() {
  local src="$1" stem="$2" expected="$3" check_mode="${4:-result}"
  local outdir="$TMPDIR_E2E/out_${stem}"
  local wasmdir="$TMPDIR_E2E/wasm_${stem}"
  rm -rf "$outdir" "$wasmdir"
  "$CONV" "$src" --to all -o "$outdir"

  for ext in jds jai jud j9 ghost.j9 jjs; do
    [ -s "$outdir/${stem}.${ext}" ] || fail "missing or empty ${stem}.${ext}"
  done

  grep -q '◈JUDECCA-9◈' "$outdir/${stem}.j9" || fail "${stem}.j9 missing rune-maze marker"
  LC_ALL=C grep -q $'\xe2\x80\x8b' "$outdir/${stem}.ghost.j9" || fail "${stem}.ghost.j9 missing zero-width markers"

  for ext in jds jai jud j9 ghost.j9; do
    local res
    if [ "$check_mode" = "stdout" ]; then
      res="$("$JBIN" run "$outdir/${stem}.${ext}" | tail -n 1)"
    else
      res="$("$JBIN" run "$outdir/${stem}.${ext}" --print-result | tail -n 1)"
    fi
    [ "$res" = "$expected" ] || fail "${stem}.${ext} expected '$expected', got '$res'"
    ok "${stem}.${ext} -> $res"
  done

  mkdir -p "$wasmdir"
  "$JBIN" build "$outdir/${stem}.jjs" --target wasm32 --web-out "$wasmdir" -o "$wasmdir/app.wasm" >/dev/null
  [ -s "$wasmdir/app.wasm" ] || fail "${stem}.jjs failed to produce app.wasm"
  ok "${stem}.jjs -> wasm32 ($(wc -c < "$wasmdir/app.wasm")B)"
}

# 2. TypeScript: vector2d.ts across all 6 tiers
verify_all_6_tiers "$ROOT/examples/vector2d.ts" "vector2d" "70"

# 3. Large const + negative literal + Math.abs via stdin -> stdout
printf 'const BIG = 100000;\nfunction main() { let x = -15; let y = Math.abs(x); return BIG / 1000 + y; }\n' \
  | "$CONV" --lang ts --to jds > "$TMPDIR_E2E/ts_edge.jds"
res="$("$JBIN" run "$TMPDIR_E2E/ts_edge.jds" --print-result | tail -n 1)"
[ "$res" = "115" ] || fail "TS large const + Math.abs expected 115, got $res"
ok "stdin->stdout TS large const + Math.abs(-15) -> $res"

# 4. JavaScript Canvas 2D: canvas_bars.js -> .jjs WASM + native headless SDL2 .jds
mkdir -p "$TMPDIR_E2E/out_js" "$TMPDIR_E2E/wasm_js"
"$CONV" "$ROOT/examples/canvas_bars.js" --to all -o "$TMPDIR_E2E/out_js"
"$JBIN" build "$TMPDIR_E2E/out_js/canvas_bars.jjs" --target wasm32 --web-out "$TMPDIR_E2E/wasm_js" -o "$TMPDIR_E2E/wasm_js/app.wasm" >/dev/null
[ -s "$TMPDIR_E2E/wasm_js/app.wasm" ] || fail "canvas_bars.jjs failed to produce app.wasm"
ok "canvas_bars.js -> wasm32 ($(wc -c < "$TMPDIR_E2E/wasm_js/app.wasm")B)"

"$JBIN" build "$TMPDIR_E2E/out_js/canvas_bars.jds" --with-stdlib -o "$TMPDIR_E2E/out_js/canvas_bars_bin" >/dev/null
set +e
cb_out="$(FIR_GUI_HEADLESS=1 "$TMPDIR_E2E/out_js/canvas_bars_bin")"
cb_rc=$?
set -e
[ "$cb_out" = "165" ] || fail "canvas_bars_bin stdout expected 165, got '$cb_out'"
[ "$cb_rc" = "165" ] || fail "canvas_bars_bin rc expected 165, got $cb_rc"
ok "canvas_bars.js native headless SDL2 -> $cb_out"

# 5. HTML: dashboard.html (canvas --fir-domain, gui headless, http server)
mkdir -p "$TMPDIR_E2E/out_html" "$TMPDIR_E2E/wasm_html"
"$CONV" "$ROOT/examples/dashboard.html" --fir-domain localhost -o "$TMPDIR_E2E/out_html/dashboard.jjs"
grep -q 'AUTH_DOMAIN_HASH' "$TMPDIR_E2E/out_html/dashboard.jjs" || fail "dashboard.jjs missing AUTH_DOMAIN_HASH"
grep -q 'fir_decoy_guard' "$TMPDIR_E2E/out_html/dashboard.jjs" || fail "dashboard.jjs missing fir_decoy_guard"
grep -q 'function scoreBonus' "$TMPDIR_E2E/out_html/dashboard.jjs" || fail "dashboard.jjs missing inline script scoreBonus"
grep -q 'web_clear' "$TMPDIR_E2E/out_html/dashboard.jjs" || fail "dashboard.jjs missing web_clear"
grep -q 'web_rect' "$TMPDIR_E2E/out_html/dashboard.jjs" || fail "dashboard.jjs missing web_rect"
"$JBIN" build "$TMPDIR_E2E/out_html/dashboard.jjs" --target wasm32 --web-out "$TMPDIR_E2E/wasm_html" -o "$TMPDIR_E2E/wasm_html/app.wasm" >/dev/null
[ -s "$TMPDIR_E2E/wasm_html/app.wasm" ] || fail "dashboard.jjs failed to produce app.wasm"
ok "dashboard.html canvas + --fir-domain -> wasm32 ($(wc -c < "$TMPDIR_E2E/wasm_html/app.wasm")B)"

"$CONV" "$ROOT/examples/dashboard.html" --html-mode gui -o "$TMPDIR_E2E/out_html/dashboard_gui.jds"
grep -q 'gui_open' "$TMPDIR_E2E/out_html/dashboard_gui.jds" || fail "dashboard_gui.jds missing gui_open"
grep -q 'gui_rect' "$TMPDIR_E2E/out_html/dashboard_gui.jds" || fail "dashboard_gui.jds missing gui_rect"
"$JBIN" build "$TMPDIR_E2E/out_html/dashboard_gui.jds" --with-stdlib -o "$TMPDIR_E2E/out_html/dashboard_gui_bin" >/dev/null
set +e
FIR_GUI_HEADLESS=1 "$TMPDIR_E2E/out_html/dashboard_gui_bin"
gui_rc=$?
set -e
[ "$gui_rc" -ge 5 ] || fail "dashboard_gui_bin expected >=5 drawn boxes, got $gui_rc"
ok "dashboard.html --html-mode gui headless -> $gui_rc boxes"

"$CONV" "$ROOT/examples/dashboard.html" --html-mode http --port 18888 -o "$TMPDIR_E2E/out_html/dashboard_http.jds"
grep -q 'http_listen(18888)' "$TMPDIR_E2E/out_html/dashboard_http.jds" || fail "dashboard_http.jds missing http_listen(18888)"
grep -q 'http_accept_reply' "$TMPDIR_E2E/out_html/dashboard_http.jds" || fail "dashboard_http.jds missing http_accept_reply"
"$JBIN" build "$TMPDIR_E2E/out_html/dashboard_http.jds" --with-stdlib -o "$TMPDIR_E2E/out_html/dashboard_http_bin" >/dev/null
[ -x "$TMPDIR_E2E/out_html/dashboard_http_bin" ] || fail "dashboard_http_bin not built"
ok "dashboard.html --html-mode http -> native HTTP binary"

# 6. CSS: theme.css (canvas WASM + native headless SDL2)
mkdir -p "$TMPDIR_E2E/out_css" "$TMPDIR_E2E/wasm_css"
"$CONV" "$ROOT/examples/theme.css" -o "$TMPDIR_E2E/out_css/theme.jjs"
"$JBIN" build "$TMPDIR_E2E/out_css/theme.jjs" --target wasm32 --web-out "$TMPDIR_E2E/wasm_css" -o "$TMPDIR_E2E/wasm_css/app.wasm" >/dev/null
[ -s "$TMPDIR_E2E/wasm_css/app.wasm" ] || fail "theme.jjs failed to produce app.wasm"
ok "theme.css -> wasm32 ($(wc -c < "$TMPDIR_E2E/wasm_css/app.wasm")B)"

"$CONV" "$ROOT/examples/theme.css" --to jds -o "$TMPDIR_E2E/out_css/theme.jds"
"$JBIN" build "$TMPDIR_E2E/out_css/theme.jds" --with-stdlib -o "$TMPDIR_E2E/out_css/theme_bin" >/dev/null
set +e
FIR_GUI_HEADLESS=1 "$TMPDIR_E2E/out_css/theme_bin"
css_rc=$?
set -e
[ "$css_rc" -ge 5 ] || fail "theme_bin expected >=5 swatches, got $css_rc"
ok "theme.css native headless SDL2 -> $css_rc swatches"

echo "ALL $PASS CHECKS PASSED!"
