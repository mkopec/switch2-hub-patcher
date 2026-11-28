; RTD2142 bank 5: add 2560x1440 @ 60 Hz to the EDID the converter gives the
; source, when the monitor only lists faster 1440p timings.
;
; The converter copies the monitor's EDID into its own buffer (XDATA, one per
; port), trims it to the buffer size and fixes the base checksum. Each of the
; three finalisers (bank 2 A340 / EA29, bank 5 A3xx: one per output) ends with
; the final store "?C?CSTOPTR" (20FF) through the generic pointer R3:R2:R1.
; The hooks replace that store with a stub that does the store first and then
; calls edid_fix with the same pointer, so the EDID is complete here.
;
; Rule (same as the reference model in the tests): a DTD in the base block or
; the CTA block is 2560x1440 at >= 61 Hz, and none is 2560x1440 at 59..61 Hz.
; Then the first free CTA DTD slot (18 zero bytes, ending at or before byte
; 0xFE) gets the monitor maker's own 1440p60 timing (241.71 MHz, H 48/32/80,
; V 3/10/28, H+ V-, taken from the Dell AW3426DWM HDMI EDID) with the image
; size of the faster DTD, and the CTA block checksum (byte 0xFF) is
; recomputed. The base block and its checksum are not touched.
;
; Refresh test without division: X = pclk(10 kHz) * 10000, T = htotal *
; vtotal; >= 61 Hz <=> X >= 61 T, 59..61 Hz <=> 59 T <= X < 61 T.
; Scratch frame on the stack, addressed with @R1 from R0 (frame base).
; Uses register bank 0 conventions; keeps R7 and PSW; the callers are tail
; positions of void functions.
.module rtd2142_edid_1440p60
.area EDID5 (ABS,CODE)

F_T    = 0          ; 6 bytes  htotal * vtotal (little-endian)
F_X    = 6          ; 6 bytes  pclk * 10000
F_K    = 12         ; 6 bytes  k * T (may spill one byte into F_D, unused then)
F_D    = 18         ; 15 bytes copy of the DTD being checked
F_FL   = 33         ; flags: bit 0 faster, bit 1 sixty
F_FREE = 34         ; free CTA slot offset, 0 = none
F_OFF  = 35         ; CTA scan offset
F_SZ   = 36         ; 3 bytes image size of the faster DTD
FRAME  = 39

.org 0xfd80
edid_hook5::                 ; replaces "ljmp 0x20ff" at bank 5 A512
    lcall 0x20ff            ; the original final store
edid_fix::                   ; R3:R2:R1 = generic pointer to the EDID buffer
    cjne r3,#0x01,ef_ret    ; XDATA buffers only
    sjmp ef_go
ef_ret:
    ret
ef_bail:
    ljmp ef_done
ef_go:
    push psw
    mov a,r7
    push acc
    mov dptr,#0x8000        ; hdmi_fix (bank 7, rtd2142_edid_hdmi.asm) first;
    lcall 0x0d36            ; bank 7 trampoline: keeps R1-R3, clobbers R0
    mov a,r1
    mov r3,a                ; R2:R3 = buffer address (R3 = low byte)
    mov a,sp
    inc a
    mov r0,a                ; R0 = frame base
    add a,#FRAME-1
    mov sp,a
    mov a,#F_FL             ; clear flags, free slot, image size
    acall fp
    mov r4,#F_SZ+3-F_FL
    clr a
ef_clr:
    mov @r1,a
    inc r1
    djnz r4,ef_clr
    mov a,#0x7e             ; needs a CTA extension with DTDs
    acall rd
    jz ef_bail
    mov a,#0x80
    acall rd
    cjne a,#0x02,ef_bail
    mov a,#0x82
    acall rd
    clr c
    subb a,#0x04
    jc ef_bail
    mov a,#0x36             ; base block DTDs
    acall dtd
    mov a,#0x48
    acall dtd
    mov a,#0x5a
    acall dtd
    mov a,#0x6c
    acall dtd
    mov a,#0x82             ; CTA DTDs from 0x80 + d
    acall rd
    add a,#0x80
    mov r7,a
    mov a,#F_OFF
    acall fp
    mov a,r7
    mov @r1,a
