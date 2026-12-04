from dataclasses import dataclass
from enum import IntEnum


class Opcode(IntEnum):
    MOV = 0x01
    ADD = 0x08
    ADC = 0x09
    SUB = 0x0A
    MUL = 0x0B
    DIV = 0x0C
    REM = 0x0D
    CMP = 0x0E
    POLY = 0x0F
    JMP = 0x10
    BEQ = 0x11
    BNE = 0x12
    BLT = 0x13
    BLE = 0x14
    BGT = 0x15
    BGE = 0x16
    CALL = 0x17
    RET = 0x18
    BCC = 0x19
    BCS = 0x1A
    BMI = 0x1B
    BPL = 0x1C
    BVC = 0x1D
    BVS = 0x1E
    IN = 0x20
    OUT = 0x21
    HALT = 0x3F


class Mode(IntEnum):
    REGISTER = 0
    IMMEDIATE = 1
    ABSOLUTE = 2
    INDIRECT = 3
    DISPLACED = 4
    POSTINCREMENT = 5
    PREDECREMENT = 6
    SHORT = 7

    def payload_size(self, width: int) -> int:
        if self == Mode.IMMEDIATE:
            return width
        if self == Mode.ABSOLUTE:
            return 4
        if self in {Mode.SHORT, Mode.DISPLACED}:
            return 1
        return 0


BRANCHES = {
    Opcode.JMP,
    Opcode.CALL,
    Opcode.BEQ,
    Opcode.BNE,
    Opcode.BLT,
    Opcode.BLE,
    Opcode.BGT,
    Opcode.BGE,
    Opcode.BCC,
    Opcode.BCS,
    Opcode.BMI,
    Opcode.BPL,
    Opcode.BVC,
    Opcode.BVS,
}
NO_OPERANDS = {Opcode.RET, Opcode.HALT}
PORTS = {Opcode.IN, Opcode.OUT}
IMMEDIATES = {Mode.IMMEDIATE, Mode.SHORT}
WIDTHS = (1, 2, 4)


def field(value: int, width: int, signed: bool = False) -> bytes:
    try:
        return value.to_bytes(width, "little", signed=signed)
    except OverflowError as error:
        raise ValueError(f"value {value} does not fit in {width} bytes") from error


@dataclass(frozen=True)
class Operand:
    mode: Mode
    register: int = 0
    value: int = 0

    @classmethod
    def immediate(cls, value: int) -> "Operand":
        return cls(Mode.SHORT if 0 <= value <= 255 else Mode.IMMEDIATE, value=value)

    def check(self, width: int) -> None:
        if width not in WIDTHS:
            raise ValueError("invalid operand width")
        if not 0 <= self.register < 16:
            raise ValueError("invalid register number")
        if self.mode in IMMEDIATES | {Mode.ABSOLUTE} and self.register:
            raise ValueError("unexpected register in descriptor")
        if self.mode == Mode.REGISTER and width != 4 and self.register >= 8:
            raise ValueError("only R0 through R7 have subregisters")

    def encode(self, width: int) -> bytes:
        self.check(width)
        descriptor = (self.mode << 5) | self.register
        length = self.mode.payload_size(width)
        if not length and self.value:
            raise ValueError("unexpected operand payload")
        signed = self.mode == Mode.DISPLACED or (self.mode == Mode.IMMEDIATE and self.value < 0)
        return bytes([descriptor]) + field(self.value, length, signed)


@dataclass(frozen=True)
class Instruction:
    opcode: Opcode
    operands: tuple[Operand, ...] = ()
    width: int | None = None
    port: int | None = None
    displacement: int | None = None

    def check(self) -> None:
        if (self.port is not None) != (self.opcode in PORTS):
            raise ValueError("port field does not match opcode")
        if (self.displacement is not None) != (self.opcode in BRANCHES):
            raise ValueError("branch displacement does not match opcode")
        if self.opcode in BRANCHES | NO_OPERANDS:
            if self.width is not None or self.operands:
                raise ValueError("unexpected width or operand descriptor")
            return
        if self.width not in WIDTHS:
            raise ValueError("expected operand width of 1, 2 or 4 bytes")
        if self.opcode in PORTS | {Opcode.POLY} and self.width != 4:
            raise ValueError("instruction requires DWORD operands")
        if self.opcode == Opcode.POLY:
            if not 1 <= len(self.operands) - 2 <= 255:
                raise ValueError("POLY requires 1 to 255 coefficients")
            if self.operands[0].mode in {Mode.PREDECREMENT, Mode.POSTINCREMENT}:
                raise ValueError("POLY destination cannot update its base register")
        else:
            count = 1 if self.opcode in PORTS else 2
            if len(self.operands) != count:
                raise ValueError(f"{self.opcode.name} requires {count} operand descriptors")
            if count == 2 and all(
                op.mode not in IMMEDIATES | {Mode.REGISTER} for op in self.operands
            ):
                raise ValueError("only one memory operand is allowed")
        if self.opcode != Opcode.OUT and self.operands[0].mode in IMMEDIATES:
            raise ValueError("expected register or memory destination")

    def encode(self) -> bytes:
        self.check()
        size_code = WIDTHS.index(self.width) if self.width is not None else 0
        result = bytearray([(self.opcode << 2) | size_code])
        if self.displacement is not None:
            result.extend(field(self.displacement, 4, signed=True))
        if self.port is not None:
            result.extend(field(self.port, 1))
        if self.opcode == Opcode.POLY:
            result.append(len(self.operands) - 2)
        if self.width is not None:
            for operand in self.operands:
                result.extend(operand.encode(self.width))
        return bytes(result)


def decode(code: bytes, offset: int = 0) -> tuple[Instruction, int]:
    def read(width: int, signed: bool = False) -> int:
        nonlocal offset
        end = offset + width
        if offset < 0 or end > len(code):
            raise ValueError("incomplete instruction")
        value = int.from_bytes(code[offset:end], "little", signed=signed)
        offset = end
        return value

    header = read(1)
    opcode = Opcode(header >> 2)
    size_code = header & 3
    if opcode in BRANCHES | NO_OPERANDS:
        if size_code:
            raise ValueError("reserved size bits")
        delta = read(4, signed=True) if opcode in BRANCHES else None
        return Instruction(opcode, displacement=delta), offset
    if size_code >= len(WIDTHS):
        raise ValueError("reserved operand width")
    width = WIDTHS[size_code]
    port = read(1) if opcode in PORTS else None
    count = 1 if opcode in PORTS else 2
    if opcode == Opcode.POLY:
        count = 2 + read(1)
    operands = []
    for _ in range(count):
        descriptor = read(1)
        if descriptor & 0x10:
            raise ValueError("reserved descriptor bit")
        mode = Mode(descriptor >> 5)
        register = descriptor & 0x0F
        value = read(mode.payload_size(width), signed=mode == Mode.DISPLACED)
        operand = Operand(mode, register, value)
        operand.check(width)
        operands.append(operand)
    instruction = Instruction(opcode, tuple(operands), width, port)
    instruction.check()
    return instruction, offset
