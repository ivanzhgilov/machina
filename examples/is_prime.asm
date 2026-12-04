; Read a signed decimal line and test trial divisors up to sqrt(n).
; Output 1 for a prime, 0 for 1 or a composite, and -1 for n < 1.

section text
global _start
extern read_i32, invalid_input

_start:
    CALL read_i32
    CMP R0, 1
    BLT invalid_input
    BEQ composite
    MOV R1, 2
trial:
    ; d > n / d is equivalent to d*d > n and avoids overflow.
    MOV R2, R0
    DIV R2, R1
    CMP R1, R2
    BGT prime
    MOV R2, R0
    REM R2, R1
    CMP R2, 0
    BEQ composite
    ADD R1, 1
    JMP trial
prime:
    MOV R0, '1'
    JMP output
composite:
    MOV R0, '0'
output:
    OUT 1, R0
    HALT