ef_cta:
    mov a,#F_OFF
    acall fp
    mov a,@r1
    mov r5,a
    clr c
    subb a,#0xee            ; slot must end at or before 0xFE
    jnc ef_decide
    mov a,r5
    acall rd
    mov r6,a
    mov a,r5
    inc a
    acall rd
    orl a,r6
    jz ef_cta_end           ; pixel clock 0: end of the DTD list
    mov a,r5
    acall dtd
    mov a,#F_OFF
    acall fp
    mov a,@r1
    add a,#18
    mov @r1,a
    sjmp ef_cta
ef_cta_end:
    mov r4,#18              ; free only if all 18 bytes are zero
ef_cta_zero:
    mov a,r5
    acall rd
    jnz ef_decide
    inc r5
    djnz r4,ef_cta_zero
    mov a,#F_OFF
    acall fp
    mov a,@r1
    mov r7,a
    mov a,#F_FREE
    acall fp
    mov a,r7
    mov @r1,a
ef_decide:
    mov a,#F_FL
    acall fp
    mov a,@r1
    cjne a,#0x01,ef_done    ; faster seen, no 60 Hz one
    inc r1
    mov a,@r1
    jz ef_done              ; no free slot
    mov r5,a                ; destination offset
    mov r4,#0
ef_write:
    mov a,r4
    mov dptr,#dtd_1440p60
    movc a,@a+dptr
    mov r6,a
    mov a,r5
    acall ptr
    mov a,r6
    movx @dptr,a
    inc r5
    inc r4
    cjne r4,#18,ef_write
    mov a,r5                ; image size at slot + 12..14 = R5 - 6
    add a,#-6
    mov r5,a
    mov a,#F_SZ
    acall fp
    mov r4,#3
ef_size:
    mov a,r5
    acall ptr
    mov a,@r1
    movx @dptr,a
    inc r1
    inc r5
    djnz r4,ef_size
    mov r5,#0x80            ; CTA checksum: 0x80..0xFF sums to 0
    mov r6,#0
ef_sum:
    mov a,r5
    acall rd
    add a,r6
    mov r6,a
    inc r5
    cjne r5,#0xff,ef_sum
    mov a,#0xff
    acall ptr
    clr a
    clr c
    subb a,r6
    movx @dptr,a
ef_done:
    mov a,r0
    dec a
    mov sp,a
    pop acc
    mov r7,a
    pop psw
    ret

; DPTR = buffer + A
ptr:
    add a,r3
    mov dpl,a
    clr a
    addc a,r2
    mov dph,a
    ret
; A = buffer[A]
rd:
    acall ptr
    movx a,@dptr
    ret
; R1 = frame + A
fp:
    add a,r0
    mov r1,a
ret_near:
    ret

; Check the DTD at buffer offset A; set the faster / sixty flags and keep the
; faster DTD's image size. Clobbers A, B, R1, R4-R7, DPTR.
dtd:
    mov r5,a
    mov a,#F_D
    acall fp
    mov r4,#15
dtd_copy:
    mov a,r5
    acall rd
    mov @r1,a
    inc r1
    inc r5
    djnz r4,dtd_copy
    mov a,#F_D
    acall fp
    mov a,@r1               ; pixel clock 0: a display descriptor
    inc r1
    orl a,@r1
    jz ret_near
    inc r1
    mov a,@r1               ; H active low = 0x00 (2560 = 0xA00)
    jnz dtd_ret
    inc r1
    inc r1
    mov a,@r1
    anl a,#0xf0
    cjne a,#0xa0,dtd_ret
    inc r1
    mov a,@r1               ; V active low = 0xA0 (1440 = 0x5A0)
    cjne a,#0xa0,dtd_ret
    inc r1
    inc r1
    mov a,@r1
    anl a,#0xf0
    cjne a,#0x50,dtd_ret
    mov a,#F_D+3            ; R6:R7 = htotal = 0x0A00 + H blank
    acall fp
    mov a,@r1
    mov r7,a
    inc r1
    mov a,@r1
    anl a,#0x0f
    add a,#0x0a
    mov r6,a
    mov a,#F_D+6            ; R4:R5 = vtotal = 0x05A0 + V blank
    acall fp
    mov a,@r1
    add a,#0xa0
    mov r5,a
    inc r1
    mov a,@r1
    anl a,#0x0f
    addc a,#0x05
    mov r4,a
    mov a,#F_T
    acall fp
    acall mul16
    mov a,#F_D              ; R6:R7 = pixel clock, R4:R5 = 10000
    acall fp
    mov a,@r1
    mov r7,a
    inc r1
    mov a,@r1
    mov r6,a
    mov r4,#0x27
    mov r5,#0x10
    mov a,#F_X
    acall fp
    acall mul16
    mov b,#61
    acall kt_cmp            ; C = X < 61 T
    jc dtd_slower
    mov a,#F_FL
    acall fp
    mov a,@r1
    orl a,#0x01
    mov @r1,a
    mov a,#F_D+12           ; keep its image size
    acall fp
    mov r4,#3
