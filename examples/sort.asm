; Read a count and that many signed decimal lines.
; Sort by insertion and print the numbers in ascending order, one per line.

section data
values:
    space 1020

section text
global _start
extern read_i32, decimal_pstr, print_pstr, invalid_input

_start:
    CALL read_i32
    CMP R0, 0
    BLT invalid_input
    CMP R0, 255
    BGT invalid_input
    MOV R4, values
    MOV R5, R0
read_value:
    CMP R5, 0
    BEQ output
    CALL read_i32
    ; Insert into the sorted prefix [values, R4).
    MOV R6, R4
shift:
    CMP R6, values
    BEQ insert
    MOV R7, [R6 - 4]
    CMP R7, R0
    BLE insert
    MOV [R6], R7
    SUB R6, 4
    JMP shift
insert:
    MOV [R6], R0
    ADD R4, 4
    SUB R5, 1
    JMP read_value
output:
    MOV R6, values
next_value:
    CMP R6, R4
    BEQ done
    MOV R0, [R6]+
    CALL decimal_pstr
    CALL print_pstr
    MOV R0, '\n'
    OUT 1, R0
    JMP next_value
done:
    HALT
