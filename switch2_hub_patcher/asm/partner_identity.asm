; Nintendo identity only for Nintendo partners. Layered on step 8.
; Before, every PD 3.0 partner saw the Switch 2 dock (VID 057E PID 2062) and
; every PD 2.0 partner a Nintendo VID. Now, for PD 3.0 partners, the hub asks
; first: while it is the source and DFP in Src_Ready, it sends one Discover
; Identity. The stock receive path stores the ACK at X:28EF (VDM header) and
; X:28F3 (ID header: partner VID at 28F3/28F4). Only a partner VID of 057E
; gets the Nintendo identity; anything else, or no answer, gets the stock one
; (VID 2109, PID 0103).
; PD 2.0 partners are not asked and keep step 8's identity (VID 057E; as
; source the Switch 1 dock). A PD 2.0 UFP may not start a structured VDM, and
; the Switch 1 sends DR_Swap right after PS_RDY, so the hub cannot know who it
; is before it must answer. Asking it anyway left the Switch 1 unanswered on
; hardware.
; New persistent state: bit 46 (asked on this connection); X:28F3/28F4 are
; cleared with it on every pa_pd_reset.
.module partner_identity
.area PARTNER (ABS,CODE)

; ---------------------------------------------------------------------------
; C = 1 if the partner answered our Discover Identity with VID 057E, or is
; PD 2.0 (never asked; step 8 behaviour). Clobbers A, DPTR.
.org 0x7860
p_is_nintendo:
    jnb 0x03,p_yes                 ; PD 2.0
    mov dptr,#0x28f3
    movx a,@dptr
    cjne a,#0x7e,p_no
    inc dptr
    movx a,@dptr
    cjne a,#0x05,p_no
p_yes:
    setb c
    ret
p_no:
    clr c
    ret

; C = 1 for the Switch 1 dock identity: hub is the power source and the
; partner is Nintendo. Clobbers A, DPTR.
p_is_dock1:
    mov a,0x36
    jnb 0xe0,p_no
    sjmp p_is_nintendo

; ---------------------------------------------------------------------------
; Hook 18E8 in pa_pe_source, Src_Ready with no message pending: replaces
; MOV DPTR,#2B82. Ask once per connection, PD 3.0 partners only.
; The request is not left to the stock VDM wait (state 78 only leaves on
; "sent"): a failed or discarded request would stop the hub from answering
; anything. Wait here for the result, like pa_tx_result, and stay in
; Src_Ready either way; a reset or a received message is left for the stock
; handlers.
.org 0x7880
p_ask:
    jb 0x46,p_ask_resume
    jnb 0x03,p_ask_resume          ; PD 2.0: never ask
    mov a,0x36                     ; source and DFP
    anl a,#0x03
    cjne a,#0x03,p_ask_resume
    mov a,0x42
    cjne a,#0x1d,p_ask_resume
    mov a,0x43
    cjne a,#0x17,p_ask_resume
    push 0xa8
    clr 0xaf
    mov a,0x4b                     ; fresh RX, TX result or error pending
    anl a,#0x97
    jnz p_ask_unmask
    mov a,0x4c
    jb 0xe1,p_ask_unmask
    mov dptr,#0x28d1               ; transmitter idle
    movx a,@dptr
    jnb 0xe0,p_ask_unmask
    setb 0x46
    mov r7,#30                     ; clear the TX buffer 1020..103D
    mov dptr,#0x1020
    clr a
p_ask_clear:
    movx @dptr,a
    inc dptr
    djnz r7,p_ask_clear
    mov dptr,#0x1020
    mov a,#0xaf                    ; Vendor_Defined, DFP, PD 3.0
    movx @dptr,a
    inc dptr
    mov a,#0x11                    ; NDO 1, power role source
    movx @dptr,a
    inc dptr
    mov a,#0x01                    ; Discover Identity, REQ
    movx @dptr,a
    inc dptr
    mov a,#0xa0                    ; structured VDM 2.0
    movx @dptr,a
    inc dptr
    clr a                          ; SVID FF00
    movx @dptr,a
    inc dptr
    mov a,#0xff
    movx @dptr,a
    clr 0x42                       ; pa_tx_flag
    lcall 0x65d5                   ; pa_tx_start
    pop 0xa8
