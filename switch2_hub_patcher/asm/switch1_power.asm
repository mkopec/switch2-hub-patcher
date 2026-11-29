; Switch 1 dock, part 2: identity only as power source, and source-first with a
; charger. Layered on step 7 (switch1_dock.asm).
; The official Switch 1 dock is source-only. The hub's port A is a sink-first
; DRP, so the console first powered the hub (OTG) and HOS never treated it as a
; dock. With a charger ready on port B, port A now waits as source; the first
; power offer is the hub's normal PDO list (both the Switch 1 and the Switch 2
; dock with it). No new persistent state, no extra stack.
.module switch1_power
.area SWITCH1P (ABS,CODE)

; ---------------------------------------------------------------------------
; Hooks 255D / 2566 (Discover Identity, PD 2.0 path): as power source (I:36
; bit 0) the official dock's identity; as sink (powered by the console) the
; stock reply keeps the generic DP-hub path.
.org 0x7840
s1_pid_lo:
    mov dptr,#0x1009               ; stock PID
    mov a,0x36
    jnb 0xe0,s1_pid_lo_read
    mov dptr,#0x7c02               ; 2003
s1_pid_lo_read:
    clr a
    movc a,@a+dptr
    ljmp 0x2562                    ; MOV DPTR,#1030 ; MOVX
.org 0x7850
s1_pid_hi:
    ljmp s1_identity_tail

; Rest of the PD 2.0 Discover Identity reply (replaces 2566..256F, the PID
; high byte and the jump to the send code). As power source, like the
; official dock: PID 2003, Cert Stat 0, AMA VDO 0x00000001 (USB 3.1 Gen 1
; signalling, VBUS not required). As sink: the stock PID and VDOs.
.org 0x7b00
s1_identity_tail:
    mov dptr,#0x100a               ; stock PID high byte
    mov a,0x36
    jnb 0xe0,s1_identity_pid
    mov dptr,#0x7c03               ; 20
s1_identity_pid:
    clr a
    movc a,@a+dptr
    mov dptr,#0x1031
    movx @dptr,a
    mov a,0x36
    jnb 0xe0,s1_identity_send
    mov dptr,#0x102a               ; Cert Stat VDO = 0
    clr a
    movx @dptr,a
    inc dptr
    movx @dptr,a
    inc dptr
    movx @dptr,a
    inc dptr
    movx @dptr,a
    mov dptr,#0x1032               ; AMA VDO = 0x00000001
    mov a,#0x01
    movx @dptr,a
    inc dptr
    clr a
    movx @dptr,a
    inc dptr
    movx @dptr,a
    inc dptr
    movx @dptr,a
s1_identity_send:
    ljmp 0x2579                    ; vdm_identity_send

; ---------------------------------------------------------------------------
; Hook 1E34 in the main loop: replaces JB 3B,1E53, the head of the stock
; "charger arrived first: reset port A to sink-first DRP" block (1E34-1E52).
; While port A is unattached (last action 3 or 6):
;   charger ready on port B (Attached.SNK, contract: I:2F/I:30): source-first,
;     I:44 = 5 (source preferred, DRP kept: DR_Swap needs it), Unattached.SRC
;   charger attached, no contract yet: the stock block (sink-first DRP)
;   no charger: back to the stock sink-first DRP
.org 0x79a0
s2_policy:
    mov a,0x46
    cjne a,#0x03,s2_pol_not3
    sjmp s2_pol_unattached
s2_pol_not3:
    cjne a,#0x06,s2_pol_done
s2_pol_unattached:
    mov r0,#0x75
    mov a,@r0
    cjne a,#0x05,s2_pol_no_charger
    mov a,0x2f
    orl a,0x30
    jz s2_pol_not_ready
    mov a,0x44
    cjne a,#0x05,s2_pol_to_source
    mov a,0x46                     ; already source-first: a detach may have
    cjne a,#0x03,s2_pol_done       ; left it in Unattached.SNK (Rd)
    mov 0x45,#0x06
    sjmp s2_pol_done
s2_pol_to_source:
    setb 0x3b
    mov 0x41,#0x08                 ; fn_63fe makes it 4 on Attached.SRC
    mov 0x44,#0x05
    mov 0x45,#0x06
    sjmp s2_pol_done
s2_pol_not_ready:
    mov a,0x44
    cjne a,#0x05,s2_pol_stock
    sjmp s2_pol_revert
s2_pol_stock:
    jb 0x3b,s2_pol_done            ; replayed stock block
    setb 0x3b
    mov 0x41,#0x08
    mov 0x44,#0x04
    mov 0x45,#0x03
    sjmp s2_pol_done
s2_pol_no_charger:
    mov a,0x44
    cjne a,#0x05,s2_pol_done
s2_pol_revert:
    clr 0x3b
    mov 0x41,#0x08
    mov 0x44,#0x04
    mov 0x45,#0x03
s2_pol_done:
    ljmp 0x1e53

