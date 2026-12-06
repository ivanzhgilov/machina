from pathlib import Path
from unittest import TestCase

from machina.translator import translate

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"


class TranslatorTests(TestCase):
    def test_cat_matches_manual_translation(self) -> None:
        image, listing = translate((EXAMPLES / "cat.asm").read_text(encoding="utf-8"))
        self.assertEqual(image, (EXAMPLES / "cat.bin").read_bytes())
        manual = (EXAMPLES / "cat.lst").read_text(encoding="utf-8").splitlines()
        self.assertEqual(listing.splitlines(), [line for line in manual if line.startswith("0")])

    def test_entry_address_and_variable_instruction_lengths(self) -> None:
        source = "equ n, (2 + 3) * 100\nsection text\nHALT\n_start:\nCMP R0, n\nJMP _start"
        image, _ = translate(source)
        self.assertEqual(image, bytes.fromhex("01000000 FC 3A0020F4010000 40F4FFFFFF"))

    def test_operand_widths_and_addressing(self) -> None:
        source = """
section text
_start:
    MOV R7L, [RSP]+
    ADD WORD -[RBP], -1
    ADC R1, [R2 - 128]
    CMP BYTE [end - 1], 42
    IN 0, [R8]
    OUT 1, 'A'
end:
    HALT
"""
        image, _ = translate(source)
        self.assertEqual(
            image[4:],
            bytes.fromhex(
                "04 07 AF  21 CE 20 FF FF  26 01 82 80  38 40 1A000000 E0 2A  82 00 68  86 01 E0 41  FC"
            ),
        )

    def test_forward_address_keeps_full_width(self) -> None:
        image, _ = translate("section text\n_start:\nMOV R0, end\nJMP end\nend:\nHALT")
        self.assertEqual(image[4:], bytes.fromhex("06 00 20 0C000000 40 00000000 FC"))

    def test_poly(self) -> None:
        image, _ = translate("section text\n_start:\nPOLY [R1], R0, [R2]+, 2, 3")
        self.assertEqual(image[4:], bytes.fromhex("3E 03 61 00 A2 E0 02 E0 03"))

    def test_symbol_errors(self) -> None:
        for body, message in (
            ("JMP nowhere", "undefined label nowhere"),
            ("_start:", "duplicate symbol _start"),
            ("equ _start, 1", "duplicate symbol _start"),
            ("IN port, R0", "undefined constant port"),
            ("global unused", "undefined global label unused"),
            ("MOV R0, [R1 + 128]", "value 128 does not fit"),
            ("MOV R0, _start * 2", "expected a label with a constant offset"),
        ):
            with (
                self.subTest(body=body),
                self.assertRaisesRegex(ValueError, f"demo.asm:3: {message}"),
            ):
                translate(f"section text\n_start:\n{body}", "demo.asm")
