import argparse
from collections.abc import Iterable
from dataclasses import dataclass, replace
from pathlib import Path

from machina.isa import BRANCHES, NO_OPERANDS, PORTS, Instruction, Mode, Opcode, Operand, field
from machina.parser import SIZES, Argument, Memory, Operation, Register, Statement, parse


def evaluate(
    expr: Argument, constants: dict[str, int], labels: dict[str, int] | None = None
) -> tuple[int, bool]:
    if isinstance(expr, int):
        return expr, False
    if isinstance(expr, str):
        if expr in constants:
            return constants[expr], False
        if labels is None:
            raise ValueError(f"undefined constant {expr}")
        if expr not in labels:
            raise ValueError(f"undefined label {expr}")
        return labels[expr], True
    if not isinstance(expr, Operation):
        raise ValueError("expected expression")
    left, left_label = evaluate(expr.left, constants, labels)
    if expr.right is None:
        if expr.operator == "-" and left_label:
            raise ValueError("cannot negate a label")
        return (-left if expr.operator == "-" else left), left_label
    right, right_label = evaluate(expr.right, constants, labels)
    if left_label and right_label:
        raise ValueError("expected at most one label in an address")
    if expr.operator == "+":
        return left + right, left_label or right_label
    if expr.operator == "-" and not right_label:
        return left - right, left_label
    if expr.operator == "*" and not (left_label or right_label):
        return left * right, False
    raise ValueError("expected a label with a constant offset")


def register_number(name: str) -> int:
    if name == "RBP":
        return 14
    if name == "RSP":
        return 15
    return int(name[1:].rstrip("LW"))


def operand(
    arg: Argument, constants: dict[str, int], labels: dict[str, int], sizing: bool
) -> Operand:
    if isinstance(arg, Register):
        return Operand(Mode.REGISTER, register_number(arg.name))
    if isinstance(arg, Memory):
        mode = Mode[arg.mode.upper()]
        if mode == Mode.ABSOLUTE:
            address, is_address = evaluate(arg.address, constants, labels)
            return Operand(mode, value=0 if sizing and is_address else address)
        offset, _ = evaluate(arg.displacement, constants)
        return Operand(mode, register_number(str(arg.address)), offset)
    value, is_address = evaluate(arg, constants, labels)
    if is_address:
        return Operand(Mode.IMMEDIATE, value=0 if sizing else value)
    return Operand.immediate(value)


def instruction(
    stmt: Statement, constants: dict[str, int], labels: dict[str, int], next_pc: int | None = None
) -> Instruction:
    opcode = Opcode[stmt.name]
    args = stmt.arguments
    if opcode in BRANCHES:
        target, _ = evaluate(args[0], constants, labels)
        return Instruction(opcode, displacement=0 if next_pc is None else target - next_pc)
    if opcode in NO_OPERANDS:
        return Instruction(opcode)
    if opcode in PORTS:
        port, _ = evaluate(args[0], constants)
        data = operand(args[1], constants, labels, next_pc is None)
        return Instruction(opcode, (data,), 4, port=port)
    width = 4
    for arg in args:
        if isinstance(arg, Register):
            width = {"L": 1, "W": 2}.get(arg.name[-1], 4)
            break
        if isinstance(arg, Memory) and arg.size:
            width = arg.size
            break
    operands = tuple(operand(arg, constants, labels, next_pc is None) for arg in args)
    return Instruction(opcode, operands, width)


def encode_data(
    stmt: Statement, constants: dict[str, int], labels: dict[str, int], sizing: bool = False
) -> bytes:
    if stmt.name == "PSTR":
        payload = stmt.arguments[0]
        if not isinstance(payload, bytes):
            raise ValueError("expected string literal")
        return bytes([len(payload)]) + payload
    width = SIZES[stmt.name]
    data = bytearray()
    for arg in stmt.arguments:
        value, is_address = evaluate(arg, constants, labels)
        if sizing and is_address:
            value = 0
        data.extend(field(value, width, signed=value < 0))
    return bytes(data)


@dataclass
class Module:
    filename: str
    lines: list[str]
    constants: dict[str, int]
    labels: dict[str, int]
    exports: dict[str, int]
    imports: dict[str, int]
    entries: list[tuple[int, Statement, int]]
    size: int


def expand_macro(
    call: Statement, parameters: tuple[str, ...], body: list[Statement]
) -> list[Statement]:
    if len(call.arguments) != len(parameters):
        raise ValueError(
            f"{call.name} expects {len(parameters)} arguments, got {len(call.arguments)}"
        )
    arguments: list[list[str]] = [[] for _ in parameters]
    index = 0
    for token in call.tokens[1:]:
        if token == ",":
            index += 1
        else:
            arguments[index].append(token)
    values = dict(zip(parameters, arguments, strict=True))
    lines: list[list[str]] = []
    for template in body:
        tokens = iter(template.arguments)
        line: list[str] = []
        for part in tokens:
            if part == "\\":
                name = str(next(tokens))
                if name not in values:
                    raise ValueError(f"unknown parameter {name} in macro {call.name}")
                line.extend(values[name])
            else:
                line.append(str(part))
        lines.append(line)
    expanded = parse("\n".join(" ".join(line) for line in lines), f"macro {call.name}")
    return [replace(stmt, line=call.line, tokens=tuple(lines[stmt.line - 1])) for stmt in expanded]


