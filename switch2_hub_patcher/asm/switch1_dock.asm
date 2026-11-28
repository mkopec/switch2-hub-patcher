; Switch 1 dock personality for PD 2.0 partners, layered on the v7 image.
; The Switch 1 is PD 2.0 and the Switch 2 is PD 3.0, so the partner's PD
; revision (bit 0x03, set from every received header) picks the personality:
;   PD 2.0: Switch 1 dock, as the Switch 1 PD driver (bm92txx) expects it
;   PD 3.0: Switch 2 dock (the existing patches), unchanged
; Replies follow the official dock's MCU firmware (fw 0x02590610, decompiled
; from the Switchbrew dump) and its version values from a docked console's
; error report. No new RAM, no new persistent state, no extra stack.
.module switch1_dock
.area SWITCH1 (ABS,CODE)

; ---------------------------------------------------------------------------
; Hook 264D in pa_vdm_responder, DP Discover Modes reply (state 72) after the
; ACK or NAK was built. Replaces MOV A,4B (2 bytes) and the JNB opcode; the JNB
; operands at 2650/2651 become unreachable.
; The Switch 1 reads the dock's pin assignments from the receptacle byte
; (VDO byte 2); the hub reports a plug (pins in byte 1, byte 2 zero). For PD
; 2.0 partners copy the stock plug pin byte (CODE 686E) into byte 2 as well.
.org 0x7700
s1_dp_modes:
    jb 0x25,s1_dp_resume           ; pa_vdm_nak_flag: NAK, nothing to adjust
    jb 0x03,s1_dp_resume           ; PD 3.0: stock DP mode VDO
    mov dptr,#0x686e               ; dp_mode_vdo byte 1 (pins C and D)
    clr a
    movc a,@a+dptr
    mov dptr,#0x1028               ; TX VDO1 byte 2
    movx @dptr,a
s1_dp_resume:
    mov a,0x4b                     ; replayed: MOV A,4B ; JNB ACC.4,2655
    jnb 0xe4,s1_dp_send
    ljmp 0x2652                    ; newer RX: stock abort
s1_dp_send:
    ljmp 0x2655

; ---------------------------------------------------------------------------
; Hook 7204 in proprietary_validate (unstructured VDM, SVID 057E, mode entered).
; Replaces CJNE A,#1,proprietary_reject; A = VDM header byte 0, R1 = byte 1,
; R6 = NDO including the header, DPTR = 28D6.
;   header byte 0 = 01: Switch 2 command, PD 3.0 only, continue at 7207
;   header byte 0 = 00: Switch 1 command, PD 2.0 only, validated here
; As the official Switch 1 dock (MCU fw 0x02590610, handler 8001B5C): request
; VDO1 = [r/w bit 0, 01 = host, command, -], NDO >= 2. Commands:
;   01 LED, 06 DP2HDMI fw, 0B PDC-H fw, 10 PDC-A fw, 16 device state,
;   18 MCU fw: reply NDO 3;  1C DP signal, 1E hub reset, 20 hub control: NDO 2
; Out: R7 = 1 accept, R0 = command, R1 = reply VDO1 byte 0 (r/w bit; hub
; control: 0 = not busy), R2 = reply NDO, R3 = 2 (Switch 1 reply).
.org 0x7740
s1_validate:
    cjne a,#0x01,s1_not_s2
    jnb 0x03,s1_reject             ; Switch 2 format only from PD 3.0
    ljmp 0x7207
s1_not_s2:
    jnz s1_reject
    jb 0x03,s1_reject              ; Switch 1 format only from PD 2.0
    mov a,r1
    jnz s1_reject
    mov a,r6                       ; NDO >= 2
    clr c
    subb a,#0x02
    jc s1_reject
    mov dptr,#0x28d7
    movx a,@dptr                   ; VDO1 byte 0: r/w in bit 0
    anl a,#0x01
    mov r1,a
    inc dptr
    movx a,@dptr                   ; source: 1 = host
    cjne a,#0x01,s1_reject
    inc dptr
    movx a,@dptr
    mov r0,a                       ; command
    mov r2,#3
    cjne a,#0x01,s1_not01
    sjmp s1_accept
s1_not01:
    cjne a,#0x06,s1_not06
    sjmp s1_accept
s1_not06:
    cjne a,#0x0b,s1_not0b
    sjmp s1_accept
s1_not0b:
    cjne a,#0x10,s1_not10
    sjmp s1_accept
s1_not10:
    cjne a,#0x16,s1_not16
    sjmp s1_accept
s1_not16:
    cjne a,#0x18,s1_not18
    sjmp s1_accept
