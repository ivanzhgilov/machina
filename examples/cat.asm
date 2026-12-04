; Copy input tokens until NUL. The terminator is consumed without output.

equ PORT_INPUT, 0
equ PORT_OUTPUT, 1

section text
global _start

_start:
    IN PORT_INPUT, R0
    CMP R0, 0
    BEQ done
    OUT PORT_OUTPUT, R0
    JMP _start
done:
    HALT
