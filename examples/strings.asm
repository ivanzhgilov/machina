; Shared routine for printing a Pascal string through the output port.

equ PORT_OUTPUT, 1

section text
global print_pstr

; R0 points to the length byte. Clobbers R0, R1, R2 and flags.
print_pstr:
    MOV R1, 0
    MOV R1L, [R0]+
    CMP R1, 0
    BEQ done
next_char:
    MOV R2, 0
    MOV R2L, [R0]+
    OUT PORT_OUTPUT, R2
    SUB R1, 1
    BNE next_char
done:
    RET
