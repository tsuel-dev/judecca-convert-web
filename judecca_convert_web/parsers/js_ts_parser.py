"""JavaScript & TypeScript -> JIR recursive-descent frontend.

Supports ES6+ JS, TypeScript types/interfaces/enums/classes/generics, arrow functions,
array literals, Math.*, console.log, and HTML5 Canvas 2D (ctx.fillRect/clearRect -> web_rect/gui_rect).
"""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from ..ir import (
    ArrayDecl,
    ArrayLit,
    Assign,
    AugAssign,
    BinOp,
    BoolLit,
    Break,
    Call,
    ConstDecl,
    Continue,
    ConvertOptions,
    DoWhile,
    EnumDef,
    Expr,
    ExprStmt,
    FieldAccess,
    FieldAssign,
    FloatLit,
    FuncDecl,
    If,
    IfExpr,
    Index,
    IndexAssign,
    IntLit,
    Module,
    Param,
    Print,
    Return,
    Stmt,
    StrLit,
    StructDef,
    StructLit,
    Switch,
    UnaryOp,
    Var,
    VarDecl,
    While,
)
from .css_color import parse_css_color
from .lexer_base import TokenStream, parse_int_literal, tokenize

_TS_MODIFIERS = frozenset({"export", "default", "declare", "async", "abstract", "public", "private", "protected", "readonly", "static", "override"})


