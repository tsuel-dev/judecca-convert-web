# judecca-convert-web

[![CI](https://github.com/tsuel-dev/judecca-convert-web/actions/workflows/ci.yml/badge.svg)](https://github.com/tsuel-dev/judecca-convert-web/actions/workflows/ci.yml)

**100% Pure-Judecca (self-hosted `.jud`) Web (TypeScript / JavaScript / HTML / CSS) → [Judecca FIR](https://github.com/A2SIDE-LLC/Judecca-FIR) source-to-source converter.**

Written entirely in **Judecca Tier 3 (`.jud`)** with **zero Python or external runtime dependencies**, compiled directly to a standalone native executable by `judeccaFIR`. Converts **Web (TypeScript / JavaScript / HTML / CSS)** into all **5 Judecca FIR surface tiers** (`.jds`, `.jai`, `.jud`, `.j9`, `Ghost`) plus the **WebAssembly 1.0 Web Tier** (`.jjs`), verified end-to-end against the real `judeccaFIR` compiler.

---

## Supported Source Languages

| Language | Extensions | Supported Features |
|---|---|---|
| **TypeScript** | `.ts`, `.tsx` | Type-annotation stripping, `interface`, `class` + methods, arrow functions, `const`/`let`, arrays, `Math.*`, `console.log`, `if`/`while`/`for`, ternary `?:` |
| **JavaScript** | `.js`, `.jsx`, `.mjs`, `.cjs` | Functions, classes, arrow functions, `Math.*`, Canvas 2D `ctx.clearRect` / `fillStyle` / `fillRect` / `fillText` -> `web_*` / `gui_*` |
| **HTML** | `.html`, `.htm` | External `<link>` CSS & inline `<style>` + `<script>` parsing; 3 modes: `--html-mode canvas` (WASM `.jjs`), `--html-mode gui` (SDL2 `.jds`), `--html-mode http` (native HTTP/1.1 `.jds`) |
| **CSS** | `.css` | `:root` custom properties `var(--*)`, `#RGB`/`#RRGGBB`/named colors, layout/swatch compilation to WASM `.jjs` or SDL2 `.jds` |

---

## Supported Judecca Targets (6)

| Target | Extension | Tier | Description |
|---|---|---|---|
| `jds` | `.jds` | **Tier 1 — Heaven** | Human-friendly Rust/TS-like syntax (`word u64;`, `fn`, `let mut`, `while ... max N`) |
| `jai` | `.jai` | **Tier 2 — Purgatory** | Deterministic S-expression syntax designed for AI/LLM generation |
| `jud` | `.jud` | **Tier 3 — Core** | Canonical postfix stack-based IR (`%u64;`, `:fn<a:word> -> word { ... }`) |
| `j9` | `.j9` | **Tier 4 — Inferno** | 2D Boustrophedon Rune Maze with SplitMix64 mask (`//◈JUDECCA-9◈`) |
| `ghost` | `.ghost.j9` | **Tier 5 — Limbo** | Invisible Zero-Width Unicode steganography (`U+200B/C/D/FEFF`) |
| `jjs` | `.jjs` | **Web Tier** | WebAssembly 1.0 Canvas 2D + `web_*` / `fir_*` browser bundle syntax |

> Default output target is `jds` for general-purpose languages and `jjs` for `.html` (canvas) / `.css` (override with `--to`).

---

## Building from Pure Judecca Source

Requires only [`judeccaFIR`](https://github.com/A2SIDE-LLC/Judecca-FIR/releases) (with its matching `runtime/` directory from the same release tag) and a C99 compiler (`cc`).

```bash
# Option 1: Build via Makefile (auto-resolves JUDECCA_STDLIB_RT_C from JUDECCA_BIN)
JUDECCA_BIN=/path/to/judeccaFIR make build

# Option 2: Direct single-command build from the bundled .jud source
JUDECCA_STDLIB_RT_C=/path/to/runtime/fir_stdlib_rt.c \
  judeccaFIR build judconv_web.jud --with-stdlib -o judconv-web
```

---

## CLI Usage

```bash
./judconv-web --version
./judconv-web examples/vector2d.ts --to all -o ./out_ts/
./judconv-web examples/canvas_bars.js --to jjs -o canvas_bars.jjs
./judconv-web examples/dashboard.html --fir-domain localhost -o dashboard.jjs
./judconv-web examples/dashboard.html --html-mode gui -o dashboard_gui.jds
./judconv-web examples/dashboard.html --html-mode http --port 8080 -o dashboard_http.jds
./judconv-web examples/theme.css -o theme.jjs

# Build real WebAssembly 1.0 bundle with judeccaFIR
mkdir -p dist_web
judeccaFIR build dashboard.jjs --target wasm32 --web-out dist_web -o dist_web/app.wasm
```

### Cross-Platform Environment Variables

All CLI options also have environment-variable equivalents (works identically on Linux, macOS, and Windows):

- `JUDCONV_IN` — Input file path (if omitted, reads from `stdin`)
- `JUDCONV_OUT` — Output file path or directory for `--to all` (if omitted, writes to `stdout`)
- `JUDCONV_TO` — Target tier: `jds`, `jai`, `jud`, `j9`, `ghost`, `jjs`, or `all`
- `JUDCONV_DOMAIN` — Authorized browser domain for `.jjs` Personal Forge guard (`AUTH_DOMAIN_HASH` + `fir_decoy_guard`)

---

## Architecture (100% Pure Judecca)

- `src/core.jud` — Native libc FFI I/O (`fopen`/`fread`/`fwrite`/`read`/`write`/`getenv`/`memcpy`/`memcmp`/`mkdir`), POSIX `/proc/self/cmdline` + env CLI parser, 64-byte AST & symbol arenas, NUL-terminated string pool, FNV-1a hashing, loop `break`/`continue` lowering, universal ternary hoisting, and on-demand math helper injection (`__jud_abs`, `__jud_min`, `__jud_max`, `__jud_pow`, `__jud_isqrt`).
- `src/emitters.jud` — Full 6-tier emitter suite including exact SplitMix64 boustrophedon `.j9` rune maze, 4-line Zero-Width `Ghost` steganography with automatic `<65535` double-layer vs direct switching, and `.jjs` WASM Canvas 2D emission.
- `src/parser_web.jud` — Pure-Judecca lexer and recursive-descent parser for **Web (TypeScript / JavaScript / HTML / CSS)**.
- `src/main.jud` — Entry point wiring CLI, parser, and 6-tier emitter.
- `judconv_web.jud` — Assembled single-file bundle (`make bundle`).

---

## Compiler-Accurate Lowering Details

Every lowering pass is aligned with `judeccaFIR v1.4.13`'s self-hosted compiler:

- **Keyword Sanitization**: Renames source identifiers colliding with Judecca reserved tokens (`step`, `word`, `max`, `drop`, `in`, `mut`, `or`, `and`, etc.) to `v_<name>`.
- **`const` u16 Safety**: Judecca `.jds` stores `const` entries as `u16` (`0..65535`). Constants `>= 65536` are automatically inlined as 64-bit literals so values never silently truncate mod 65536.
- **Struct / Class Scalarization**: Flattens structs/classes and receivers (`self` / `this`) into scalarized `word` variables and parameters.
- **Fixed Array Lowering**: Scalarizes fixed local arrays into indexed slots with automatic ternary-tree lookup for dynamic indices.
- **Universal Ternary Hoisting**: Hoists all ternary expressions into statement-level temp `let`/`if`/`else` blocks before emitting any tier, avoiding stack resets in Judecca's C99 backend.
- **Control-Flow Lowering**: Lowers `break`/`continue`, `for` loops, `switch`/`match`, and non-tail early returns (via `_jret`/`_jdone` guards for Tier 2 `.jai`).
- **Smart Tier 5 `Ghost` Sizing**: Uses double-layered `.jud -> .j9 -> Ghost` within Judecca's 65,534-byte surface buffer, and seamlessly falls back to direct `.jud -> Ghost` for larger programs.

---

## Running Tests

```bash
JUDECCA_BIN=/path/to/judeccaFIR make test
```

> [!NOTE]
> The `judeccaFIR` release tarball ships only the binary. Building the converter (`--with-stdlib`) and running GUI/stdlib E2E tests require the `runtime/` directory from the matching Judecca-FIR source tag placed next to the binary (see `.github/workflows/ci.yml`).

---

## License

[MIT](LICENSE) © tsuel-dev
