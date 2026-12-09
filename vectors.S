.section .text.vectors, "ax"
.balign 2048
.global exception_vectors
.type exception_vectors, %function

// Fatal-only slots pass their byte offset to the diagnostic handler.
.macro vector offset
    .balign 128
    .if \offset == 0x200
    b .Lel1_sync
    .else
    mov x0, #\offset
    b .Lreport
    .endif
.endm

exception_vectors:
    // Within each group: synchronous, IRQ, FIQ, SError.
    // Current EL, using SP_EL0.
    vector 0x000
    vector 0x080
    vector 0x100
    vector 0x180

    // Current EL, using SP_EL1.
    vector 0x200
    vector 0x280
    vector 0x300
    vector 0x380

    // Lower EL, AArch64.
    vector 0x400
    vector 0x480
    vector 0x500
    vector 0x580

    // Lower EL, AArch32.
    vector 0x600
    vector 0x680
    vector 0x700
    vector 0x780
    .balign 128
.size exception_vectors, . - exception_vectors

.equ RETURN_STATE, 256
.equ FRAME_SIZE, RETURN_STATE + 16

.Lel1_sync:
    // Select the dedicated stack without touching a general-purpose register.
    msr spsel, #0
    sub sp, sp, #FRAME_SIZE
    stp x0, x1, [sp, #0]
    stp x2, x3, [sp, #16]
    stp x4, x5, [sp, #32]
    stp x6, x7, [sp, #48]
    stp x8, x9, [sp, #64]
    stp x10, x11, [sp, #80]
    stp x12, x13, [sp, #96]
    stp x14, x15, [sp, #112]
    stp x16, x17, [sp, #128]
    stp x18, x19, [sp, #144]
    stp x20, x21, [sp, #160]
    stp x22, x23, [sp, #176]
    stp x24, x25, [sp, #192]
    stp x26, x27, [sp, #208]
    stp x28, x29, [sp, #224]
    str x30, [sp, #240]
    mrs x0, elr_el1
    mrs x1, spsr_el1
    stp x0, x1, [sp, #RETURN_STATE]

trap_registers_saved:
    mrs x0, esr_el1
    ldr x1, [sp, #RETURN_STATE]
    bl handle_el1_sync

trap_restore_registers:
    // The C handler returns only for the designated AArch64 BRK instruction.
    ldp x0, x1, [sp, #RETURN_STATE]
    add x0, x0, #4
    msr elr_el1, x0
    msr spsr_el1, x1
    ldp x0, x1, [sp, #0]
    ldp x2, x3, [sp, #16]
    ldp x4, x5, [sp, #32]
    ldp x6, x7, [sp, #48]
    ldp x8, x9, [sp, #64]
    ldp x10, x11, [sp, #80]
    ldp x12, x13, [sp, #96]
    ldp x14, x15, [sp, #112]
    ldp x16, x17, [sp, #128]
    ldp x18, x19, [sp, #144]
    ldp x20, x21, [sp, #160]
    ldp x22, x23, [sp, #176]
    ldp x24, x25, [sp, #192]
    ldp x26, x27, [sp, #208]
    ldp x28, x29, [sp, #224]
    ldr x30, [sp, #240]
    add sp, sp, #FRAME_SIZE
    msr spsel, #1

trap_eret:
    eret

.Lreport:
    msr daifset, #15
    // The exception may have interrupted code with an unusable stack.
    ldr x3, =__exception_stack_top
    mov sp, x3
    mrs x1, esr_el1
    mrs x2, elr_el1
    b exception_report

.section .text
.global trigger_shell_trap
.type trigger_shell_trap, %function
trigger_shell_trap:
    brk #0x42
trap_resume:
    ret
.size trigger_shell_trap, . - trigger_shell_trap