p_ask_wait:
    mov a,0x4b
    jb 0xe0,p_ask_done             ; sent (GoodCRC)
    jb 0xe7,p_ask_out              ; Soft_Reset: stock handler
    anl a,#0x06
    jnz p_ask_failed
    mov a,0x4c
    jnb 0xe1,p_ask_wait            ; Hard_Reset: stock handler
    ret
p_ask_failed:
    anl 0x4b,#0xf9                 ; failed / discarded: not answered
    ret
p_ask_done:
    anl 0x4b,#0xfe
p_ask_out:
    ret                            ; out of pa_pe_source, still Src_Ready
p_ask_unmask:
    pop 0xa8
p_ask_resume:
    mov dptr,#0x2b82               ; replayed
    ljmp 0x18eb

; ---------------------------------------------------------------------------
; Hook 251F (patch 4's LJMP 7C40), Discover Identity reply after the ACK/NAK
; checks: Nintendo partner -> patch 4 (PD 3.0 official Switch 2 dock, PD 2.0
; stock body with the Nintendo VID); otherwise the stock header call.
.org 0x7900
p_identity:
    lcall p_is_nintendo
    jnc p_identity_stock
    ljmp 0x7c40
p_identity_stock:
    mov r7,#5
    lcall 0x5876                   ; pa_vdm_header (R3 = R5 = 1 set before)
    ljmp 0x2524

; Hooks 2539 / 2542 (patch 3's VID reads from 7C00/7C01): VID 057E only for
; a Nintendo partner, else the stock VID from the USB metadata (2109).
.org 0x7910
p_vid_lo:
    lcall p_is_nintendo
    mov dptr,#0x1007
    jnc p_vid_lo_read
    mov dptr,#0x7c00
p_vid_lo_read:
    clr a
    movc a,@a+dptr
    ljmp 0x253e                    ; MOV DPTR,#1026 ; MOVX
.org 0x7920
p_vid_hi:
    lcall p_is_nintendo
    mov dptr,#0x1008
    jnc p_vid_hi_read
    mov dptr,#0x7c01
p_vid_hi_read:
    clr a
    movc a,@a+dptr
    ljmp 0x2547                    ; MOV DPTR,#1027 ; MOVX

; Hook 7840 (step 8's PID low byte; was "PID 2003 as source"): as source
; with a Nintendo partner only.
.org 0x7930
p_pid_lo:
    lcall p_is_dock1
    mov dptr,#0x1009
    jnc p_pid_lo_read
    mov dptr,#0x7c02
p_pid_lo_read:
    clr a
    movc a,@a+dptr
    ljmp 0x2562                    ; MOV DPTR,#1030 ; MOVX

; Hook 7A10 (boot veneer of step 1): CLR 45 + LJMP opcode -> LJMP p_boot.
.org 0x7940
p_boot:
    clr 0x45
    clr 0x46
    ljmp 0x1ae7                    ; main

; Hook 7B00 (step 8's identity tail: PID high byte, Cert Stat, AMA VDO): the
; Switch 1 dock values as source with a Nintendo partner only.
.org 0x7960
p_identity_tail:
    lcall p_is_dock1
    mov dptr,#0x100a
    jnc p_tail_pid
    mov dptr,#0x7c03
p_tail_pid:
    clr a
    movc a,@a+dptr
    mov dptr,#0x1031
    movx @dptr,a
    lcall p_is_dock1
    jnc p_tail_send
    ljmp 0x7b16                    ; step 8: Cert Stat 0, AMA VDO 1, send
p_tail_send:
    ljmp 0x2579                    ; vdm_identity_send

; ---------------------------------------------------------------------------
; Hook 7A00 (pa_pd_reset veneer of step 1): replaces CLR 45 ; CLR A. A new
; connection asks again and forgets the previous partner's VID.
.org 0x7990
p_reset:
    clr 0x45
    clr 0x46
    clr a
    mov dptr,#0x28f3
    movx @dptr,a
    inc dptr
    movx @dptr,a
    ljmp 0x7a03                    ; MOV DPTR,#2A29 ; LJMP 5920 (A = 0 as before)
