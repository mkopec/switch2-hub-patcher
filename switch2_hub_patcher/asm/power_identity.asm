; Power floors for the consoles and the console-powered identity. Layered on
; step 9.
; 1. Power: pa_derive_pdos takes a 7 W hub reserve off every charger PDO
;    (stock: none for 20 V up to 60 W). The official Nintendo adapter offers
;    15 V / 2.60 A, so the console saw about 2.13 A and HOS did not dock. The
;    Switch 1 needs at least 2.60 A offered at 15 V (2.50 A failed in HOS);
;    the Switch 2 docks even on 15 V / 1.80 A. A fixed 15 V PDO is now
;    offered at least min(charger current, 2.60 A): the reserve is reduced,
;    or dropped, only as far as that needs. Patch 2's 3 W reserve for
;    15 V / 3.00 A goes back to 7 W (the floor gives 2.60 A there). The stock
;    rule that offered 5 V at 0.90 A whatever the charger is removed: 5 V is
;    the charger current minus 7 W (at least 0.10 A).
; 2. Identity: a PD 2.0 partner is treated as Nintendo only while the hub is
;    the power source. Powered by the console (no charger), the hub gives the
;    stock identity (VID 2109, PID 0103).
; No new persistent state.
.module power_identity
.area POWERID (ABS,CODE)

; ---------------------------------------------------------------------------
; Hook 342D in pa_derive_pdos, after the reserve was subtracted from the
; offered record X:2868 + 7*i (i = I:67; charger record X:2950 + 7*i):
; replaces LCALL fn_2bb7, the start of the 5 V / 0.90 A rule. Records are
; big-endian: +0 type, +3/+4 voltage (50 mV), +5/+6 current (10 mA).
; R4-R7, B, DPTR are free (reloaded at 3448).
.org 0x7ba0
p_floor_15v:
    mov a,0x67
    mov b,#7
    mul ab
    mov r7,a                       ; record offset
    add a,#0x68                    ; offset <= 42: no carry
    mov dpl,a
    mov dph,#0x28
    movx a,@dptr
    anl a,#0xc0
    jnz p_floor_done               ; fixed PDOs only
    inc dptr
    inc dptr
    inc dptr
    movx a,@dptr
    cjne a,#0x01,p_floor_done
    inc dptr
    movx a,@dptr
    cjne a,#0x2c,p_floor_done      ; 300 x 50 mV = 15 V
    mov a,r7                       ; charger current -> R6:R5
    add a,#0x55                    ; offset <= 42: no carry
    mov dpl,a
    mov dph,#0x29
    movx a,@dptr
    mov r6,a
    inc dptr
    movx a,@dptr
    mov r5,a
    clr c                          ; floor = min(charger, 2.60 A)
    subb a,#0x04
    mov a,r6
    subb a,#0x01
    jc p_floor_have
    mov r6,#0x01
    mov r5,#0x04
p_floor_have:
    mov a,r7                       ; offered current: below the floor?
    add a,#0x6d                    ; offset <= 42: no carry
    mov dpl,a
    mov dph,#0x28
    movx a,@dptr
    mov r4,a
    inc dptr
    movx a,@dptr
    clr c
    subb a,r5
    mov a,r4
    subb a,r6
    jnc p_floor_done
    mov a,r7
    add a,#0x6d                    ; offset <= 42: no carry
    mov dpl,a
    mov dph,#0x28
    mov a,r6
    movx @dptr,a
    inc dptr
    mov a,r5
    movx @dptr,a
p_floor_done:
    ljmp 0x3448                    ; 5.00 A cap, next PDO

; ---------------------------------------------------------------------------
; Hook 7860 (step 9's p_is_nintendo): replaces JNB 03,p_yes. C = 1 for a
; Nintendo partner. PD 3.0: the answered VID (step 9). PD 2.0: never asked,
; Nintendo only while the hub is the power source. Clobbers A, DPTR.
.org 0x7c10
p_is_nintendo_pd2:
    jb 0x03,p_pd3
    mov a,0x36
    mov c,0xe0                     ; I:36 bit 0: source
    ret
p_pd3:
    ljmp 0x7863                    ; step 9: compare X:28F3/28F4 with 057E