class JsTsParser:
    def __init__(self, source: str, options: ConvertOptions, is_ts: bool = False):
        self.is_ts = is_ts
        self.opts = options
        self.mod = Module(source_lang="typescript" if is_ts else "javascript", word_width=options.word_width)
        self.ts = TokenStream(
            tokenize(source, backtick_strings=True, single_quote_strings=True, preserve_newlines=True)
        )
        self.class_fields: Dict[str, List[str]] = {}
        self.class_methods: Dict[str, set[str]] = {}
        self.var_types: Dict[str, str] = {}
        self.canvas_fill_rgb: int = 0xFFFFFF
        self.current_class: Optional[str] = None

    def parse(self) -> Module:
        while not self.ts.eof():
            self.ts.skip_newlines()
            if self.ts.eof():
                break
            self._parse_top()
        return self.mod

    def _skip_sep(self) -> None:
        while self.ts.cur().kind == "NL" or self.ts.at(";"):
            self.ts.bump()

    def _at_stmt_end(self) -> bool:
        return self.ts.eof() or self.ts.cur().kind == "NL" or self.ts.at(";") or self.ts.at("}")

    def _skip_ts_type(self) -> str:
        """Consume a TypeScript type annotation (handles generics, arrays, unions, object types)."""
        base = "word"
        if self.ts.at("{"):
            self.ts.skip_balanced("{", "}")
            return "object"
        if self.ts.at("("):
            self.ts.skip_balanced("(", ")")
            if self.ts.match("=>"):
                self._skip_ts_type()
            return "func"
        if self.ts.at("["):
            self.ts.skip_balanced("[", "]")
            return "tuple"
        if self.ts.cur().kind == "IDENT":
            base = self.ts.bump().text
            while self.ts.match(".") and self.ts.cur().kind == "IDENT":
                base = self.ts.bump().text
            if self.ts.at("<"):
                self.ts.skip_generic_args()
        elif self.ts.cur().kind in ("STR", "INT"):
            self.ts.bump()
        while self.ts.match("["):
            self.ts.match("]")
        while self.ts.at_any(("|", "&")):
            self.ts.bump()
            self._skip_ts_type()
        return base

    def _parse_top(self) -> None:
        while self.ts.at_any(("export", "default", "declare", "async", "abstract")):
            self.ts.bump()

        if self.ts.match("import"):
            while not self.ts.eof() and not self.ts.at(";") and self.ts.cur().kind != "NL":
                if self.ts.at("{"):
                    self.ts.skip_balanced("{", "}")
                else:
                    self.ts.bump()
            self._skip_sep()
            return

        if self.ts.match("interface"):
            if self.ts.cur().kind == "IDENT":
                name = self.ts.bump().text
                self.ts.skip_generic_args()
                while not self.ts.eof() and not self.ts.at("{"):
                    self.ts.bump()
                fields = self._parse_interface_fields()
                if fields:
                    self.class_fields[name] = [f for f, _ in fields]
                    self.mod.structs.append(StructDef(name, fields))
            self._skip_sep()
            return

        if self.ts.match("type"):
            while not self.ts.eof() and not self.ts.at(";") and self.ts.cur().kind != "NL":
                if self.ts.at("{"):
                    self.ts.skip_balanced("{", "}")
                else:
                    self.ts.bump()
            self._skip_sep()
            return

        if self.ts.match("enum"):
            self._parse_enum()
            return

        if self.ts.match("class"):
            self._parse_class()
            return

        if self.ts.at("function"):
            self._parse_function()
            return

        # Top-level const / let / var (may also be an arrow function: `const f = (x) => ...`)
        if self.ts.at_any(("const", "let", "var")):
            stmts = self._parse_var_decl(top_level=True)
            self.mod.top_stmts.extend(stmts)
            self._skip_sep()
            return

        stmts = self._parse_stmt()
        self.mod.top_stmts.extend(stmts)
        self._skip_sep()

    def _parse_interface_fields(self) -> List[Tuple[str, str]]:
        fields: List[Tuple[str, str]] = []
        if not self.ts.match("{"):
            return fields
        while not self.ts.eof() and not self.ts.at("}"):
            self.ts.skip_newlines()
            if self.ts.at("}"):
                break
            self.ts.match("readonly")
            if self.ts.cur().kind == "IDENT":
                fn = self.ts.bump().text
                self.ts.match("?")
                fty = "word"
                if self.ts.match(":"):
                    fty = self._skip_ts_type()
                fields.append((fn, fty))
            else:
                self.ts.bump()
            while self.ts.at_any((";", ",")) or self.ts.cur().kind == "NL":
                self.ts.bump()
        self.ts.match("}")
        return fields

    def _parse_enum(self) -> None:
        ename = self.ts.bump().text if self.ts.cur().kind == "IDENT" else "Enum"
        variants: List[Tuple[str, int]] = []
        if self.ts.match("{"):
            next_val = 0
            while not self.ts.eof() and not self.ts.at("}"):
                self.ts.skip_newlines()
                if self.ts.at("}"):
                    break
                if self.ts.cur().kind == "IDENT":
                    vn = self.ts.bump().text
                    if self.ts.match("="):
                        ex = self._expr()
                        if isinstance(ex, IntLit):
                            next_val = ex.value
                    variants.append((vn, next_val))
                    next_val += 1
                    self.ts.match(",")
                else:
                    self.ts.bump()
            self.ts.match("}")
        self.mod.enums.append(EnumDef(ename, variants))
        self._skip_sep()

    def _parse_class(self) -> None:
        cname = self.ts.bump().text if self.ts.cur().kind == "IDENT" else "Class"
        self.ts.skip_generic_args()
        while not self.ts.eof() and not self.ts.at("{"):
            self.ts.bump()

        fields: List[str] = []
        methods: List[FuncDecl] = []
        self.class_methods.setdefault(cname, set())
        prev_cls = self.current_class
        self.current_class = cname

        if self.ts.match("{"):
            while not self.ts.eof() and not self.ts.at("}"):
                self.ts.skip_newlines()
                if self.ts.at("}") or self.ts.match(";"):
                    continue
                is_static = False
                while self.ts.at_any(_TS_MODIFIERS):
                    if self.ts.bump().text == "static":
                        is_static = True
                if self.ts.cur().kind != "IDENT":
                    self.ts.bump()
                    continue
                mname = self.ts.bump().text
                self.ts.skip_generic_args()
                if self.ts.at("("):
                    if mname == "constructor":
                        # Capture `this.x = ...` fields from constructor params/body
                        params = self._parse_params()
                        body = self._parse_block()
                        for p in params:
                            if p.name not in fields:
                                fields.append(p.name)
                        for s in body:
                            if isinstance(s, FieldAssign) and s.target == "self" and s.field_name not in fields:
                                fields.append(s.field_name)
                    else:
                        params = self._parse_params()
                        is_void = False
                        if self.ts.match(":"):
                            rty = self._skip_ts_type()
                            is_void = rty == "void"
                        prev_vt = self.var_types
                        self.var_types = {p.name: p.param_type for p in params}
                        if not is_static:
                            params = [Param("self", cname)] + params
                            self.var_types["self"] = cname
                            self.class_methods[cname].add(mname)
                        body = self._parse_block()
                        self.var_types = prev_vt
                        methods.append(FuncDecl(f"{cname}_{mname}", params, "word", body, is_void=is_void))
                else:
                    if mname not in fields:
                        fields.append(mname)
                    self.ts.match("?")
                    if self.ts.match(":"):
                        self._skip_ts_type()
                    if self.ts.match("="):
                        self._expr()
                    self._skip_sep()
            self.ts.match("}")

        self.current_class = prev_cls
        self.class_fields[cname] = fields
        if fields:
            self.mod.structs.append(StructDef(cname, [(f, "word") for f in fields]))
        self.mod.functions.extend(methods)
        self._skip_sep()

    def _parse_params(self) -> List[Param]:
        params: List[Param] = []
        self.ts.expect("(")
        while not self.ts.eof() and not self.ts.at(")"):
            self.ts.skip_newlines()
            if self.ts.at(")"):
                break
            while self.ts.at_any(_TS_MODIFIERS):
                self.ts.bump()
            self.ts.match("...")
            if self.ts.cur().kind == "IDENT":
                pname = self.ts.bump().text
                self.ts.match("?")
                pty = "word"
                if self.ts.match(":"):
                    pty = self._skip_ts_type()
                if self.ts.match("="):
                    self._expr()
                params.append(Param(pname, pty if pty in self.class_fields else "word"))
            if not self.ts.match(","):
                break
        self.ts.expect(")")
        return params

    def _parse_function(self) -> None:
        self.ts.expect("function")
        self.ts.match("*")
        if self.ts.cur().kind != "IDENT":
            return
        name = self.ts.bump().text
        self.ts.skip_generic_args()
        params = self._parse_params()
        is_void = False
        if self.ts.match(":"):
            rty = self._skip_ts_type()
            is_void = rty == "void"
        prev_vt = self.var_types
        self.var_types = {p.name: p.param_type for p in params}
        body = self._parse_block()
        self.var_types = prev_vt
        self.mod.functions.append(FuncDecl(name=name, params=params, return_type="word", body=body, is_void=is_void))

    def _parse_block(self) -> List[Stmt]:
        stmts: List[Stmt] = []
        self.ts.skip_newlines()
        if not self.ts.match("{"):
            return self._parse_stmt()
        while not self.ts.eof() and not self.ts.at("}"):
            self.ts.skip_newlines()
            if self.ts.at("}"):
                break
            stmts.extend(self._parse_stmt())
            self._skip_sep()
        self.ts.match("}")
        return stmts

    def _try_parse_arrow_fn(self, name: str) -> Optional[FuncDecl]:
        """Try parsing `(...) [: ret] => { ... } | expr` or `x => expr`."""
        saved = self.ts.pos
        self.ts.match("async")
        params: List[Param] = []
        if self.ts.at("("):
            params = self._parse_params()
            is_void = False
            if self.ts.match(":"):
                rty = self._skip_ts_type()
                is_void = rty == "void"
            if not self.ts.match("=>"):
                self.ts.pos = saved
                return None
        elif self.ts.cur().kind == "IDENT" and self.ts.peek().text == "=>":
            params = [Param(self.ts.bump().text, "word")]
            self.ts.bump()
            is_void = False
        else:
            self.ts.pos = saved
            return None

        prev_vt = self.var_types
        self.var_types = {p.name: p.param_type for p in params}
        if self.ts.at("{"):
            body = self._parse_block()
        else:
            body = [Return(self._expr())]
        self.var_types = prev_vt
        return FuncDecl(name=name, params=params, return_type="word", body=body, is_void=is_void)

    def _parse_var_decl(self, top_level: bool = False, expect_sep: bool = True) -> List[Stmt]:
        kw = self.ts.bump().text  # const | let | var
        out: List[Stmt] = []
        while not self.ts.eof():
            if self.ts.cur().kind != "IDENT":
                break
            name = self.ts.bump().text
            ty = "word"
            if self.ts.match(":"):
                ty = self._skip_ts_type()
            if self.ts.match("="):
                # Arrow function assigned to const/let -> hoist to top-level FuncDecl!
                arrow = self._try_parse_arrow_fn(name)
                if arrow is not None:
                    self.mod.functions.append(arrow)
                else:
                    val = self._expr()
                    if isinstance(val, StructLit):
                        self.var_types[name] = val.struct_name
                    elif ty in self.class_fields:
                        self.var_types[name] = ty
                    if top_level and kw == "const" and isinstance(val, (IntLit, UnaryOp, BinOp)):
                        self.mod.consts.append(ConstDecl(name, val))
                    elif isinstance(val, ArrayLit):
                        out.append(ArrayDecl(name, val.elements, len(val.elements)))
                    else:
                        out.append(VarDecl(name, val, mutable=(kw != "const")))
            else:
                out.append(VarDecl(name, IntLit(0), mutable=True))
            if not self.ts.match(","):
                break
        if expect_sep:
            self.ts.match(";")
        return out

    def _parse_stmt(self) -> List[Stmt]:
        if self.ts.match(";"):
            return []
        if self.ts.at("{"):
            return self._parse_block()

        if self.ts.at_any(("const", "let", "var")):
            return self._parse_var_decl(top_level=False)

        if self.ts.match("return"):
            if self._at_stmt_end():
                self.ts.match(";")
                return [Return(IntLit(0))]
            ex = self._expr()
            self.ts.match(";")
            return [Return(ex)]

        if self.ts.match("break"):
            self.ts.match(";")
            return [Break()]

        if self.ts.match("continue"):
            self.ts.match(";")
            return [Continue()]

        if self.ts.match("if"):
            return [self._parse_if()]

        if self.ts.match("while"):
            self.ts.expect("(")
            cond = self._expr()
            self.ts.expect(")")
            return [While(cond=cond, body=self._parse_block())]

        if self.ts.match("do"):
            body = self._parse_block()
            self.ts.expect("while")
            self.ts.expect("(")
            cond = self._expr()
            self.ts.expect(")")
            self.ts.match(";")
            return [DoWhile(body=body, cond=cond)]

        if self.ts.match("for"):
            return self._parse_for()

        if self.ts.match("switch"):
            return [self._parse_switch()]

        if self.ts.at("function"):
            self._parse_function()
            return []

        stmts = self._parse_expr_or_assign()
        self.ts.match(";")
        return stmts

    def _parse_if(self) -> If:
        self.ts.expect("(")
        cond = self._expr()
        self.ts.expect(")")
        then_b = self._parse_block()
        elifs: List[Tuple[Expr, List[Stmt]]] = []
        else_b: List[Stmt] = []
        self.ts.skip_newlines()
        while self.ts.match("else"):
            self.ts.skip_newlines()
            if self.ts.match("if"):
                self.ts.expect("(")
                ec = self._expr()
                self.ts.expect(")")
                eb = self._parse_block()
                elifs.append((ec, eb))
            else:
                else_b = self._parse_block()
                break
            self.ts.skip_newlines()
        return If(cond=cond, then_body=then_b, elifs=elifs, else_body=else_b)

    def _parse_for(self) -> List[Stmt]:
        self.ts.expect("(")
        init_s: List[Stmt] = []
        if not self.ts.at(";"):
            if self.ts.at_any(("let", "var", "const")):
                init_s = self._parse_var_decl(top_level=False, expect_sep=False)
            else:
                init_s = self._parse_expr_or_assign()
        self.ts.match(";")
        cond: Expr = BoolLit(True)
        if not self.ts.at(";"):
            cond = self._expr()
        self.ts.match(";")
        step_s: List[Stmt] = []
        if not self.ts.at(")"):
            step_s = self._parse_expr_or_assign()
            while self.ts.match(","):
                step_s.extend(self._parse_expr_or_assign())
        self.ts.expect(")")
        body = self._parse_block()
        return init_s + [While(cond=cond, body=body, step=step_s)]

    def _parse_switch(self) -> Switch:
        self.ts.expect("(")
        expr = self._expr()
        self.ts.expect(")")
        cases: List[Tuple[List[Expr], List[Stmt]]] = []
        default_b: List[Stmt] = []
        self.ts.expect("{")
        while not self.ts.eof() and not self.ts.at("}"):
            self.ts.skip_newlines()
            if self.ts.at("}"):
                break
            if self.ts.match("case"):
                vals = [self._expr()]
                self.ts.expect(":")
                self.ts.skip_newlines()
                while self.ts.match("case"):
                    vals.append(self._expr())
                    self.ts.expect(":")
                    self.ts.skip_newlines()
                body: List[Stmt] = []
                while not self.ts.eof() and not self.ts.at_any(("case", "default", "}")):
                    self.ts.skip_newlines()
                    if self.ts.at_any(("case", "default", "}")):
                        break
                    body.extend(self._parse_stmt())
                    self._skip_sep()
                cases.append((vals, body))
            elif self.ts.match("default"):
                self.ts.expect(":")
                while not self.ts.eof() and not self.ts.at_any(("case", "default", "}")):
                    self.ts.skip_newlines()
                    if self.ts.at_any(("case", "default", "}")):
                        break
                    default_b.extend(self._parse_stmt())
                    self._skip_sep()
            else:
                self.ts.bump()
        self.ts.match("}")
        return Switch(expr=expr, cases=cases, default_body=default_b)

    def _parse_expr_or_assign(self) -> List[Stmt]:
        if self.ts.at_any(("++", "--")):
            op = "+" if self.ts.bump().text == "++" else "-"
            if self.ts.cur().kind == "IDENT":
                return [AugAssign(self.ts.bump().text, op, IntLit(1))]

        lhs = self._expr()

        if self.ts.at_any(("++", "--")):
            op = "+" if self.ts.bump().text == "++" else "-"
            if isinstance(lhs, Var):
                return [AugAssign(lhs.name, op, IntLit(1))]

        if self.ts.match("="):
            rhs = self._expr()
            # Track Canvas 2D `ctx.fillStyle = "#38bdf8"`
            if isinstance(lhs, FieldAccess) and lhs.field_name == "fillStyle":
                if isinstance(rhs, StrLit):
                    rgb = parse_css_color(rhs.value)
                    if rgb is not None:
                        self.canvas_fill_rgb = rgb
                elif isinstance(rhs, IntLit):
                    self.canvas_fill_rgb = rhs.value
                return []
            if isinstance(lhs, Var):
                return [Assign(lhs.name, rhs)]
            if isinstance(lhs, Index) and isinstance(lhs.target, Var):
                return [IndexAssign(lhs.target.name, lhs.index, rhs)]
            if isinstance(lhs, FieldAccess) and isinstance(lhs.target, Var):
                return [FieldAssign(lhs.target.name, lhs.field_name, rhs)]
            return [ExprStmt(rhs)]

        aug_ops = {
            "+=": "+", "-=": "-", "*=": "*", "/=": "/", "%=": "%",
            "&=": "&", "|=": "|", "^=": "^", "<<=": "<<", ">>=": ">>", "**=": "**",
        }
        if self.ts.cur().text in aug_ops:
            op = aug_ops[self.ts.bump().text]
            rhs = self._expr()
            if isinstance(lhs, Var):
                if op == "**":
                    return [Assign(lhs.name, BinOp("**", lhs, rhs))]
                return [AugAssign(lhs.name, op, rhs)]
            if isinstance(lhs, Index) and isinstance(lhs.target, Var):
                return [IndexAssign(lhs.target.name, lhs.index, BinOp(op, lhs, rhs))]
            if isinstance(lhs, FieldAccess) and isinstance(lhs.target, Var):
                return [FieldAssign(lhs.target.name, lhs.field_name, BinOp(op, lhs, rhs))]
            return []

        if isinstance(lhs, Call) and lhs.callee == "_js_log":
            return [Print(a) for a in lhs.args] if lhs.args else [Print(IntLit(0))]

        return [ExprStmt(lhs)]

    # --- Expressions ---

    def _expr(self) -> Expr:
        return self._ternary()

    def _ternary(self) -> Expr:
        c = self._nullish()
        if self.ts.match("?"):
            t = self._expr()
            self.ts.expect(":")
            e = self._ternary()
            return IfExpr(c, t, e)
        return c

    def _nullish(self) -> Expr:
        left = self._logor()
        while self.ts.match("??"):
            right = self._logor()
            left = IfExpr(BinOp("!=", left, IntLit(0)), left, right)
        return left

    def _logor(self) -> Expr:
        left = self._logand()
        while self.ts.match("||"):
            left = BinOp("||", left, self._logand())
        return left

    def _logand(self) -> Expr:
        left = self._bitor()
        while self.ts.match("&&"):
            left = BinOp("&&", left, self._bitor())
        return left

    def _bitor(self) -> Expr:
        left = self._bitxor()
        while self.ts.match("|"):
            left = BinOp("|", left, self._bitxor())
        return left

    def _bitxor(self) -> Expr:
        left = self._bitand()
        while self.ts.match("^"):
            left = BinOp("^", left, self._bitand())
        return left

    def _bitand(self) -> Expr:
        left = self._equality()
        while self.ts.match("&"):
            left = BinOp("&", left, self._equality())
        return left

    def _equality(self) -> Expr:
        left = self._relational()
        while self.ts.at_any(("===", "!==", "==", "!=")):
            op = self.ts.bump().text
            op = "==" if op in ("===", "==") else "!="
            left = BinOp(op, left, self._relational())
        return left

    def _relational(self) -> Expr:
        left = self._shift()
        while self.ts.at_any(("<", "<=", ">", ">=")):
            op = self.ts.bump().text
            left = BinOp(op, left, self._shift())
        return left

    def _shift(self) -> Expr:
        left = self._additive()
        while self.ts.at_any(("<<", ">>", ">>>")):
            op = self.ts.bump().text
            if op == ">>>":
                op = ">>"
            left = BinOp(op, left, self._additive())
        return left

    def _additive(self) -> Expr:
        left = self._multiplicative()
        while self.ts.at_any(("+", "-")):
            op = self.ts.bump().text
            left = BinOp(op, left, self._multiplicative())
        return left

    def _multiplicative(self) -> Expr:
        left = self._power()
        while self.ts.at_any(("*", "/", "%")):
            op = self.ts.bump().text
            left = BinOp(op, left, self._power())
        return left

    def _power(self) -> Expr:
        left = self._as_cast()
        if self.ts.match("**"):
            return BinOp("**", left, self._power())
        return left

    def _as_cast(self) -> Expr:
        expr = self._unary()
        while self.ts.match("as"):
            self._skip_ts_type()
        return expr

    def _unary(self) -> Expr:
        if self.ts.match("!"):
            return UnaryOp("!", self._unary())
        if self.ts.match("-"):
            return UnaryOp("-", self._unary())
        if self.ts.match("+"):
            return UnaryOp("+", self._unary())
        if self.ts.match("~"):
            return UnaryOp("~", self._unary())
        if self.ts.match("await"):
            return self._unary()
        if self.ts.match("new"):
            if self.ts.cur().kind == "IDENT":
                cname = self.ts.bump().text
                self.ts.skip_generic_args()
                args = self._call_args() if self.ts.match("(") else []
                fnames = self.class_fields.get(cname, [])
                pairs = [(fnames[i], args[i]) for i in range(min(len(fnames), len(args)))]
                return StructLit(cname, pairs)
        return self._postfix()

    def _postfix(self) -> Expr:
        expr = self._primary()
        while not self.ts.eof():
            if self.ts.match("["):
                idx = self._expr()
                self.ts.expect("]")
                expr = Index(expr, idx)
            elif self.ts.match(".") or self.ts.match("?."):
                if self.ts.cur().kind == "IDENT":
                    fld = self.ts.bump().text
                    if self.ts.match("("):
                        args = self._call_args()
                        expr = self._resolve_method_call(expr, fld, args)
                    else:
                        if fld == "length":
                            expr = Call("_builtin_len", [expr])
                        else:
                            expr = FieldAccess(expr, fld)
            elif self.ts.match("("):
                args = self._call_args()
                if isinstance(expr, Var):
                    if expr.name in ("Number", "BigInt", "parseInt"):
                        expr = args[0] if args else IntLit(0)
                    else:
                        expr = Call(expr.name, args)
            else:
                break
        return expr

    def _resolve_method_call(self, obj: Expr, method: str, args: List[Expr]) -> Expr:
        if isinstance(obj, Var):
            if obj.name == "console" and method in ("log", "info", "warn", "error"):
                return Call("_js_log", args)
            if obj.name == "Math":
                if method == "abs":
                    return Call("_builtin_abs", args)
                if method == "min":
                    return Call("_builtin_min", args)
                if method == "max":
                    return Call("_builtin_max", args)
                if method == "pow":
                    return Call("_builtin_pow", args)
                if method == "sqrt":
                    return Call("_builtin_sqrt", args)
                if method in ("floor", "trunc", "round", "ceil", "imul"):
                    if method == "imul" and len(args) == 2:
                        return BinOp("*", args[0], args[1])
                    return args[0] if args else IntLit(0)
            # HTML5 Canvas 2D -> Judecca web_rect / gui_rect
            if method == "fillRect" and len(args) == 4:
                fn = "web_rect" if self.opts.target == "jjs" else "gui_rect"
                return Call(fn, args + [IntLit(self.canvas_fill_rgb, hex_hint=True)])
            if method == "clearRect":
                fn = "web_clear" if self.opts.target == "jjs" else "gui_clear"
                return Call(fn, [IntLit(0x0B1020, hex_hint=True)])
            # Class instance method
            ty = self.var_types.get(obj.name)
            if ty and method in self.class_methods.get(ty, set()):
                return Call(f"{ty}_{method}", [obj] + args)
        return Call(method, args)

    def _call_args(self) -> List[Expr]:
        args: List[Expr] = []
        while not self.ts.eof() and not self.ts.at(")"):
            self.ts.skip_newlines()
            if self.ts.at(")"):
                break
            args.append(self._expr())
            self.ts.match(",")
        self.ts.expect(")")
        return args

    def _primary(self) -> Expr:
        t = self.ts.cur()
        if t.kind == "INT":
            self.ts.bump()
            v, is_hex = parse_int_literal(t.text)
            return IntLit(v, hex_hint=is_hex)
        if t.kind == "FLOAT":
            self.ts.bump()
            return FloatLit(float(t.text.replace("_", "")))
        if t.kind == "STR":
            self.ts.bump()
            return StrLit(t.text)
        if t.text == "true":
            self.ts.bump()
            return BoolLit(True)
        if t.text == "false":
            self.ts.bump()
            return BoolLit(False)
        if t.text in ("null", "undefined"):
            self.ts.bump()
            return IntLit(0)
        if t.text == "this":
            self.ts.bump()
            return Var("self")
        if t.text == "(":
            self.ts.bump()
            ex = self._expr()
            self.ts.expect(")")
            return ex
        if t.text == "[":
            self.ts.bump()
            elems: List[Expr] = []
            while not self.ts.eof() and not self.ts.at("]"):
                self.ts.skip_newlines()
                if self.ts.at("]"):
                    break
                elems.append(self._expr())
                self.ts.match(",")
            self.ts.expect("]")
            return ArrayLit(elems)
        if t.text == "{":
            # Object literal `{ x: 1, y: 2 }` -> anonymous StructLit
            self.ts.bump()
            fields: List[Tuple[str, Expr]] = []
            while not self.ts.eof() and not self.ts.at("}"):
                self.ts.skip_newlines()
                if self.ts.at("}"):
                    break
                if self.ts.cur().kind == "IDENT":
                    k = self.ts.bump().text
                    if self.ts.match(":"):
                        v = self._expr()
                    else:
                        v = Var(k)
                    fields.append((k, v))
                    self.ts.match(",")
                else:
                    self.ts.bump()
            self.ts.expect("}")
            return StructLit("_obj", fields)
        if t.kind == "IDENT":
            return Var(self.ts.bump().text)

        self.ts.bump()
        return IntLit(0)


def parse_js(source: str, options: ConvertOptions) -> Module:
    """Parse JavaScript source into JIR."""
    return JsTsParser(source, options, is_ts=False).parse()


def parse_ts(source: str, options: ConvertOptions) -> Module:
    """Parse TypeScript source into JIR."""
    return JsTsParser(source, options, is_ts=True).parse()
