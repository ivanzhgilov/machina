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

    def test_add64_buffer_and_entry(self) -> None:
        image, listing = translate((EXAMPLES / "add64.asm").read_text(encoding="utf-8"))
        self.assertEqual(image[:20], bytes.fromhex("10000000") + bytes(16))
        self.assertEqual(image[20:27], bytes.fromhex("06 00 20 00000000"))
        self.assertIn("00000010 - 06 00 20 00 00 00 00", listing)
        self.assertIn("26 01 40 0C 00 00 00", listing)

    def test_data_and_forward_reference(self) -> None:
        source = r"""
equ n, 2
section data
    byte -128, 255
    word 0x1234, -1
    dword _start + 1
    pstr "A\xFF"
    space n
section text
_start:
    HALT
"""
        image, _ = translate(source)
        self.assertEqual(image, bytes.fromhex("0F000000 80FF 3412 FFFF 10000000 0241FF 0000 FC"))

    def test_origins_are_relative_to_image_start(self) -> None:
        source = """
section data
    .org 2
    byte 42, 43
section text
    .org 16
_start:
    JMP done
section data
    byte done
section text
done:
    HALT
"""
        image, listing = translate(source)
        self.assertEqual(
            image,
            bytes.fromhex("10000000 0000 2A2B") + bytes(12) + bytes.fromhex("40 01000000 16 FC"),
        )
        self.assertIn("00000010 - 40 01 00 00 00", listing)

    def test_each_section_has_its_own_origin(self) -> None:
        source = """
section text
_start:
    JMP done
    equ base, 2
    .org base
section text
done:
    HALT
    .org 10
section data
    byte _start, done
    .org 12
    byte 42
"""
        image, listing = translate(source)
        self.assertEqual(image, bytes.fromhex("02000000 0000 40 03000000 000000 FC 00 020A2A"))
        self.assertIn("00000002 - 40 03 00 00 00", listing)
        self.assertIn("0000000A - FC", listing)

    def test_invalid_origins(self) -> None:
        with self.assertRaisesRegex(ValueError, "only once"):
            translate("section text\n.org 0\n_start:\nHALT\n.org 16")
        with self.assertRaisesRegex(ValueError, "overlaps"):
            translate("section data\ndword 42\nsection text\n.org 3\n_start:\nHALT")

    def test_invalid_data(self) -> None:
        for body in ("byte 256", "word -32769", "space -1", ".org -1", "HALT", "_start:"):
            with self.subTest(body=body), self.assertRaisesRegex(ValueError, "demo.asm:3:"):
                translate(f"section data\nbyte 1\n{body}\nsection text\n_start:\nHALT", "demo.asm")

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