def select_statements(
    statements: list[Statement], filename: str
) -> tuple[list[Statement], dict[str, int]]:
    selected: list[Statement] = []
    constants: dict[str, int] = {}
    macros: dict[str, tuple[tuple[str, ...], list[Statement]]] = {}

    def select(block: list[Statement], calls: tuple[str, ...] = ()) -> None:
        active = [True]
        pending = iter(block)
        for stmt in pending:
            try:
                if stmt.name == "IF":
                    active.append(active[-1] and bool(evaluate(stmt.arguments[0], constants)[0]))
                elif stmt.name == "ELSE":
                    active[-1] = active[-2] and not active[-1]
                elif stmt.name == "ENDIF":
                    active.pop()
                elif stmt.name == "MACRO":
                    name, *parameters = (str(arg) for arg in stmt.arguments)
                    if name in macros:
                        raise ValueError(f"duplicate macro {name}")
                    if len(set(parameters)) != len(parameters):
                        raise ValueError(f"duplicate parameter in macro {name}")
                    body = []
                    for template in pending:
                        if template.name == "ENDM":
                            break
                        body.append(template)
                    macros[name] = tuple(parameters), body
                elif not active[-1]:
                    continue
                elif stmt.kind == "macro_call":
                    if stmt.name in calls:
                        raise ValueError(f"recursive macro {stmt.name}")
                    if stmt.name not in macros:
                        raise ValueError(f"undefined macro {stmt.name}")
                    macro_parameters, body = macros[stmt.name]
                    expanded = expand_macro(stmt, macro_parameters, body)
                else:
                    if stmt.name == "EQU":
                        name = str(stmt.arguments[0])
                        if name in constants:
                            raise ValueError(f"duplicate symbol {name}")
                        constants[name], _ = evaluate(stmt.arguments[1], constants)
                    selected.append(stmt)
            except ValueError as error:
                raise ValueError(f"{filename}:{stmt.line}: {error}") from error
            if active[-1] and stmt.kind == "macro_call":
                select(expanded, (*calls, stmt.name))

    select(statements)
    return selected, constants


def assemble_module(source: str, filename: str) -> Module:
    constants: dict[str, int] = {}
    labels: dict[str, int] = {}
    exports: dict[str, int] = {}
    statements, constant_values = select_statements(parse(source, filename), filename)
    imports = {
        str(name): stmt.line
        for stmt in statements
        if stmt.kind == "directive" and stmt.name == "EXTERN"
        for name in stmt.arguments
    }
    placeholders = {stmt.name: 0 for stmt in statements if stmt.kind == "label"}
    placeholders.update(dict.fromkeys(imports, 0))
    entries: list[tuple[int, Statement, int]] = []
    section_entries: list[tuple[int, Statement, int]] = []
    section_labels: dict[str, tuple[int, int]] = {}
    section_size = 0
    module_size = 0
    section = ""
    section_line = 0
    origin: tuple[int, int] | None = None

    def place_section() -> None:
        nonlocal module_size
        start, line = origin if origin is not None else (module_size, section_line)
        if start < module_size:
            raise ValueError(f"{filename}:{line}: .org overlaps previously placed bytes")
        if start + section_size > 2**32:
            raise ValueError(f"{filename}:{line}: image exceeds 32-bit address space")
        for name, (offset, label_line) in section_labels.items():
            if start + offset >= 2**32:
                raise ValueError(f"{filename}:{label_line}: label exceeds 32-bit address space")
            labels[name] = start + offset
        entries.extend((start + offset, stmt, length) for offset, stmt, length in section_entries)
        module_size = start + section_size

    for stmt in statements:
        if stmt.kind == "directive" and stmt.name == "SECTION":
            place_section()
            section = str(stmt.arguments[0])
            section_line = stmt.line
            section_size = 0
            section_entries.clear()
            section_labels.clear()
            origin = None
            continue
        try:
            if stmt.kind == "label" or (stmt.kind == "directive" and stmt.name == "EQU"):
                name = stmt.name if stmt.kind == "label" else str(stmt.arguments[0])
                if name in labels or name in section_labels or name in constants:
                    raise ValueError(f"duplicate symbol {name}")
                if stmt.kind == "label":
                    if not section:
                        raise ValueError("label outside a section")
                    if name == "_start" and section != "text":
                        raise ValueError("_start must be in section text")
                    section_labels[name] = section_size, stmt.line
                else:
                    constants[name] = constant_values[name]
                continue
            if stmt.kind == "directive" and stmt.name == "GLOBAL":
                exports.update((str(name), stmt.line) for name in stmt.arguments)
                continue
            if stmt.kind == "directive" and stmt.name == "EXTERN":
                continue
            if stmt.kind == "directive" and stmt.name == ".ORG":
                if not section:
                    raise ValueError(".org outside a section")
                if origin is not None:
                    raise ValueError(".org is allowed only once per section")
                target, _ = evaluate(stmt.arguments[0], constants)
                if not 0 <= target < 2**32:
                    raise ValueError(".org address exceeds 32-bit range")
                origin = target, stmt.line
                continue
            if stmt.kind == "instruction" and section == "text":
                length = len(instruction(stmt, constants, placeholders).encode())
            elif stmt.kind == "directive" and section == "data" and stmt.name == "SPACE":
                length, _ = evaluate(stmt.arguments[0], constants)
                if length < 0:
                    raise ValueError("negative space size")
            elif section == "data" and (stmt.name in SIZES or stmt.name == "PSTR"):
                length = len(encode_data(stmt, constants, placeholders, sizing=True))
            else:
                raise ValueError(f"unsupported statement here: {stmt.name}")
            if length:
                section_entries.append((section_size, stmt, length))
                section_size += length
        except ValueError as error:
            raise ValueError(f"{filename}:{stmt.line}: {error}") from error

    place_section()
    for name, line in exports.items():
        if name not in labels:
            raise ValueError(f"{filename}:{line}: undefined global label {name}")
    for name, line in imports.items():
        if name in labels or name in constants:
            raise ValueError(f"{filename}:{line}: extern {name} conflicts with a local symbol")
    return Module(
        filename, source.split("\n"), constants, labels, exports, imports, entries, module_size
    )


