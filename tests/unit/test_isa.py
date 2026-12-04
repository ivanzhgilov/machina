from pathlib import Path
from unittest import TestCase

from machina.isa import Instruction, Mode, Opcode, Operand, decode


class InstructionFormatTests(TestCase):
    def test_cat_binary_listing(self) -> None:
        r0 = Operand(Mode.REGISTER, 0)
        instructions = (
            Instruction(Opcode.IN, (r0,), 4, port=0),
            Instruction(Opcode.CMP, (r0, Operand.immediate(0)), 4),
            Instruction(Opcode.BEQ, displacement=8),
            Instruction(Opcode.OUT, (r0,), 4, port=1),
            Instruction(Opcode.JMP, displacement=-20),
            Instruction(Opcode.HALT),
        )
        image = (Path(__file__).resolve().parents[2] / "examples/cat.bin").read_bytes()
        self.assertEqual(image, bytes(4) + b"".join(item.encode() for item in instructions))
        offset = 4
        for expected in instructions:
            actual, offset = decode(image, offset)
            self.assertEqual(actual, expected)
        self.assertEqual(offset, len(image))

    def test_operand_encodings(self) -> None:
        cases = (
            (
                "3A 40 78 56 34 12 E0 2A",
                Instruction(
                    Opcode.CMP, (Operand(Mode.ABSOLUTE, value=0x12345678), Operand.immediate(42)), 4
                ),
            ),
            (
                "05 07 8F FC",
                Instruction(
                    Opcode.MOV, (Operand(Mode.REGISTER, 7), Operand(Mode.DISPLACED, 15, -4)), 2
                ),
            ),
            (
                "04 CE 00",
                Instruction(
                    Opcode.MOV, (Operand(Mode.PREDECREMENT, 14), Operand(Mode.REGISTER)), 1
                ),
            ),
            ("86 FF E0 FF", Instruction(Opcode.OUT, (Operand.immediate(255),), 4, port=255)),
            (
                "3E 02 6E 0F A8 20 00 01 00 00",
                Instruction(
                    Opcode.POLY,
                    (
                        Operand(Mode.INDIRECT, 14),
                        Operand(Mode.REGISTER, 15),
                        Operand(Mode.POSTINCREMENT, 8),
                        Operand.immediate(256),
                    ),
                    4,
                ),
            ),
            ("60", Instruction(Opcode.RET)),
            ("5C FF FF FF 7F", Instruction(Opcode.CALL, displacement=2**31 - 1)),
            ("40 00 00 00 80", Instruction(Opcode.JMP, displacement=-(2**31))),
        )
        for hexcode, instruction in cases:
            with self.subTest(hexcode=hexcode):
                code = bytes.fromhex(hexcode)
                self.assertEqual(instruction.encode(), code)
                self.assertEqual(decode(code), (instruction, len(code)))
                for end in range(len(code)):
                    with self.assertRaises(ValueError):
                        decode(code[:end])

    def test_signed_immediates_preserve_bit_pattern(self) -> None:
        for width in (1, 2, 4):
            operand = Operand.immediate(-1)
            instruction = Instruction(Opcode.ADD, (Operand(Mode.REGISTER), operand), width)
            code = instruction.encode()
            self.assertEqual(code[2:], b"\x20" + b"\xff" * width)
            decoded, _ = decode(code)
            self.assertEqual(decoded.encode(), code)
            self.assertEqual(decoded.operands[1].value, (1 << (8 * width)) - 1)

    def test_invalid_code(self) -> None:
        for hexcode in (
            "00",
            "FF",
            "07 00 01",
            "41 00 00 00 00",
            "80 00 00",
            "3E 00 00 00",
            "3E 01 AF 00 00",
            "04 08 00",
            "06 10 00",
            "06 00 E1 FF",
            "06 60 61",
            "82 00 E0 FF",
            "06 E0 01 00",
        ):
            with self.subTest(hexcode=hexcode), self.assertRaises(ValueError):
                decode(bytes.fromhex(hexcode))
        with self.assertRaises(ValueError):
            decode(b"\xfc", -1)

    def test_reject_out_of_range_fields(self) -> None:
        for operand in (
            Operand(Mode.REGISTER, 16),
            Operand(Mode.INDIRECT, value=2),
            Operand(Mode.ABSOLUTE, value=2**32),
            Operand(Mode.DISPLACED, 1, 128),
            Operand(Mode.DISPLACED, 1, -129),
            Operand.immediate(-129),
            Operand.immediate(256),
            Operand(Mode.SHORT, value=-1),
        ):
            with self.subTest(operand=operand), self.assertRaises(ValueError):
                Instruction(Opcode.MOV, (Operand(Mode.REGISTER), operand), 1).encode()
        for instruction in (
            Instruction(Opcode.JMP, displacement=2**31),
            Instruction(Opcode.IN, (Operand(Mode.REGISTER),), 4, port=256),
            Instruction(Opcode.RET, displacement=0),
            Instruction(Opcode.JMP),
            Instruction(Opcode.POLY, (Operand(Mode.REGISTER),) * 258, 4),
        ):
            with self.subTest(instruction=instruction), self.assertRaises(ValueError):
                instruction.encode()
