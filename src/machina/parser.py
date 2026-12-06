from __future__ import annotations

import ast
import re
from dataclasses import dataclass

BINARY = set("MOV ADD ADC SUB MUL DIV REM CMP".split())
BRANCH = set("JMP BEQ BNE BLT BLE BGT BGE BCC BCS BMI BPL BVC BVS CALL".split())
REGISTERS = {f"R{i}" for i in range(14)} | {"RBP", "RSP"}
PARTS = {f"R{i}{suffix}" for i in range(8) for suffix in "LW"}
SIZES = {"BYTE": 1, "WORD": 2, "DWORD": 4}
RESERVED = (
    BINARY
    | BRANCH
    | REGISTERS
    | PARTS
    | set(
        "HALT RET IN OUT POLY BYTE WORD DWORD SECTION TEXT DATA .ORG SPACE PSTR EQU "
        "IF ELSE ENDIF MACRO ENDM EXTERN GLOBAL".split()
    )
)
NAME = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")
ESCAPE = r"""\\(?:[nrt0\\'"]|x[0-9a-fA-F]{2})"""
TOKEN = re.compile(
    rf"'(?:{ESCAPE}|(?!['\\])[ -~])'"
    rf'|"(?:{ESCAPE}|(?!["\\])[ -~])*"'
    r"|;.*|[ \t]+|0[xX][0-9a-fA-F]+|0[bB][01]+|[0-9]+|[A-Za-z_][A-Za-z_0-9]*"
    r"|\.[A-Za-z]+|[][,:+*()\\-]|."
)


@dataclass(frozen=True)
class Operation:
    operator: str
    left: Expr
    right: Expr | None = None


type Expr = int | str | Operation


@dataclass(frozen=True)
class Register:
    name: str


@dataclass(frozen=True)
class Memory:
    mode: str
    address: Expr
    displacement: Expr = 0
    size: int | None = None


type Argument = Expr | Register | Memory | bytes


@dataclass(frozen=True)
class Statement:
    line: int
    kind: str
    name: str
    arguments: tuple[Argument, ...] = ()
    tokens: tuple[str, ...] = ()


def identifier(token: str) -> str:
    if not NAME.fullmatch(token) or token.upper() in RESERVED:
        raise ValueError(f"expected identifier, got {token!r}")
    return token


class Line:
    def __init__(self, tokens: list[str]) -> None:
        self.tokens = tokens
        self.pos = 0

    def peek(self) -> str:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else ""

    def take(self) -> str:
        token = self.peek()
        if not token:
            raise ValueError("unexpected end of line")
        self.pos += 1
        return token

    def accept(self, token: str) -> bool:
        if self.peek() != token:
            return False
        self.pos += 1
        return True

    def expect(self, token: str) -> None:
        if not self.accept(token):
            raise ValueError(f"expected {token!r}, got {self.peek()!r}")

    def expr(self, minimum: int = 1) -> Expr:
        token = self.take()
        value: Expr
        if token in {"+", "-"}:
            value = Operation(token, self.expr(3))
        elif token == "(":
            value = self.expr()
            self.expect(")")
        elif token.startswith("'") and len(token) >= 3:
            value = ord(ast.literal_eval(token))
        elif token[0].isdigit():
            value = int(token, 0 if token[:2].lower() in {"0b", "0x"} else 10)
        else:
            value = identifier(token)
        priority = {"+": 1, "-": 1, "*": 2}
        while priority.get(self.peek(), 0) >= minimum:
            op = self.take()
            value = Operation(op, value, self.expr(priority[op] + 1))
        return value

    def operand(self) -> Argument:
        name = self.peek().upper()
        if name in REGISTERS | PARTS:
            self.take()
            return Register(name)
        size = SIZES.get(name)
        if size:
            self.take()
        pre = self.tokens[self.pos : self.pos + 2] == ["-", "["]
        if pre:
            self.take()
        if not self.accept("["):
            if size:
                raise ValueError("expected memory operand after size")
            return self.expr()
        base = self.peek().upper()
        if base not in REGISTERS:
            if pre:
                raise ValueError("predecrement requires a base register")
            address = self.expr()
            self.expect("]")
            return Memory("absolute", address, size=size)
        self.take()
        if not pre and self.peek() in {"+", "-"}:
            sign = self.take()
            offset = self.expr()
            self.expect("]")
            return Memory(
                "displaced", base, Operation("-", offset) if sign == "-" else offset, size
            )
        self.expect("]")
        mode = "indirect"
        if pre:
            mode = "predecrement"
        elif self.accept("+"):
            mode = "postincrement"
        return Memory(mode, base, size=size)

    def string(self) -> bytes:
        token = self.take()
        if not token.startswith('"') or len(token) < 2:
            raise ValueError("expected string literal")
        value = str(ast.literal_eval(token)).encode("latin-1")
        if len(value) > 255:
            raise ValueError("string exceeds 255 bytes")
        return value

    def argument(self) -> Argument:
        return self.string() if self.peek().startswith('"') else self.operand()

    def statement(self, number: int) -> Statement:
        spelling = self.take()
        name = spelling.upper()
        args: list[Argument] = []
        kind = "directive"
        if self.accept(":"):
            return Statement(number, "label", identifier(spelling))
        if name in BINARY | BRANCH | {"HALT", "RET", "IN", "OUT", "POLY"}:
            kind = "instruction"
            if name in BRANCH:
                args.append(self.expr())
            elif name not in {"HALT", "RET"}:
                args.append(self.expr() if name in {"IN", "OUT"} else self.operand())
                self.expect(",")
                args.append(self.operand())
                if name == "POLY":
                    self.expect(",")
                    args.append(self.operand())
                    while self.accept(","):
                        args.append(self.operand())
                check_operands(name, args)
        elif name == "SECTION":
            section = self.take().lower()
            if section not in {"text", "data"}:
                raise ValueError("expected section text or data")
            args.append(section)
        elif name in {"GLOBAL", "EXTERN", "MACRO"}:
            args.append(identifier(self.take()))
            if name == "MACRO" and self.peek():
                args.append(identifier(self.take()))
            while self.accept(","):
                args.append(identifier(self.take()))
        elif name == "PSTR":
            args.append(self.string())
        elif name in {"EQU", ".ORG", "SPACE", "IF", "BYTE", "WORD", "DWORD"}:
            if name == "EQU":
                args.append(identifier(self.take()))
                self.expect(",")
            args.append(self.expr())
            if name in SIZES:
                while self.accept(","):
                    args.append(self.expr())
        elif name not in {"ELSE", "ENDIF", "ENDM"}:
            kind = "macro_call"
            name = identifier(spelling)
            if self.peek():
                args.append(self.argument())
                while self.accept(","):
                    args.append(self.argument())
        tokens = tuple(self.tokens) if kind == "macro_call" else ()
        return Statement(number, kind, name, tuple(args), tokens)


