; RTD2142 bank 2, DP output (TX1, registers BBxx/BCxx): "PQ/HLG metadata
; implies BT.2020", the DisplayPort counterpart of rtd2142_hdr_avi.asm.
;
; The firmware keeps the parsed input colorimetry as an index in DF2F bits 6:3
; (written at 9EB8 / D556 from the input's colorimetry field). On the DP output
; it sends colorimetry in a VSC SDP (MISC1 bit 6 in BBB6, VSC enable BC00 bit 7)
; only when that index is 0x0D (BT.2020) and the monitor supports it (DF25 bit
; 6); otherwise the monitor gets the MSA's BT.709. The Switch 2 does not signal
; BT.2020 in the way the converter parses, so HDR on the DP output looked
; washed out while a PC's HDR was correct.
;
; Hooks (bank 2, original bytes checked by patch_rtd2142_dptx_bt2020.py):
;   56B2  index getter "mov dptr,#DF2F" -> ljmp dptx_index   (callers 981C,
;         989D, 98E5 MSA programming; 9F7A MISC1/VSC decision; B0BC)
;   9FAA  "mov dptr,#DF2F ; movx a,@dptr" -> lcall dptx_byte ; nop
;         (VSC SDP on/off decision)
; With PQ (2) or HLG (3) metadata in input context 1 (E362 bit 1 / EOTF DD9F,
; the HDMI patch's trigger) or context 3 (E36C bit 1 / EOTF DCDF, the one the
; DP output uses), both reads see index 0x0D. DF2F itself is not changed, so SDR and PC sources behave as
; before (a PC sending BT.2020 RGB already has index 0x0D).
; Leaves DPTR = DF2F as the originals; clobbers A and C only.
; dptx_hdr is also called from bank 1 (rtd2142_dptx_bt2020_bank1.asm has its own copy).
.module rtd2142_dptx_bt2020
.area DPTX2 (ABS,CODE)

.org 0xff10
dptx_index::                 ; replaces 56B2: A = index (DF2F bits 6:3)
    acall dptx_byte
    rrc a
    rrc a
    rrc a
    anl a,#0x0f
    ret

dptx_byte::                  ; A = DF2F, bits 6:3 forced to 0x0D under HDR
    acall dptx_hdr
    jnc dptx_plain
dptx_force:
    mov dptr,#0xdf2f
    movx a,@dptr
    anl a,#0x87
    orl a,#0x68             ; 0x0D << 3
    ret
dptx_plain:
    mov dptr,#0xdf2f
    movx a,@dptr
    ret

; C = 1 when PQ/HLG metadata is present in input context 1 (E362 bit 1, EOTF
; DD9F) or context 3 (E36C bit 1, EOTF DCDF). On the hub's DP output the live
; state is context 3 (read over the debug interface with a PC sending HDR:
; E36C = 03, DCDF = 02, while E362 / DD9F stayed 00).
dptx_hdr::
    mov dptr,#0xe362
    acall dptx_ctx
    jc dptx_hdr_ret
    mov dptr,#0xe36c
    acall dptx_ctx
dptx_hdr_ret:
    ret
dptx_ctx:                    ; DPTR = flags; the EOTF is at flags-specific address
    movx a,@dptr
    jnb acc.1,dptx_ctx_no
    mov a,dpl
    cjne a,#0x62,dptx_ctx3
    mov dptr,#0xdd9f
    sjmp dptx_eotf
dptx_ctx3:
    mov dptr,#0xdcdf
dptx_eotf:
    movx a,@dptr
    anl a,#0x07
    cjne a,#0x02,dptx_ctx_hlg
    setb c
    ret
dptx_ctx_hlg:
    cjne a,#0x03,dptx_ctx_no
    setb c
    ret
dptx_ctx_no:
    clr c
    ret
