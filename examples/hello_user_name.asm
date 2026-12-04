; Prompt for a name and read until LF, keeping the first 255 bytes.
; Store the name as a Pascal string and print a greeting.

section data
prompt:
    pstr "What is your name?\n"
greeting:
    pstr "Hello, "
name:
    space 256

section text
global _start
extern print_pstr

_start:
    MOV R0, prompt
    CALL print_pstr
    MOV R3, name + 1
    MOV R4, 0
read_name:
    IN 0, R1
    CMP R1, '\n'
    BEQ greet
    CMP R4, 255
    BEQ read_name
    MOV [R3]+, R1L
    ADD R4, 1
    JMP read_name
greet:
    MOV [name], R4L
    MOV R0, greeting
    CALL print_pstr
    MOV R0, name
    CALL print_pstr
    MOV R0, '!'
    OUT 1, R0
    HALT