def check_operands(name: str, args: list[Argument]) -> None:
    if name in BINARY | {"POLY", "IN"}:
        dest = args[1] if name == "IN" else args[0]
        if not isinstance(dest, Register | Memory):
            raise ValueError("expected register or memory destination")
    if name in BINARY:
        if all(isinstance(arg, Memory) for arg in args):
            raise ValueError("only one memory operand is allowed")
        widths = set()
        for arg in args:
            if isinstance(arg, Register):
                widths.add({"L": 1, "W": 2}.get(arg.name[-1], 4))
            elif isinstance(arg, Memory) and arg.size:
                widths.add(arg.size)
        if len(widths) > 1:
            raise ValueError("operand widths differ")
    else:
        for arg in args:
            if isinstance(arg, Register) and arg.name in PARTS:
                raise ValueError("expected full register")
            if isinstance(arg, Memory) and arg.size not in {None, 4}:
                raise ValueError("expected DWORD memory")
        if name == "POLY":
            if len(args) - 2 > 255:
                raise ValueError("too many coefficients")
            if isinstance(args[0], Memory) and args[0].mode in {"postincrement", "predecrement"}:
                raise ValueError("POLY destination cannot update its base register")


def parse(source: str, filename: str = "<input>") -> list[Statement]:
    statements = []
    blocks: list[tuple[str, int]] = []
    for number, raw in enumerate(source.replace("\r\n", "\n").split("\n"), 1):
        try:
            tokens = []
            for match in TOKEN.finditer(raw):
                token = match[0]
                if token.startswith(";"):
                    break
                if token[0] in " \t":
                    continue
                if token in {"'", '"'}:
                    raise ValueError("invalid quoted literal")
                tokens.append(token)
            if not tokens:
                continue
            head = tokens[0].upper()
            block = blocks[-1][0] if blocks else ""
            if block == "MACRO" and head != "ENDM":
                if head == "MACRO":
                    raise ValueError("nested macro definition")
                for i, token in enumerate(tokens):
                    if token == "\\":
                        identifier(tokens[i + 1] if i + 1 < len(tokens) else "")
                statements.append(Statement(number, "template", "", tuple(tokens)))
                continue
            line = Line(tokens)
            statement = line.statement(number)
            if line.peek():
                raise ValueError(f"unexpected token {line.peek()!r}")
            if head in {"IF", "MACRO"}:
                if head == "MACRO" and blocks:
                    raise ValueError("macro definition must be at module level")
                blocks.append((head, number))
            elif head == "ELSE" and block == "IF":
                blocks[-1] = ("ELSE", blocks[-1][1])
            elif (head == "ENDIF" and block in {"IF", "ELSE"}) or (
                head == "ENDM" and block == "MACRO"
            ):
                blocks.pop()
            elif head in {"ELSE", "ENDIF", "ENDM"}:
                raise ValueError(f"unexpected {head}")
            statements.append(statement)
        except ValueError as error:
            raise ValueError(f"{filename}:{number}: {error}") from error
    if blocks:
        block, number = blocks[-1]
        raise ValueError(f"{filename}:{number}: unclosed {block} block")
    return statements
