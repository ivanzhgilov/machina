from pathlib import Path
from unittest import TestCase

from machina.translator import translate, translate_modules

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"


class TranslatorTests(TestCase):
    def test_expands_macros_before_placing_labels(self) -> None:
        source = r"""
macro Print value
    OUT 1, \value
endm
macro Choose condition, value
    if \condition
        Print \value
    else
        Missing
    endif
endm
section text
_start:
    JMP done
    Choose 2 - 1, 'A'
    Choose 1, [RSP + 3]
done:
    HALT
"""
        image, listing = translate(source)
        self.assertEqual(image, bytes.fromhex("00000000 40 08000000 86 01 E0 41 86 01 8F 03 FC"))
        self.assertIn("OUT 1 , 'A'", listing)
        self.assertIn("OUT 1 , [ RSP + 3 ]", listing)

    def test_macro_string_and_no_arguments(self) -> None:
        source = r"""
macro EmitText value
    pstr \value
endm
macro Stop
    HALT
endm
section data
    EmitText "a,b; c"
section text
_start:
    Stop
"""
        image, _ = translate(source)
        self.assertEqual(image, b"\x07\0\0\0\x06a,b; c\xfc")

    def test_macro_errors(self) -> None:
        start = "section text\n_start:\n"
        for source, message in (
            (start + "Later\nmacro Later\nHALT\nendm", "undefined macro Later"),
            ("macro Put x\nOUT 1, \\x\nendm\n" + start + "Put", "Put expects 1 arguments"),
            ("macro A\nB\nendm\nmacro B\nA\nendm\n" + start + "A", "recursive macro A"),
            ("macro A x, x\nendm\n" + start + "HALT", "duplicate parameter"),
            ("macro A\nOUT 1, \\unknown\nendm\n" + start + "A", "unknown parameter unknown"),
            ("macro A\nif 1\nendm\n" + start + "A", "unclosed IF block"),
        ):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                translate(source, "demo.asm")

    def test_conditional_assembly(self) -> None:
        source = """
equ enabled, -1
section text
_start:
    if enabled
        if 0
            .org missing
            extern unresolved
        else
            equ origin, 4
            JMP done
        endif
    else
        if undefined
            HALT
        endif
        equ origin, 99
    endif
done:
    HALT
    .org origin
"""
        image, listing = translate(source)
        self.assertEqual(image, bytes.fromhex("04000000 00000000 40 00000000 FC"))
        self.assertEqual(
            [line.split(" - ")[-1] for line in listing.splitlines()], ["JMP done", "HALT"]
        )

    def test_conditional_symbols_and_errors(self) -> None:
        prefix = "section text\n_start:\n"
        for body, message in (
            ("if later\nHALT\nendif\nequ later, 1", "3: undefined constant later"),
            ("if _start\nHALT\nendif", "3: undefined constant _start"),
            ("if 0\nhidden:\nendif\nJMP hidden", "6: undefined label hidden"),
        ):
            with self.subTest(body=body), self.assertRaisesRegex(ValueError, f"demo.asm:{message}"):
                translate(prefix + body, "demo.asm")

    def test_links_hello_and_strings_in_either_order(self) -> None:
        hello = ("hello.asm", (EXAMPLES / "hello.asm").read_text(encoding="utf-8"))
        strings = ("strings.asm", (EXAMPLES / "strings.asm").read_text(encoding="utf-8"))
        image, listing = translate_modules([hello, strings])
        self.assertEqual(image[:5], bytes.fromhex("0E000000 0D"))
        self.assertEqual(image[25:30], bytes.fromhex("5C 01000000"))
        self.assertIn("0000001B - 06 01 E0 00", listing)

        image, _ = translate_modules([strings, hello])
        entry = int.from_bytes(image[:4], "little")
        call_address = entry + 7
        displacement = int.from_bytes(
            image[5 + call_address : 9 + call_address], "little", signed=True
        )
        self.assertEqual(call_address + 5 + displacement, 0)

    def test_module_origin_and_external_addresses(self) -> None:
        main = """
section text
_start:
    MOV R0, [value]
    HALT
section data
    dword value + 1
extern value
"""
        library = """
section data
value:
    byte 42
    .org 3
global value
"""
        image, listing = translate_modules([("main.asm", main), ("lib.asm", library)])
        self.assertEqual(image, bytes.fromhex("00000000 06 00 40 0F000000 FC 10000000 000000 2A"))
        self.assertIn("0000000F - 2A", listing)

    def test_linking_errors(self) -> None:
        main = "section text\n_start:\n"
        library = "section text\nglobal work\nwork:\nRET"
        cases = (
            (main + "extern missing\nCALL missing", "unresolved extern missing"),
            (main + "CALL work", "undefined label work"),
            (main + "extern work\nwork:\nHALT", "extern work conflicts"),
            (main + "global work\nwork:\nHALT", "duplicate global label work"),
            (main + "extern private\nCALL private", "unresolved extern private"),
        )
        for source, error in cases:
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                translate_modules([("main.asm", source), ("lib.asm", library + "\nprivate:\nRET")])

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
        with self.assertRaisesRegex(ValueError, "demo.asm:4: undefined constant base"):
            translate(
                "section text\n_start:\nHALT\n.org base\nequ base, 16",
                "demo.asm",
            )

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
