; RTD2142 bank 2 stub for the 1440p60 EDID rule (rtd2142_edid_1440p60.asm).
; Replaces the final "?C?CSTOPTR" store (20FF) of both bank 2 EDID
; finalisers (A458 ljmp, EA7D lcall; both are tail positions): do the store,
; then run edid_fix in bank 5 through the firmware's own bank 5 trampoline
; (0D12: DPTR = target; R0 is clobbered, the caller's bank is restored on
; return). R3:R2:R1 still hold the buffer pointer after 20FF.
.module rtd2142_edid_bank2
.area EDID2 (ABS,CODE)

EDID_FIX = 0xfd83            ; bank 5 edid_fix (checked by the builder)

.org 0xff00
edid_hook2::
    lcall 0x20ff
    mov dptr,#EDID_FIX
    ljmp 0x0d12
