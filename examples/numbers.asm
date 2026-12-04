; Shared routines for signed decimal input and Pascal-string output.
; Invalid or out-of-range decimal lines print -1 and halt the program.

section data
digits:
    space 12

section text
global read_i32, decimal_pstr, invalid_input

; Read a signed decimal line (LF). Result: R0. Scratch: R1-R3.
read_i32:
    MOV R0, 0
    MOV R2, 7
    IN 0, R1
    CMP R1, '-'
    BEQ negative_input
    CMP R1, '+'
    BNE digit
    JMP after_sign
negative_input:
    MOV R2, 8
after_sign:
    IN 0, R1
digit:
    SUB R1, '0'
    CMP R1, 0
    BLT invalid_input
    CMP R1, 9
    BGT invalid_input
    ; Accumulate a negative value so INT_MIN stays representable.
    CMP R0, -214748364
    BLT invalid_input
    BNE accumulate
    CMP R1, R2
    BGT invalid_input
accumulate:
    MUL R0, 10
    SUB R0, R1
    IN 0, R1
    CMP R1, '\n'
    BNE digit
    CMP R2, 8
    BEQ parsed
    MOV R3, 0
    SUB R3, R0
    MOV R0, R3
parsed:
    RET

; R0 = signed integer -> R0 = pointer to temporary decimal pstr. Scratch: R1-R3.
decimal_pstr:
    MOV R1, digits + 12
    MOV R2, R0
    CMP R0, 0
    BLT emit_digit
    MOV R0, 0
    SUB R0, R2
emit_digit:
    MOV R3, R0
    REM R3, 10
    MUL R3, -1
    ADD R3, '0'
    MOV -[R1], R3L
    DIV R0, 10
    CMP R0, 0
    BNE emit_digit
    CMP R2, 0
    BGE prefix
    MOV BYTE -[R1], '-'
prefix:
    MOV R3, digits + 12
    SUB R3, R1
    MOV -[R1], R3L
    MOV R0, R1
    RET

invalid_input:
    MOV R0, '-'
    OUT 1, R0
    MOV R0, '1'
    OUT 1, R0
    HALT
