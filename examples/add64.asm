; Read two little-endian 64-bit words and write their sum modulo 2^64.
; Propagate carry from the low 32-bit addition into the high addition.

section data
operands:
    space 16

section text
global _start

_start:
    MOV R0, operands
    MOV R1, 16
read_byte:
    IN 0, R2
    MOV [R0]+, R2L
    SUB R1, 1
    BNE read_byte

    MOV R0, [operands]
    MOV R1, [operands + 4]
    ADD R0, [operands + 8]
    ADC R1, [operands + 12]
    MOV [operands], R0
    MOV [operands + 4], R1

    MOV R0, operands
    MOV R1, 8
write_byte:
    MOV R2, 0
    MOV R2L, [R0]+
    OUT 1, R2
    SUB R1, 1
    BNE write_byte
    HALT
