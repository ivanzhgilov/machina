from pathlib import Path
from unittest import TestCase

from machina.parser import Memory, Operation, Register, parse

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"


class ParserTests(TestCase):
    def test_examples(self) -> None:
        for path in EXAMPLES.glob("*.asm"):
            with self.subTest(path=path.name):
                self.assertTrue(parse(path.read_text(encoding="utf-8"), path.name))

    def test_cat(self) -> None:
        statements = parse((EXAMPLES / "cat.asm").read_text(encoding="utf-8"))
        instructions = [s for s in statements if s.kind == "instruction"]
        self.assertEqual([s.name for s in instructions], ["IN", "CMP", "BEQ", "OUT", "JMP", "HALT"])
        self.assertEqual(instructions[0].arguments, ("PORT_INPUT", Register("R0")))
        self.assertEqual(instructions[2].arguments, ("done",))

    def test_expressions_and_memory(self) -> None:
        move, poly = parse("mov R0w, word [rsp - (4 + 2*3)]\npoly [dst], 2, -[R0], [r0]+")
        delta = Operation("-", Operation("+", 4, Operation("*", 2, 3)))
        self.assertEqual(move.arguments, (Register("R0W"), Memory("displaced", "RSP", delta, 2)))
        self.assertEqual(
            poly.arguments[2:], (Memory("predecrement", "R0"), Memory("postincrement", "R0"))
        )

    def test_literals_and_comments(self) -> None:
        data, text = parse(r"byte ';', ',', '\xFF', 0b11, 0xAB ; end" + "\r\n" + r'pstr "a;\"\n"')
        self.assertEqual(data.arguments, (59, 44, 255, 3, 171))
        self.assertEqual(text.arguments, (b'a;"\n',))
        self.assertEqual(text.line, 2)

    def test_macros_and_conditions(self) -> None:
        source = "macro Put n\n OUT 1, \\n\nendm\nif 1\nPut 'A'\nelse\n.org 8\nendif"
        statements = parse(source)
        self.assertEqual(statements[0].arguments, ("Put", "n"))
        self.assertEqual(statements[1].arguments, ("OUT", "1", ",", "\\", "n"))
        self.assertEqual(statements[4].kind, "macro_call")
        self.assertEqual(statements[4].arguments, (65,))

    def test_errors_with_location(self) -> None:
        for line in (
            "mov [a], [b]",
            "mov r0l, word [a]",
            "in 0, 1",
            "out 0, R0W",
            "poly [r0]+, 3, 4",
            "byte 1+",
            'pstr "bad\\q"',
            "R0:",
            "else",
            "if 1",
            "macro M",
            "mov r0, [r1",
            "jmp end extra",
        ):
            with self.subTest(line=line), self.assertRaisesRegex(ValueError, "demo.asm:2:"):
                parse("\n" + line, "demo.asm")