s1_not18:
    mov r2,#2
    cjne a,#0x1c,s1_not1c
    sjmp s1_accept
s1_not1c:
    cjne a,#0x1e,s1_not1e
    sjmp s1_accept
s1_not1e:
    cjne a,#0x20,s1_reject
    mov r1,#0                      ; hub control: never busy
s1_accept:
    mov r3,#2
    mov r7,#1
    ret
s1_reject:
    mov r7,#0
    ret

; ---------------------------------------------------------------------------
; Hook 7416 in build_reply, after the PD header (DPTR = 1022; the clear loop
; zeroed 1020..103D). Replaces MOV A,R0 ; ORL A,#40 (structured reply byte 0).
.org 0x7800
s1_build:
    cjne r3,#0x02,s1_build_structured
    ljmp s1_reply
s1_build_structured:
    mov a,r0                       ; replayed
    orl a,#0x40
    ljmp 0x7419

; ---------------------------------------------------------------------------
; Switch 1 reply: header 057E0040, VDO1 = [r/w bit or busy, 02 = dock,
; command + 1, 00], and for NDO 3 a VDO2 with the official dock's values
; (read from a docked console's error report, CradleFirmwareInfo):
;   06 DP2HDMI fw 00181002, 0B PDC-H fw 00000C9A, 10 PDC-A fw 00000C9A,
;   18 MCU fw 02590610; 01 LED, 16 device state: 0
; R4..R7 are free here (the PD header was written from R4/R5 already).
.org 0x7a60
s1_reply:
    mov a,#0x40
    movx @dptr,a
    inc dptr
    clr a
    movx @dptr,a
    inc dptr
    mov a,#0x7e
    movx @dptr,a
    inc dptr
    mov a,#0x05
    movx @dptr,a
    inc dptr
    mov a,r1
    movx @dptr,a
    inc dptr
    mov a,#0x02
    movx @dptr,a
    inc dptr
    mov a,r0
    inc a
    movx @dptr,a
    mov r4,#0                      ; VDO2, little-endian bytes R4..R7
    mov r5,#0
    mov r6,#0
    mov r7,#0
    mov a,r0
    cjne a,#0x06,s1_reply_not06
    mov r4,#0x02
    mov r5,#0x10
    mov r6,#0x18
    sjmp s1_reply_vdo2
s1_reply_not06:
    cjne a,#0x0b,s1_reply_not0b
    sjmp s1_reply_pdc
s1_reply_not0b:
    cjne a,#0x10,s1_reply_not10
s1_reply_pdc:
    mov r4,#0x9a
    mov r5,#0x0c
    sjmp s1_reply_vdo2
s1_reply_not10:
    cjne a,#0x18,s1_reply_vdo2
    mov r4,#0x10
    mov r5,#0x06
    mov r6,#0x59
    mov r7,#0x02
s1_reply_vdo2:
    mov dptr,#0x102a
    mov a,r4
    movx @dptr,a
    inc dptr
    mov a,r5
    movx @dptr,a
    inc dptr
    mov a,r6
    movx @dptr,a
    inc dptr
    mov a,r7
    movx @dptr,a
    ret

; ---------------------------------------------------------------------------
; Hook 25FF in pa_vdm_responder, Discover SVIDs reply (state 71) after the ACK
; or NAK was built. Replaces MOV A,4B and the JNB opcode; the JNB operands at
; 2602/2603 become unreachable. As the official Switch 1 dock (PD 2.0, hub as
; source): NDO 2, one VDO 057EFF01. Otherwise the stock/Switch 2 list.
.org 0x7620
s1_svids:
    jb 0x25,s1_svids_resume        ; NAK
    jb 0x03,s1_svids_resume        ; PD 3.0: Switch 2 list
    mov a,0x36
    jnb 0xe0,s1_svids_resume       ; sink: generic DP hub, stock list
    mov dptr,#0x1021               ; PD header: NDO 2
    movx a,@dptr
    anl a,#0x8f
    orl a,#0x20
    movx @dptr,a
    mov dptr,#0x1026               ; 057EFF01
    mov a,#0x01
    movx @dptr,a
    inc dptr
    mov a,#0xff
    movx @dptr,a
    inc dptr
    mov a,#0x7e
    movx @dptr,a
    inc dptr
    mov a,#0x05
    movx @dptr,a
s1_svids_resume:
    mov a,0x4b                     ; replayed: MOV A,4B ; JNB ACC.4,2607
    jnb 0xe4,s1_svids_send
    ljmp 0x2604                    ; newer RX: stock abort
s1_svids_send:
    ljmp 0x2607