dtd_size:
    mov a,@r1
    mov r6,a
    mov a,r1
    add a,#F_SZ-(F_D+12)
    mov r1,a
    mov a,r6
    mov @r1,a
    mov a,r1
    add a,#(F_D+12)-F_SZ+1
    mov r1,a
    djnz r4,dtd_size
    ret
dtd_slower:
    mov b,#59
    acall kt_cmp            ; C = X < 59 T
    jc dtd_ret
    mov a,#F_FL
    acall fp
    mov a,@r1
    orl a,#0x02
    mov @r1,a
dtd_ret:
    ret

; frame[R1..R1+5] = R6:R7 * R4:R5. Clobbers A, B, R1.
mul16:
    mov a,r1
    push acc
    mov b,#6
    clr a
m16_zero:
    mov @r1,a
    inc r1
    djnz b,m16_zero
    pop acc
    push acc
    mov r1,a
    mov a,r7
    mov b,r5
    mul ab
    acall acc_at
    pop acc
    push acc
    inc a
    mov r1,a
    mov a,r6
    mov b,r5
    mul ab
    acall acc_at
    pop acc
    push acc
    inc a
    mov r1,a
    mov a,r7
    mov b,r4
    mul ab
    acall acc_at
    pop acc
    add a,#2
    mov r1,a
    mov a,r6
    mov b,r4
    mul ab
    ; fall through
; frame[R1..R1+3] += B:A (carry propagated over 4 bytes). Clobbers A, R1.
acc_at:
    add a,@r1
    mov @r1,a
    inc r1
    mov a,b
    addc a,@r1
    mov @r1,a
    inc r1
    clr a
    addc a,@r1
    mov @r1,a
    inc r1
    clr a
    addc a,@r1
    mov @r1,a
    ret

; C = 1 if X < B * T (5-byte compare). Clobbers A, B, R1, R4-R7.
kt_cmp:
    mov r4,b
    mov a,#F_K
    acall fp
    mov r5,#6
    clr a
ktc_zero:
    mov @r1,a
    inc r1
    djnz r5,ktc_zero
    mov r5,#0
ktc_mul:
    mov a,#F_T
    add a,r5
    acall fp
    mov a,@r1
    mov b,r4
    mul ab
    mov r6,a
    mov r7,b
    mov a,#F_K
    add a,r5
    acall fp
    mov a,r6
    mov b,r7
    acall acc_at
    inc r5
    cjne r5,#4,ktc_mul
    mov r5,#4
ktc_cmp:
    mov a,#F_X
    add a,r5
    acall fp
    mov a,@r1
    mov r7,a
    mov a,#F_K
    add a,r5
    acall fp
    mov a,r7
    clr c
    subb a,@r1
    jnz ktc_ret             ; first difference from the top decides
    dec r5
    cjne r5,#0xff,ktc_cmp   ; all equal: C = 0
ktc_ret:
    ret

; Dell AW3426DWM's own 2560x1440 @ 60.003 Hz (HDMI EDID DTD 3); bytes 12..14
; (image size) are replaced by the faster DTD's.
dtd_1440p60:
    .db 0x6b,0x5e,0x00,0xa0,0xa0,0xa0,0x29,0x50,0x30,0x20,0x3a,0x00
    .db 0x00,0x00,0x00,0x00,0x00,0x1a
