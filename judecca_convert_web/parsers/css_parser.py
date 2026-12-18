"""CSS -> JIR stylesheet parser, cascade engine, and standalone Judecca theme/UI converter."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from ..ir import (
    Assign,
    BinOp,
    Call,
    Comment,
    ConstDecl,
    ConvertOptions,
    ExprStmt,
    FuncDecl,
    If,
    IntLit,
    Module,
    Return,
    Stmt,
    StrLit,
    Var,
    VarDecl,
    While,
)
from .css_color import parse_css_color, parse_css_length


@dataclass
class CssRule:
    selector: str
    specificity: Tuple[int, int, int]
    declarations: Dict[str, str]
    order: int = 0


@dataclass
class Stylesheet:
    variables: Dict[str, str] = field(default_factory=dict)
    rules: List[CssRule] = field(default_factory=list)


def _strip_css_comments(source: str) -> str:
    return re.sub(r"/\*.*?\*/", "", source, flags=re.DOTALL)


def _selector_specificity(sel: str) -> Tuple[int, int, int]:
    s = sel.strip()
    ids = len(re.findall(r"#[A-Za-z0-9_-]+", s))
    classes = len(re.findall(r"\.[A-Za-z0-9_-]+|\[[^\]]+\]|:[A-Za-z-]+", s))
    # Remove ids/classes/pseudos to count tags
    stripped = re.sub(r"#[A-Za-z0-9_-]+|\.[A-Za-z0-9_-]+|\[[^\]]+\]|:[A-Za-z-]+", " ", s)
    tags = len([tok for tok in re.split(r"[\s>+~]+", stripped) if tok and tok != "*"])
    return (ids, classes, tags)


def parse_declarations(block: str, variables: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    decls: Dict[str, str] = {}
    for item in block.split(";"):
        if ":" not in item:
            continue
        k, v = item.split(":", 1)
        prop = k.strip().lower()
        val = v.strip()
        if not prop or not val:
            continue
        val = re.sub(r"\s*!important\s*$", "", val, flags=re.IGNORECASE)
        if variables:
            val = _resolve_vars(val, variables)
        decls[prop] = val
    return decls


def _resolve_vars(val: str, variables: Dict[str, str]) -> str:
    def repl(m: re.Match[str]) -> str:
        name = m.group(1).strip()
        fallback = m.group(2).strip() if m.group(2) else ""
        return variables.get(name, fallback or m.group(0))

    return re.sub(r"var\(\s*(--[A-Za-z0-9_-]+)(?:\s*,\s*([^)]+))?\s*\)", repl, val)


def parse_stylesheet(source: str) -> Stylesheet:
    """Parse CSS text into a structured Stylesheet with resolved custom properties."""
    clean = _strip_css_comments(source)
    # Remove @media wrappers while keeping inner rules, skip @import/@keyframes
    clean = re.sub(r"@import[^;]*;", "", clean)
    clean = re.sub(r"@keyframes[^{]*\{(?:[^{}]*\{[^}]*\})*[^}]*\}", "", clean, flags=re.DOTALL)
    clean = re.sub(r"@media[^{]*\{", "", clean)

    sheet = Stylesheet()
    raw_rules: List[Tuple[str, str]] = []
    for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", clean):
        sel_group = m.group(1).strip()
        body = m.group(2).strip()
        if not sel_group or sel_group.startswith("@"):
            continue
        # Extract CSS custom properties (`--foo: bar`)
        for decl_k, decl_v in parse_declarations(body).items():
            if decl_k.startswith("--"):
                sheet.variables[decl_k] = decl_v
        raw_rules.append((sel_group, body))

    order = 0
    for sel_group, body in raw_rules:
        decls = parse_declarations(body, sheet.variables)
        non_vars = {k: v for k, v in decls.items() if not k.startswith("--")}
        if not non_vars:
            continue
        for sel in sel_group.split(","):
            sel_s = sel.strip()
            if not sel_s:
                continue
            sheet.rules.append(CssRule(sel_s, _selector_specificity(sel_s), non_vars, order))
            order += 1

    return sheet


def selector_matches(sel: str, tag: str, elem_id: str, classes: List[str]) -> bool:
    """Match the right-most compound selector against an HTML element."""
    s = sel.strip()
    if s in ("*", ":root"):
        return tag == "body" or tag == "html"
    # Take rightmost simple/compound selector
    parts = [p for p in re.split(r"[\s>+~]+", s) if p]
    if not parts:
        return False
    tail = parts[-1]
    # Strip pseudo-classes like :hover
    tail = re.sub(r":[A-Za-z-]+(?:\([^)]*\))?", "", tail)
    if not tail:
        return False

    req_ids = re.findall(r"#([A-Za-z0-9_-]+)", tail)
    req_classes = re.findall(r"\.([A-Za-z0-9_-]+)", tail)
    tag_part = re.split(r"[#.\[]", tail, maxsplit=1)[0].lower()

    if tag_part and tag_part != "*" and tag_part != tag.lower():
        return False
    if req_ids and elem_id not in req_ids:
        return False
    if req_classes and not all(c in classes for c in req_classes):
        return False
    return True


def _ident_from_selector(sel: str, idx: int) -> str:
    clean = re.sub(r"[^A-Za-z0-9]+", "_", sel.strip()).strip("_").upper()
    if not clean or clean[0].isdigit():
        clean = f"RULE_{idx}_{clean}"
    return clean[:32]


def parse_css(source: str, options: ConvertOptions) -> Module:
    """Convert a standalone CSS file into a Judecca theme/palette/preview module."""
    sheet = parse_stylesheet(source)
    mod = Module(source_lang="css", word_width=options.word_width)

    mode = options.html_mode
    if mode == "auto":
        mode = "canvas" if options.target == "jjs" else "gui"

    if mode == "http" and options.target != "jjs":
        # Standalone native HTTP/1.1 stylesheet server
        compact = re.sub(r"/\*.*?\*/", "", source, flags=re.S)
        compact = re.sub(r"\s+", " ", compact).strip().replace('"', "'").replace("\\", "")
        max_inner = 60 if options.target in ("jds", "jai") else 2048
        escaped_len = len(compact.encode("utf-8"))
        if escaped_len > max_inner:
            cut = compact.encode("utf-8")[:max_inner].decode("utf-8", errors="ignore")
            last_brace = cut.rfind("}")
            if last_brace > 0:
                compact = cut[: last_brace + 1]
            else:
                compact = cut[: max_inner - 1] + "}"
            mod.warn(
                f"CSS HTTP response ({escaped_len} bytes) compacted to {len(compact.encode('utf-8'))} bytes to fit Judecca .{options.target} 62-byte string literal token limit (sf_emit_slice 64B cap).",
                hint="Use --html-mode canvas (.jjs), --html-mode gui (.jds SDL2), or --to jud for larger stylesheets.",
            )
        mod.needs_stdlib = True
        mod.functions.append(
            FuncDecl(
                name="main",
                params=[],
                return_type="word",
                body=[
                    Comment(f"Serves CSS stylesheet over HTTP/1.1 on 127.0.0.1:{options.http_port}"),
                    VarDecl("srv", Call("http_listen", [IntLit(options.http_port)]), mutable=False),
                    ExprStmt(Call("http_accept_reply", [Var("srv"), IntLit(200), StrLit(compact)])),
                    ExprStmt(Call("http_close", [Var("srv")])),
                    Return(IntLit(0)),
                ],
            )
        )
        return mod

    # Collect theme colors & visual cards from CSS variables and rules
    bg_rgb = 0x0B1020
    swatches: List[Tuple[str, int, int, int, int]] = []  # (label, bg_rgb, fg_rgb, w, h)

    for vname, vval in sheet.variables.items():
        rgb = parse_css_color(vval)
        if rgb is not None:
            cname = "CSS_VAR_" + re.sub(r"[^A-Za-z0-9]+", "_", vname.lstrip("-")).upper()
            mod.consts.append(ConstDecl(cname, IntLit(rgb, hex_hint=True)))
            swatches.append((vname, rgb, 0xF8FAFC, 160, 72))

    for idx, rule in enumerate(sheet.rules):
        d = rule.declarations
        bg = parse_css_color(d.get("background-color") or d.get("background", ""))
        fg = parse_css_color(d.get("color", ""))
        border = parse_css_color(d.get("border-color") or d.get("border", ""))
        if rule.selector.lower() in ("body", "html", ":root") and bg is not None:
            bg_rgb = bg
            continue
        if bg is not None or border is not None:
            w = parse_css_length(d.get("width", ""), options.canvas_width, default=200)
            h = parse_css_length(d.get("height", ""), options.canvas_height, default=80)
            w = max(48, min(w, options.canvas_width - 48))
            h = max(28, min(h, 200))
            swatches.append((rule.selector, bg if bg is not None else border or 0x1E293B, fg or 0xF8FAFC, w, h))

    if not swatches:
        swatches.append(("default", 0x1E293B, 0x38BDF8, 220, 90))

    use_web = (mode == "canvas") or (options.target == "jjs")
    clear_fn = "web_clear" if use_web else "gui_clear"
    rect_fn = "web_rect" if use_web else "gui_rect"
    num_fn = "web_text" if use_web else "gui_num"

    draw_body: List[Stmt] = [
        Comment(f"CSS theme preview: {len(sheet.rules)} rule(s), {len(sheet.variables)} variable(s)"),
        ExprStmt(Call(clear_fn, [IntLit(bg_rgb, hex_hint=True)])),
    ]

    x_cur = 24
    y_cur = 24
    row_h = 0
    for idx, (label, s_bg, s_fg, w, h) in enumerate(swatches[:24]):
        if x_cur + w > options.canvas_width - 24:
            x_cur = 24
            y_cur += row_h + 16
            row_h = 0
        draw_body.append(Comment(f"CSS {label} (#{s_bg:06x})"))
        draw_body.append(ExprStmt(Call(rect_fn, [IntLit(x_cur), IntLit(y_cur), IntLit(w), IntLit(h), IntLit(s_bg, hex_hint=True)])))
        draw_body.append(ExprStmt(Call(rect_fn, [IntLit(x_cur), IntLit(y_cur), IntLit(w), IntLit(4), IntLit(s_fg, hex_hint=True)])))
        draw_body.append(ExprStmt(Call(num_fn, [IntLit(x_cur + 12), IntLit(y_cur + 24), IntLit(idx + 1), IntLit(s_fg, hex_hint=True)])))
        x_cur += w + 16
        row_h = max(row_h, h)

    draw_body.append(Return(IntLit(len(swatches))))
    mod.functions.append(FuncDecl("draw_css_theme", [], "word", draw_body))

    if use_web:
        mod.is_web_module = True
        mod.functions.append(
            FuncDecl(
                "main",
                [],
                "word",
                [
                    VarDecl("count", Call("draw_css_theme", []), mutable=False),
                    ExprStmt(Call("web_log", [Var("count")])),
                    Return(Var("count")),
                ],
            )
        )
    else:
        mod.needs_stdlib = True
        mod.functions.append(
            FuncDecl(
                "main",
                [],
                "word",
                [
                    ExprStmt(Call("gui_open", [IntLit(options.canvas_width), IntLit(options.canvas_height)])),
                    VarDecl("headless", Call("gui_key", [IntLit(254)]), mutable=False),
                    VarDecl("running", IntLit(1), mutable=True),
                    VarDecl("frame", IntLit(0), mutable=True),
                    While(
                        BinOp("==", Var("running"), IntLit(1)),
                        [
                            If(
                                BinOp(
                                    "||",
                                    BinOp("==", Call("gui_key", [IntLit(20)]), IntLit(1)),
                                    BinOp(
                                        "||",
                                        BinOp("==", Call("gui_key", [IntLit(41)]), IntLit(1)),
                                        BinOp("==", Call("gui_key", [IntLit(255)]), IntLit(1)),
                                    ),
                                ),
                                [Assign("running", IntLit(0))],
                            ),
                            VarDecl("_drawn", Call("draw_css_theme", []), mutable=False),
                            ExprStmt(Call("gui_present", [])),
                            Assign("frame", BinOp("+", Var("frame"), IntLit(1))),
                            If(
                                BinOp("&&", BinOp("==", Var("headless"), IntLit(1)), BinOp(">=", Var("frame"), IntLit(2))),
                                [Assign("running", IntLit(0))],
                            ),
                            ExprStmt(Call("gui_sleep", [IntLit(16)])),
                        ],
                        max_iters=36000,
                    ),
                    ExprStmt(Call("gui_close", [])),
                    Return(IntLit(0)),
                ],
            )
        )

    return mod
