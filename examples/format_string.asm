; Format one LF-terminated template followed by signed decimal argument lines.
; Count placeholders, read arguments, then validate before emitting any output.

section data
arguments:
    space 64
arguments_end:
    dword 0
width_hi:
    dword 0
width_error:
    dword 0
pattern:
    space 33

section text
global _start
extern read_i32, decimal_pstr, print_pstr, invalid_input

_start:
    MOV R4, pattern + 1
    MOV R5, 0
read_pattern:
    IN 0, R0
    CMP R0, '\n'
    BEQ count_fields
    CMP R5, 32
    BEQ invalid_input
    MOV [R4]+, R0L
    ADD R5, 1
    JMP read_pattern
count_fields:
    MOV [pattern], R5L
    MOV R5, R4
    MOV R4, pattern + 1
    MOV R7, 0
count_next:
    CMP R4, R5
    BEQ read_arguments
    MOV R0, 0
    MOV R0L, [R4]+
    CMP R0, '%'
    BNE count_next
    MOV R6, R4
    CALL parse_field
    CMP R0, 0
    BNE count_match
    MOV R4, R6
    JMP count_next
count_match:
    ADD R7, 1
    JMP count_next
read_arguments:
    CMP R7, 0
    BEQ literal_template
    MOV R6, arguments
read_argument:
    CALL read_i32
    MOV [R6]+, R0
    SUB R7, 1
    BNE read_argument
    MOV [arguments_end], R6
    ; R7 = 0 validates, R7 = 1 renders.
rewind:
    MOV R4, pattern + 1
    MOV R6, arguments
scan:
    CMP R4, R5
    BEQ end_pass
    MOV R0, 0
    MOV R0L, [R4]+
    CMP R0, '%'
    BNE literal
    CMP R4, R5
    BEQ invalid_input
    MOV R0, 0
    MOV R0L, [R4]
    CMP R0, '%'
    BEQ escaped_percent
    CALL parse_field
    CMP R0, 0
    BEQ invalid_input
    CMP R6, [arguments_end]
    BEQ invalid_input
    MOV R0, [width_error]
    CMP R0, 0
    BNE invalid_input
    CMP R7, 0
    BNE render
    ADD R6, 4
    JMP scan
escaped_percent:
    ADD R4, 1
literal:
    CMP R7, 0
    BEQ scan
    OUT 1, R0
    JMP scan
end_pass:
    CMP R6, [arguments_end]
    BNE invalid_input
    CMP R7, 0
    BNE done
    MOV R7, 1
    JMP rewind
literal_template:
    MOV R0, pattern
    CALL print_pstr
done:
    HALT

render:
    MOV -[RSP], R1
    MOV -[RSP], R2
    MOV R0, [R6]+
    CALL decimal_pstr
    MOV R2, [RSP]+
    MOV R1, [RSP]+
    MOV R3, 0
    MOV R3L, [R0]
subtract_length:
    CALL decrement_width
    SUB R3, 1
    BNE subtract_length
    CMP R2, 1
    BEQ left_align
    CMP R2, 2
    BNE right_align
    ; The minus sign precedes zero padding.
    MOV R3, 0
    MOV R3L, [R0 + 1]
    CMP R3, '-'
    BNE zero_pad
    OUT 1, R3
    MOV R3, 0
    MOV R3L, [R0]+
    SUB R3, 1
    MOV [R0], R3L
zero_pad:
    MOV R2, '0'
    JMP pad_right_aligned
right_align:
    MOV R2, ' '
pad_right_aligned:
    CALL padding
    CALL print_pstr
    JMP scan
left_align:
    MOV -[RSP], R1
    CALL print_pstr
    MOV R1, [RSP]+
    MOV R2, ' '
    CALL padding
    JMP scan

; R1 and width_hi hold an unsigned padding count.
padding:
    MOV R3, [width_hi]
    CMP R3, 0
    BNE pad_byte
    CMP R1, 0
    BEQ return
pad_byte:
    OUT 1, R2
    CALL decrement_width
    JMP padding
decrement_width:
    CMP R1, 0
    BNE decrement_low
    CMP [width_hi], 0
    BEQ return
    SUB [width_hi], 1
decrement_low:
    SUB R1, 1
return:
    RET

; Parse the part following %. Return success in R0, width in width_hi:R1.
; R2 encodes alignment/padding: 0 = right, 1 = left, 2 = right with zeros.
parse_field:
    MOV R1, 0
    MOV R2, 0
    MOV [width_hi], 0
    MOV [width_error], 0
    CMP R4, R5
    BEQ no_field
    MOV R0, 0
    MOV R0L, [R4]+
    CMP R0, '-'
    BEQ set_left
    CMP R0, '0'
    BNE parse_digit
    MOV R2, 2
    JMP parse_digit
set_left:
    MOV R2, 1
next_digit:
    CMP R4, R5
    BEQ no_field
    MOV R0, 0
    MOV R0L, [R4]+
parse_digit:
    CMP R0, 'd'
    BEQ parsed
    SUB R0, '0'
    CMP R0, 0
    BLT no_field
    CMP R0, 9
    BGT no_field
    CMP [width_error], 0
    BNE next_digit
    ; Bound width*10+digit by the maximum signed 64-bit size.
    ; (2^63 - 1) / 10 = 0x0CCCCCCC_CCCCCCCC, remainder 7.
    CMP [width_hi], 0x0CCCCCCC
    BGT width_overflow
    BLT append_digit
    CMP R1, 0
    BGE append_digit
    CMP R1, 0xCCCCCCCC
    BGT width_overflow
    BLT append_digit
    CMP R0, 7
    BGT width_overflow
append_digit:
    ; Compute 2w, 4w, 5w, 10w with carry across the two words.
    MOV R3, R1
    MOV -[RSP], R2
    MOV -[RSP], R0
    MOV R2, [width_hi]
    ADD R1, R1
    ADC [width_hi], R2
    MOV R0, [width_hi]
    ADD R1, R1
    ADC [width_hi], R0
    ADD R1, R3
    ADC [width_hi], R2
    MOV R3, [width_hi]
    ADD R1, R1
    ADC [width_hi], R3
    MOV R0, [RSP]+
    MOV R2, [RSP]+
    ADD R1, R0
    ADC [width_hi], 0
    JMP next_digit
width_overflow:
    MOV [width_error], 1
    JMP next_digit
parsed:
    MOV R0, 1
    RET
no_field:
    MOV R0, 0
    RET
