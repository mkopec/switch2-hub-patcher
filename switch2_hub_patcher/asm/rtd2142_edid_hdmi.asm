; RTD2142 bank 7: give a DisplayPort-style EDID the HDMI deep-colour blocks.
;
; The Switch 2 enables HDR only when the EDID's HDMI Vendor-Specific Data
; Block declares deep colour (DC_30bit). The official dock converts to HDMI, so
; the console normally sees HDMI EDIDs; a DP monitor declares 10 bits per
; colour only in base byte 0x14, and HDR showed as incompatible on the hub's
; DP output (it is available on the HDMI output with the same monitor).
;
; Called by edid_fix (bank 5) through the bank 7 trampoline, before the 1440p60
; rule, with R3:R2:R1 = XDATA pointer to the finished EDID (R3 = 1 checked by
; the caller). Keeps R1-R3; clobbers A, B, R4-R7, DPTR, PSW.
;
; When: a CTA-861 extension exists, the base block is digital with >= 10 bits
; per colour, the data block collection has no HDMI VSDB (OUI 00-0C-03), and
; the last 16 bytes before the CTA checksum (0xEF..0xFE) are zero. Then the
; DTDs move down 16 bytes and two blocks are appended to the data blocks:
;   HDMI VSDB:  PA 1.0.0.0, DC_30bit (+DC_36bit for >= 12 bpc, +DC_Y444 if
;               YCbCr 4:4:4 is listed in base byte 0x18), max TMDS 340 MHz
;   HF-VSDB:    version 1, max TMDS character rate 600 MHz, SCDC present
; The DTD offset (byte 0x82) and the CTA checksum (byte 0xFF) are updated.
.module rtd2142_edid_hdmi
.area EDID7 (ABS,CODE)

.org 0x8000
hdmi_fix::
    mov a,#0x7e             ; CTA extension with a data block collection
    acall rd
    jz h_ret
    mov a,#0x80
    acall rd
    cjne a,#0x02,h_ret
    mov a,#0x82
    acall rd
    mov r6,a
    clr c
    subb a,#0x04
    jc h_ret
    mov a,r6
    add a,#0x80
    mov r6,a                ; R6 = first DTD offset (end of the data blocks)
    clr c
    subb a,#0xef            ; must be able to move [R6..0xEE] down 16
    jnc h_ret
    mov a,#0x14             ; digital, >= 10 bits per colour
    acall rd
    jnb acc.7,h_ret
    anl a,#0x70
    mov r4,a
    clr c
    subb a,#0x30
    jc h_ret
    mov r5,#0x10            ; DC_30bit
    mov a,r4
    clr c
    subb a,#0x40
    jc h_444
    mov r5,#0x30            ; + DC_36bit (>= 12 bpc)
h_444:
    mov a,#0x18             ; YCbCr 4:4:4 listed: + DC_Y444
    acall rd
    jnb acc.3,h_scan_start
    mov a,r5
    orl a,#0x08
    mov r5,a
h_scan_start:
    mov r7,#0x84            ; walk the data blocks: any HDMI VSDB already?
h_scan:
    mov a,r7
    clr c
    subb a,r6
    jnc h_room
    mov a,r7
    acall rd
    mov r4,a                ; block header: tag in 7:5, length in 4:0
    anl a,#0xe0
    cjne a,#0x60,h_next
    mov a,r4
    anl a,#0x1f
    clr c
    subb a,#0x03
    jc h_next
    mov a,r7
    inc a
    acall rd
    cjne a,#0x03,h_next
    mov a,r7
    add a,#2
    acall rd
    cjne a,#0x0c,h_next
    mov a,r7
    add a,#3
    acall rd
    jz h_ret                ; 00-0C-03: HDMI already declared
h_next:
    mov a,r4
    anl a,#0x1f
    inc a
    add a,r7
    jc h_room               ; past 0xFF: stop
    mov r7,a
    sjmp h_scan
h_ret:
    ret
h_room:
    mov r7,#0xef            ; 0xEF..0xFE must be zero
h_zero:
    mov a,r7
    acall rd
    jnz h_ret
    inc r7
    cjne r7,#0xff,h_zero
    mov r7,#0xee            ; move [R6..0xEE] to [R6+16..0xFE], from the top
h_move:
    mov a,r7
    acall rd
    mov r4,a
    mov a,r7
    add a,#16
    acall ptr
    mov a,r4
    movx @dptr,a
    mov a,r7
    xrl a,r6
    jz h_insert
    dec r7
    sjmp h_move
h_insert:
    mov r7,#0               ; write the two blocks at R6
h_write:
    mov a,r7
    mov dptr,#hdmi_blocks
    movc a,@a+dptr
    mov r4,a
    cjne r7,#6,h_put        ; byte 6: the VSDB deep-colour flags
    mov a,r5
    mov r4,a
h_put:
    mov a,r6
    add a,r7
    acall ptr
    mov a,r4
    movx @dptr,a
    inc r7
    cjne r7,#16,h_write
    mov a,r6                ; DTDs now start 16 bytes later
    add a,#16-0x80
    mov r4,a
    mov a,#0x82
    acall ptr
    mov a,r4
    movx @dptr,a
    mov r7,#0x80            ; CTA checksum
    mov r4,#0
h_sum:
    mov a,r7
    acall rd
    add a,r4
    mov r4,a
    inc r7
    cjne r7,#0xff,h_sum
    mov a,#0xff
    acall ptr
    clr a
    clr c
    subb a,r4
    movx @dptr,a
    ret

; DPTR = buffer + A (R2:R1)
ptr:
    add a,r1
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

hdmi_blocks:
    .db 0x67,0x03,0x0c,0x00,0x10,0x00,0x00,0x44   ; HDMI VSDB, flags at +6
    .db 0x67,0xd8,0x5d,0xc4,0x01,0x78,0x80,0x00   ; HF-VSDB