def emit_module(
    module: Module, base: int, labels: dict[str, int], image: bytearray, listing: list[str]
) -> None:
    for offset, stmt, length in module.entries:
        address = base + offset
        try:
            if stmt.kind == "instruction":
                data = instruction(stmt, module.constants, labels, address + length).encode()
            elif stmt.name == "SPACE":
                data = bytes(length)
            else:
                data = encode_data(stmt, module.constants, labels)
        except ValueError as error:
            raise ValueError(f"{module.filename}:{stmt.line}: {error}") from error
        image.extend(bytes(address + 4 - len(image)))
        image.extend(data)
        source = " ".join(stmt.tokens) if stmt.tokens else module.lines[stmt.line - 1].strip()
        listing.append(f"{address:08X} - {data.hex(' ').upper():<17} - {source}\n")


def translate_modules(sources: Iterable[tuple[str, str]]) -> tuple[bytes, str]:
    placed: list[tuple[int, Module]] = []
    exports: dict[str, int] = {}
    entry: int | None = None
    base = 0
    for filename, source in sources:
        module = assemble_module(source, filename)
        if base + module.size > 2**32 or any(
            base + label >= 2**32 for label in module.labels.values()
        ):
            raise ValueError(f"{filename}: image exceeds 32-bit address space")
        for name, line in module.exports.items():
            if name in exports:
                raise ValueError(f"{filename}:{line}: duplicate global label {name}")
            exports[name] = base + module.labels[name]
        if "_start" in module.labels:
            if entry is not None:
                raise ValueError(f"{filename}: multiple definitions of entry label _start")
            entry = base + module.labels["_start"]
        placed.append((base, module))
        base += module.size

    if entry is None:
        filenames = ", ".join(module.filename for _, module in placed)
        raise ValueError(f"{filenames or '<input>'}: missing entry label _start")
    image = bytearray(entry.to_bytes(4, "little"))
    listing: list[str] = []
    for base, module in placed:
        labels = {name: base + offset for name, offset in module.labels.items()}
        for name, line in module.imports.items():
            if name not in exports:
                raise ValueError(f"{module.filename}:{line}: unresolved extern {name}")
            labels[name] = exports[name]
        emit_module(module, base, labels, image, listing)
    return bytes(image), "".join(listing)


def translate(source: str, filename: str = "<input>") -> tuple[bytes, str]:
    return translate_modules([(filename, source)])


def main() -> None:
    parser = argparse.ArgumentParser(description="Assemble and link Machina modules")
    parser.add_argument("sources", nargs="+", type=Path)
    parser.add_argument("-o", "--output", required=True, type=Path)
    parser.add_argument("--listing", type=Path)
    args = parser.parse_args()
    listing_path = args.listing or args.output.with_suffix(".lst")
    try:
        output = args.output.resolve()
        listing_file = listing_path.resolve()
        sources = {path.resolve() for path in args.sources}
        if output == listing_file or output in sources or listing_file in sources:
            raise ValueError("source, binary and listing must have different paths")
        image, listing = translate_modules(
            (str(path), path.read_text(encoding="utf-8")) for path in args.sources
        )
        for path in (args.output, listing_path):
            path.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(image)
        listing_path.write_text(listing, encoding="utf-8")
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
