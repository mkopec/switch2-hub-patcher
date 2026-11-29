; Switch 2: HPD low while the console sleeps, high again some polls after wake.
; Layered on step 11. Hardware: Switch 2 wakes alternate black / picture.
;
; A third-party Switch 2 dock (JYS-NS2289 firmware 1115.bin) answers the
; Switch 2's commands from a fixed table, like our responder, but acts on one
; sequence that differs from docking: 29(0,0,0x64), 23(1), 41(0), 51(0)
; (docking is 29(0x190,0x64,0), 44(1), 41(1), 49(1), 23(0)). On 23(1) it puts
; its video side into an off state; on the next 20 poll it restarts it. Our hub
; kept reporting HPD high through sleep, so the console never saw a hot-plug
; event on wake: no picture until a replug.
;
; First version (HPD high again on 23(0) or the first 20 poll): wakes
; alternated black / picture, so the console's normal wake path missed the
; early HPD high. Now, through the same Attention path as step 11:
;   23(1):  if HPD is reported high, report it low (dp_state bit 7 and IRQ_HPD
;           cleared, HPD code 1, B_1C); X:2BE0 = 1, poll count X:2BE1 = 0
;   20:     while X:2BE0 is set, count; on the POLLS-th poll clear X:2BE0 and,
;           if HPD is still low, set step 11's pending bit 0x47:
;           s1_hpd_pending raises HPD once the low Attention has been queued
; X:2BE0/2BE1 lie in the SRAM that main clears at boot (2800-2BEF) and nothing
; else references; they are also cleared on pa_pd_reset.
.module switch2_sleep
.area S2SLEEP (ABS,CODE)

DP_STATE  = 0x2944
DP_STATE2 = 0x2945
HPD_CODE  = 0x294a
HPD_PREV  = 0x2949
SLEEP_LOW = 0x2be0
POLL_CNT  = 0x2be1
POLLS     = 3
RX_VDO2   = 0x28db
EXPECT2   = 0x72d1
EXPECT3   = 0x72c8

; ---------------------------------------------------------------------------
; Hook 7290 (responder, command 0x20: SJMP expect2) -> AJMP s2_poll.
.org 0x7380
s2_poll::
    mov a,r6
    cjne a,#2,s2_poll_done      ; malformed: expect2 rejects it
    lcall s2_tick
s2_poll_done:
    ljmp EXPECT2

; ---------------------------------------------------------------------------
; Hook 72B2 (responder, command 0x23: SJMP expect3) -> AJMP s2_cmd23.
.org 0x7390
s2_cmd23::
    mov a,r6
    cjne a,#3,s2_23_done        ; malformed: expect3 rejects it
    mov dptr,#RX_VDO2
    movx a,@dptr
    cjne a,#1,s2_23_done        ; only 23(1)
    inc dptr
    movx a,@dptr
    jnz s2_23_done
    inc dptr
    movx a,@dptr
    jnz s2_23_done
    inc dptr
    movx a,@dptr
    jnz s2_23_done
    mov dptr,#DP_STATE          ; 23(1): sleep
    movx a,@dptr
    jnb acc.7,s2_23_done        ; HPD already low: nothing to do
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
    mov dptr,#SLEEP_LOW
    movx @dptr,a
    inc dptr
    clr a
    movx @dptr,a                ; POLL_CNT = 0
    clr 0x47
    setb 0x1c
s2_23_done:
    ljmp EXPECT3

s2_tick:
    mov dptr,#SLEEP_LOW
    movx a,@dptr
    jz s2_tick_done
    inc dptr
    movx a,@dptr
    inc a
    movx @dptr,a
    cjne a,#POLLS,s2_tick_done
    clr a
    movx @dptr,a
    mov dptr,#SLEEP_LOW
    movx @dptr,a
    mov dptr,#DP_STATE
    movx a,@dptr
    jb acc.7,s2_tick_done       ; HPD came back by itself
    setb 0x47                   ; step 11 raises it after the low Attention
s2_tick_done:
    ret

; ---------------------------------------------------------------------------
; Hook 736E (step 11's reset veneer: LJMP 7994) -> LJMP s2_reset.
.org 0x73f0
s2_reset::
    clr a
    mov dptr,#SLEEP_LOW
    movx @dptr,a
    inc dptr
    movx @dptr,a
    ljmp 0x7994                 ; step 9: CLR A ; clear the partner VID ...
