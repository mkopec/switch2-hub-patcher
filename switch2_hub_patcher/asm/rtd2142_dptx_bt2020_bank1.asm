; RTD2142 bank 1 part of the DP output BT.2020 patch (see rtd2142_dptx_bt2020.asm).
;
; When the colorimetry index (DF2F[6:3]) is 0x0D, the DP output sends colorimetry
; in a VSC SDP built by bank 1 91F2: DB16 = pixel encoding (from DF2D[2:0]) << 4
; | colorimetry from the extended index DF2E through a table (RGB: DF2E 1..6 ->
; 1..6, 6 = BT.2020 RGB; YCbCr: DF2E 8..14 -> 1..7, 7 = BT.2020 YCbCr; else 0).
; The bank 2 part opens that path under PQ/HLG; this part makes the payload say
; BT.2020: the builder's read of DF2E (9241: "mov dptr,#DF2E ; movx a,@dptr")
; returns 6 for RGB (DF2D[2:0] = 0) or 14 for YCbCr 4:2:2/4:4:4/4:2:0 (1..3)
; while input context 1 (E362 bit 1, EOTF DD9F) or context 3 (E36C bit 1, EOTF
; DCDF; the DP output's) has PQ/HLG metadata (EOTF & 7 = 2 or 3).
; DF2E itself is not changed. Leaves DPTR = DF2E; clobbers A and C only.
.module rtd2142_dptx_bt2020_bank1
.area DPTX1 (ABS,CODE)

.org 0xff00
dptx_ext_index::             ; replaces 9241 "mov dptr,#DF2E ; movx a,@dptr"
    mov dptr,#0xe362         ; context 1: flags E362, EOTF DD9F
    movx a,@dptr
    jnb acc.1,ext_ctx3
    mov dptr,#0xdd9f
    acall ext_pq_hlg
    jc ext_force
ext_ctx3:
    mov dptr,#0xe36c         ; context 3 (the DP output): flags E36C, EOTF DCDF
    movx a,@dptr
    jnb acc.1,ext_plain
    mov dptr,#0xdcdf
    acall ext_pq_hlg
    jnc ext_plain
ext_force:
    mov dptr,#0xdf2d        ; pixel encoding
    movx a,@dptr
    anl a,#0x07
    jz ext_rgb
    clr c
    subb a,#0x04
    jnc ext_plain           ; 5, 6 (Y-only, RAW): leave as sent
    mov dptr,#0xdf2e
    mov a,#14               ; YCbCr: table -> 7 (BT.2020 YCbCr)
    ret
ext_rgb:
    mov dptr,#0xdf2e
    mov a,#6                ; RGB: table -> 6 (BT.2020 RGB)
    ret
ext_plain:
    mov dptr,#0xdf2e
    movx a,@dptr
    ret

ext_pq_hlg:                  ; C = 1 if EOTF at DPTR (& 7) is PQ (2) or HLG (3)
    movx a,@dptr
    anl a,#0x07
    clr c
    subb a,#0x02
    jc ext_no
    subb a,#0x02            ; 0 or 1 -> borrow
    ret
ext_no:
    clr c
    ret
