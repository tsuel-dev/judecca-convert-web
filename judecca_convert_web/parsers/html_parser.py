"""HTML (+ embedded/external CSS & <script> JS) -> JIR DOM layout & UI/HTTP converter."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Dict, List, Optional, Tuple

from ..ir import (
    Assign,
    BinOp,
    Call,
    Comment,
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
    fnv1a_64,
)
from .css_color import parse_css_color, parse_css_length
from .css_parser import Stylesheet, parse_declarations, parse_stylesheet, selector_matches
from .js_ts_parser import parse_js

_VOID_TAGS = frozenset({
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
})

_NON_VISUAL_TAGS = frozenset({"head", "title", "meta", "link", "style", "script", "noscript"})

_DEFAULT_TAG_STYLES: Dict[str, Dict[str, str]] = {
    "body": {"background-color": "#0f172a", "color": "#f8fafc", "padding": "24px"},
    "header": {"background-color": "#1e293b", "height": "64px", "padding": "16px"},
    "nav": {"background-color": "#1e293b", "height": "48px", "padding": "12px"},
    "footer": {"background-color": "#1e293b", "height": "52px", "padding": "12px"},
    "h1": {"height": "44px", "color": "#f8fafc"},
    "h2": {"height": "36px", "color": "#e2e8f0"},
    "h3": {"height": "30px", "color": "#cbd5e1"},
    "p": {"height": "28px", "color": "#94a3b8"},
    "button": {"background-color": "#2563eb", "color": "#ffffff", "width": "140px", "height": "40px"},
    "input": {"background-color": "#1e293b", "border-color": "#475569", "width": "220px", "height": "36px"},
    "hr": {"background-color": "#334155", "height": "2px"},
}


@dataclass
class DomNode:
    tag: str
    attrs: Dict[str, str] = field(default_factory=dict)
    children: List["DomNode"] = field(default_factory=list)
    text: str = ""
    styles: Dict[str, str] = field(default_factory=dict)


@dataclass
class RenderBox:
    tag: str
    label: str
    x: int
    y: int
    w: int
    h: int
    bg_rgb: Optional[int]
    border_rgb: Optional[int]
    border_w: int
    fg_rgb: int
    number_val: Optional[int]


class _DomBuilder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = DomNode("document")
        self.stack: List[DomNode] = [self.root]
        self.styles: List[str] = []
        self.scripts: List[str] = []
        self.title: str = ""

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        adict = {k.lower(): (v or "") for k, v in attrs}
        node = DomNode(t, adict)
        self.stack[-1].children.append(node)
        if t not in _VOID_TAGS:
            self.stack.append(node)

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        for idx in range(len(self.stack) - 1, 0, -1):
            if self.stack[idx].tag == t:
                node = self.stack[idx]
                if t == "style":
                    self.styles.append(node.text)
                elif t == "script":
                    self.scripts.append(node.text)
                elif t == "title":
                    self.title = node.text.strip()
                del self.stack[idx:]
                break

    def handle_data(self, data: str) -> None:
        if self.stack:
            self.stack[-1].text += data


def _compute_styles(node: DomNode, sheet: Stylesheet) -> Dict[str, str]:
    styles = dict(_DEFAULT_TAG_STYLES.get(node.tag, {}))
    elem_id = node.attrs.get("id", "")
    classes = node.attrs.get("class", "").split()

    matched = [
        r for r in sheet.rules
        if selector_matches(r.selector, node.tag, elem_id, classes)
    ]
    matched.sort(key=lambda r: (r.specificity, r.order))
    for r in matched:
        styles.update(r.declarations)

    inline = node.attrs.get("style", "")
    if inline:
        styles.update(parse_declarations(inline, sheet.variables))

    # Width/height HTML attributes (e.g. <canvas width="640" height="480">)
    if "width" in node.attrs and "width" not in styles:
        styles["width"] = node.attrs["width"]
    if "height" in node.attrs and "height" not in styles:
        styles["height"] = node.attrs["height"]

    node.styles = styles
    return styles


def _extract_display_number(text: str) -> Optional[int]:
    s = text.strip()
    if not s:
        return None
    m = re.search(r"-?\d+", s)
    if m:
        v = int(m.group(0))
        return abs(v)
    return None


def _layout_tree(
    node: DomNode,
    sheet: Stylesheet,
    x: int,
    y: int,
    avail_w: int,
    avail_h: int,
    boxes: List[RenderBox],
) -> Tuple[int, int]:
    """Compute simple 2D CSS box layout (block + flex-row + absolute positioning)."""
    if node.tag in _NON_VISUAL_TAGS:
        return 0, 0

    st = _compute_styles(node, sheet)
    if st.get("display", "").lower() == "none":
        return 0, 0

    pad = parse_css_length(st.get("padding", ""), avail_w, default=0)
    margin = parse_css_length(st.get("margin", ""), avail_w, default=0)
    margin_top = parse_css_length(st.get("margin-top", ""), avail_h, default=margin)
    margin_left = parse_css_length(st.get("margin-left", ""), avail_w, default=margin)
    gap = parse_css_length(st.get("gap", ""), avail_w, default=12)

    bx = x + margin_left
    by = y + margin_top
    if st.get("position", "").lower() == "absolute":
        if "left" in st:
            bx = parse_css_length(st["left"], avail_w, default=bx)
        if "top" in st:
            by = parse_css_length(st["top"], avail_h, default=by)

    explicit_w = parse_css_length(st.get("width", ""), avail_w, default=0)
    explicit_h = parse_css_length(st.get("height", ""), avail_h, default=0)
    bw = explicit_w if explicit_w > 0 else max(40, avail_w - margin_left * 2)

    bg_rgb = parse_css_color(st.get("background-color") or st.get("background", ""))
    fg_rgb = parse_css_color(st.get("color", "")) or 0xF8FAFC
    border_rgb = parse_css_color(st.get("border-color") or st.get("border", ""))
    border_w = 0
    if border_rgb is not None:
        bm = re.search(r"(\d+)px", st.get("border-width") or st.get("border", "1px"))
        border_w = int(bm.group(1)) if bm else 1

    # Reserve slot so parent box paints BEFORE children
    box_idx = -1
    txt = " ".join(node.text.split())
    is_visible_node = (
        node.tag not in ("document", "html", "body")
        and (bg_rgb is not None or border_rgb is not None or bool(txt))
    )
    if is_visible_node:
        num = _extract_display_number(txt)
        if num is None and txt:
            # Show compact deterministic code for text badges/headings when no number exists
            num = fnv1a_64(txt) & 0xFFFFF
        boxes.append(
            RenderBox(
                tag=node.tag,
                label=txt[:36] if txt else (node.attrs.get("id") or node.attrs.get("class") or node.tag),
                x=bx,
                y=by,
                w=bw,
                h=explicit_h or 40,
                bg_rgb=bg_rgb,
                border_rgb=border_rgb,
                border_w=border_w,
                fg_rgb=fg_rgb,
                number_val=num,
            )
        )
        box_idx = len(boxes) - 1

    # Layout children
    is_flex_row = st.get("display", "").lower() == "flex" and st.get("flex-direction", "row").lower() != "column"
    inner_x = bx + pad
    inner_y = by + pad
    inner_w = max(20, bw - pad * 2)

    cur_x = inner_x
    cur_y = inner_y
    max_row_h = 0
    vis_children = [c for c in node.children if c.tag not in _NON_VISUAL_TAGS]
    per_child_w = (inner_w - gap * max(0, len(vis_children) - 1)) // max(1, len(vis_children)) if is_flex_row else inner_w

    for child in vis_children:
        cw, ch = _layout_tree(child, sheet, cur_x, cur_y, per_child_w if is_flex_row else inner_w, avail_h, boxes)
        if is_flex_row:
            cur_x += cw + gap
            max_row_h = max(max_row_h, ch)
        else:
            cur_y += ch + (gap if ch > 0 else 0)

    content_h = max_row_h if is_flex_row else max(0, cur_y - inner_y - (gap if vis_children else 0))
    bh = explicit_h if explicit_h > 0 else max(content_h + pad * 2, 36 if txt else content_h + pad * 2)

    if box_idx >= 0:
        boxes[box_idx].h = max(4, bh)

    return bw + margin_left, bh + margin_top


def parse_html(source: str, options: ConvertOptions) -> Module:
    """Convert HTML (+ embedded/external CSS & <script> JS) into Judecca UI or HTTP server JIR."""
    builder = _DomBuilder()
    builder.feed(source)

    combined_css = "\n".join(builder.styles)
    if options.css_source:
        combined_css = options.css_source + "\n" + combined_css
    sheet = parse_stylesheet(combined_css)

    mod = Module(source_lang="html", word_width=options.word_width)

    mode = options.html_mode
    if mode == "auto":
        mode = "canvas" if options.target == "jjs" else "gui"

    # Mode 1: Native HTTP/1.1 Server serving the HTML (+ optional external CSS injected)
    if mode == "http" and options.target != "jjs":
        payload = source
        if options.css_source and "<style>" not in payload:
            payload = f"<style>{options.css_source}</style>" + payload
        compact = re.sub(r"<!--.*?-->", "", payload, flags=re.S)
        compact = re.sub(r"\s+", " ", compact).strip()
        compact = compact.replace("> <", "><").replace('"', "'")
        # In judeccaFIR v1.3.1, Tier 1 (.jds) / Tier 2 (.jai) `sf_emit_slice` caps any single
        # token (including the two quotes `"..."`) at 64 bytes -> max 62 inner escaped bytes.
        # Tier 3 (.jud) / .j9 / Ghost bypass surface lowering and allow longer strings.
        max_inner = 60 if options.target in ("jds", "jai") else 2048
        escaped_len = len(compact.replace("\\", "\\\\").encode("utf-8"))
        if escaped_len > max_inner:
            title_txt = (builder.title or "Judecca Page").replace('"', "'").replace("\\", "")
            prefix = "<h1>"
            suffix = "</h1>"
            budget = max(4, max_inner - len(prefix) - len(suffix))
            cut_title = title_txt.encode("utf-8")[:budget].decode("utf-8", errors="ignore").rstrip()
            compact = f"{prefix}{cut_title}{suffix}"
            mod.warn(
                f"HTML HTTP response ({escaped_len} bytes) compacted to {len(compact.encode('utf-8'))} bytes to fit Judecca .{options.target} 62-byte string literal token limit (sf_emit_slice 64B cap).",
                hint="Use --html-mode canvas (.jjs WASM), --html-mode gui (.jds SDL2), or --to jud for larger payloads.",
            )
        mod.needs_stdlib = True
        mod.functions.append(
            FuncDecl(
                name="main",
                params=[],
                return_type="word",
                body=[
                    Comment(f"Serves HTML document ({builder.title or 'untitled'}) over HTTP/1.1 on 127.0.0.1:{options.http_port}"),
                    VarDecl("srv", Call("http_listen", [IntLit(options.http_port)]), mutable=False),
                    ExprStmt(Call("http_accept_reply", [Var("srv"), IntLit(200), StrLit(compact)])),
                    ExprStmt(Call("http_close", [Var("srv")])),
                    Return(IntLit(0)),
                ],
            )
        )
        return mod

    # Parse any embedded <script> JS functions so they live inside the converted Judecca module!
    script_fns: List[FuncDecl] = []
    for js_code in builder.scripts:
        if js_code.strip():
            js_mod = parse_js(js_code, options)
            mod.consts.extend(js_mod.consts)
            for fn in js_mod.functions:
                if fn.name not in ("main", "draw_ui"):
                    script_fns.append(fn)

    # Locate <body> or root
    body_node = builder.root
    def _find_tag(n: DomNode, target: str) -> Optional[DomNode]:
        if n.tag == target:
            return n
        for c in n.children:
            found = _find_tag(c, target)
            if found:
                return found
        return None

    found_body = _find_tag(builder.root, "body")
    if found_body:
        body_node = found_body

    body_styles = _compute_styles(body_node, sheet)
    bg_rgb = parse_css_color(body_styles.get("background-color") or body_styles.get("background", "")) or 0x0B1020

    boxes: List[RenderBox] = []
    _layout_tree(body_node, sheet, 0, 0, options.canvas_width, options.canvas_height, boxes)

    use_web = (mode == "canvas") or (options.target == "jjs")
    clear_fn = "web_clear" if use_web else "gui_clear"
    rect_fn = "web_rect" if use_web else "gui_rect"
    num_fn = "web_text" if use_web else "gui_num"

    draw_body: List[Stmt] = [
        Comment(f"HTML document: {builder.title or 'page'} ({len(boxes)} rendered elements)"),
        ExprStmt(Call(clear_fn, [IntLit(bg_rgb, hex_hint=True)])),
    ]

    for b in boxes[:64]:
        draw_body.append(Comment(f"<{b.tag}> {b.label}"))
        if b.border_rgb is not None and b.border_w > 0:
            draw_body.append(
                ExprStmt(
                    Call(
                        rect_fn,
                        [
                            IntLit(max(0, b.x - b.border_w)),
                            IntLit(max(0, b.y - b.border_w)),
                            IntLit(b.w + b.border_w * 2),
                            IntLit(b.h + b.border_w * 2),
                            IntLit(b.border_rgb, hex_hint=True),
                        ],
                    )
                )
            )
        if b.bg_rgb is not None:
            draw_body.append(
                ExprStmt(
                    Call(
                        rect_fn,
                        [IntLit(max(0, b.x)), IntLit(max(0, b.y)), IntLit(max(1, b.w)), IntLit(max(1, b.h)), IntLit(b.bg_rgb, hex_hint=True)],
                    )
                )
            )
        if b.number_val is not None:
            tx = max(0, b.x + 10)
            ty = max(0, b.y + min(22, max(6, b.h // 2)))
            draw_body.append(
                ExprStmt(Call(num_fn, [IntLit(tx), IntLit(ty), IntLit(b.number_val), IntLit(b.fg_rgb, hex_hint=True)]))
            )

    draw_body.append(Return(IntLit(len(boxes))))
    mod.functions.extend(script_fns)
    mod.functions.append(FuncDecl("draw_ui", [], "word", draw_body))

    if use_web:
        mod.is_web_module = True
        mod.functions.append(
            FuncDecl(
                "main",
                [],
                "word",
                [
                    VarDecl("rendered", Call("draw_ui", []), mutable=False),
                    ExprStmt(Call("web_log", [Var("rendered")])),
                    Return(Var("rendered")),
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
                            VarDecl("_rendered", Call("draw_ui", []), mutable=False),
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
