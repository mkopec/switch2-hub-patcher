; Switch 1: HPD pulse on "DP signal off / on" (Nintendo command 0x1C).
; Layered on step 10.
;
; After waking from sleep, the Switch 1 toggles the dock's DP signal with
; command 0x1C (VDO1 byte 0 = 1: off, then 0: on; the bm92txx driver's
; resume path, HOS behaves the same). On the official dock this drops and
; raises the display's hot-plug, the console sees the HPD event and retrains
; the DisplayPort link. The hub only answered the command, so the console
; never retrained: no picture after wake until a replug. (Replugging just
; the monitor cable, a real HPD event, brought the picture back.)
;
; Now the hub reports the toggle to the console through the stock DP
; Attention machinery (main-loop request 0xAF, state 0x75, sending
; dp_state | 0x10):
;   off: dp_state bit 7 (HPD) cleared, IRQ_HPD cleared, HPD code (X:294A /
;        X:2949) = 1 (low), B_1C set: the stock code sends Attention, HPD low
;   on:  bit 0x47 set; once the low Attention has been queued (B_1C clear
;        again, checked on each Src_Ready idle pass), HPD is set high, code
;        2, B_22 and B_1C set: the stock code sends Attention, HPD high,
;        after its usual spacing after an HPD-low Attention (X:2A5C / B_26)
; The physical HPD line is not touched; the next real HPD change takes over
; as before. Bit 0x47 (the last free bit) is cleared on pa_pd_reset and at
; boot.
.module switch1_hpd
.area S1HPD (ABS,CODE)

DP_STATE  = 0x2944
DP_STATE2 = 0x2945
HPD_CODE  = 0x294a
HPD_PREV  = 0x2949

; ---------------------------------------------------------------------------
; Hook 7A60 (step 7's s1_reply entry): replaces MOV A,#40 ; MOVX @DPTR,A.
; DPTR = 1022 (reply buffer), R0 = command, R1 = r/w bit (0x1C: 1 off, 0 on).
.org 0x7300
s1_signal::
    cjne r0,#0x1c,s1_signal_done
    push dph
    push dpl
    mov a,r1
    jz s1_signal_on
    clr 0x47                    ; off: report HPD low now
    mov dptr,#DP_STATE
    movx a,@dptr
    anl a,#0x7f
    movx @dptr,a
    mov dptr,#DP_STATE2
    movx a,@dptr
    anl a,#0xfe
    movx @dptr,a
    mov a,#0x01
    mov dptr,#HPD_CODE
    movx @dptr,a
    mov dptr,#HPD_PREV
    movx @dptr,a
    setb 0x1c
    sjmp s1_signal_pop
s1_signal_on:
    mov dptr,#DP_STATE          ; on: HPD already high -> nothing to do
    movx a,@dptr
    jb acc.7,s1_signal_pop
    setb 0x47                   ; raise it after the low Attention
s1_signal_pop:
    pop dpl
    pop dph
s1_signal_done:
    mov a,#0x40                 ; replayed
    movx @dptr,a
    ljmp 0x7a63

; ---------------------------------------------------------------------------
; Hook 78F5 (step 9's p_ask_resume, every Src_Ready idle pass that does not
; send the identity request): replaces MOV DPTR,#2B82; runs before the stock
; Attention queueing at 18EB on.
.org 0x7340
s1_hpd_pending::
    jnb 0x47,s1_pending_done
    jb 0x1c,s1_pending_done     ; the low Attention is not queued yet
    clr 0x47
    mov dptr,#DP_STATE
    movx a,@dptr
    orl a,#0x80
    movx @dptr,a
    mov a,#0x02
    mov dptr,#HPD_CODE
    movx @dptr,a
    mov dptr,#HPD_PREV
    movx @dptr,a
    setb 0x22
    setb 0x1c
s1_pending_done:
    mov dptr,#0x2b82            ; replayed
    ljmp 0x18eb

; ---------------------------------------------------------------------------
; Hooks 7990 / 7940 (step 9's reset and boot veneers): CLR 45 + CLR opcode ->
; LJMP; the CLR 46 operand byte is skipped.
.org 0x7368
s1_hpd_reset::
    clr 0x45
    clr 0x46
    clr 0x47
    ljmp 0x7994                 ; step 9: CLR A ; clear the partner VID ...
.org 0x7374
s1_hpd_boot::
    clr 0x45
    clr 0x46
    clr 0x47
    ljmp 0x1ae7                 ; main
