import argparse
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


def section_origins(statements: list[Statement], filename: str) -> dict[int, tuple[int, int]]:
    origins: dict[int, tuple[int, int]] = {}
    constants: dict[str, int] = {}
    section_line = 0
    for stmt in statements:
        if stmt.kind != "directive":
            continue
        try:
            if stmt.name == "SECTION":
                section_line = stmt.line
            elif stmt.name == "EQU":
                constants[str(stmt.arguments[0])], _ = evaluate(stmt.arguments[1], constants)
            elif stmt.name == ".ORG":
                if not section_line:
                    raise ValueError(".org outside a section")
                if section_line in origins:
                    raise ValueError(".org is allowed only once per section")
                target, _ = evaluate(stmt.arguments[0], constants)
                if not 0 <= target < 2**32:
                    raise ValueError(".org address exceeds 32-bit range")
                origins[section_line] = target, stmt.line
        except ValueError as error:
            raise ValueError(f"{filename}:{stmt.line}: {error}") from error
    return origins


def translate(source: str, filename: str = "<input>") -> tuple[bytes, str]:
    constants: dict[str, int] = {}
    labels: dict[str, int] = {}
    exports: dict[str, int] = {}
    statements = parse(source, filename)
    origins = section_origins(statements, filename)
    placeholders = {stmt.name: 0 for stmt in statements if stmt.kind == "label"}
    entries: list[tuple[int, Statement, int]] = []
    address = 0
    section = ""
    for stmt in statements:
        try:
            if stmt.kind == "label" or (stmt.kind == "directive" and stmt.name == "EQU"):
                name = stmt.name if stmt.kind == "label" else str(stmt.arguments[0])
                if name in labels or name in constants:
                    raise ValueError(f"duplicate symbol {name}")
                if stmt.kind == "label":
                    if not section:
                        raise ValueError("label outside a section")
                    if name == "_start" and section != "text":
                        raise ValueError("_start must be in section text")
                    if address >= 2**32:
                        raise ValueError("label exceeds 32-bit address space")
                    labels[name] = address
                else:
                    constants[name], _ = evaluate(stmt.arguments[1], constants)
                continue
            if stmt.kind == "directive" and stmt.name == "GLOBAL":
                exports.update((str(name), stmt.line) for name in stmt.arguments)
                continue
            if stmt.kind == "directive" and stmt.name == "SECTION":
                section = str(stmt.arguments[0])
                if stmt.line in origins:
                    target, line = origins[stmt.line]
                    if target < address:
                        raise ValueError(f".org on line {line} overlaps previously placed bytes")
                    address = target
                continue
            if stmt.kind == "directive" and stmt.name == ".ORG":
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
            if address + length > 2**32:
                raise ValueError("image exceeds 32-bit address space")
            if length:
                entries.append((address, stmt, length))
                address += length
        except ValueError as error:
            raise ValueError(f"{filename}:{stmt.line}: {error}") from error

    for name, line in exports.items():
        if name not in labels:
            raise ValueError(f"{filename}:{line}: undefined global label {name}")
    if "_start" not in labels:
        raise ValueError(f"{filename}: missing entry label _start")
    image = bytearray(labels["_start"].to_bytes(4, "little"))
    listing = []
    lines = source.split("\n")
    for address, stmt, length in entries:
        try:
            if stmt.kind == "instruction":
                data = instruction(stmt, constants, labels, address + length).encode()
            elif stmt.name == "SPACE":
                data = bytes(length)
            else:
                data = encode_data(stmt, constants, labels)
        except ValueError as error:
            raise ValueError(f"{filename}:{stmt.line}: {error}") from error
        image.extend(bytes(address + 4 - len(image)))
        image.extend(data)
        listing.append(
            f"{address:08X} - {data.hex(' ').upper():<17} - {lines[stmt.line - 1].strip()}\n"
        )
    return bytes(image), "".join(listing)


def main() -> None:
    parser = argparse.ArgumentParser(description="Assemble a Machina module")
    parser.add_argument("source", type=Path)
    parser.add_argument("-o", "--output", required=True, type=Path)
    parser.add_argument("--listing", type=Path)
    args = parser.parse_args()
    listing_path = args.listing or args.output.with_suffix(".lst")
    try:
        if len({path.resolve() for path in (args.source, args.output, listing_path)}) != 3:
            raise ValueError("source, binary and listing must have different paths")
        image, listing = translate(args.source.read_text(encoding="utf-8"), str(args.source))
        for path in (args.output, listing_path):
            path.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(image)
        listing_path.write_text(listing, encoding="utf-8")
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
