.section .text.vectors, "ax"
.balign 2048
.global exception_vectors
.type exception_vectors, %function

// Each slot loads its byte offset from VBAR_EL1.
.macro vector offset
    .balign 128
    mov x0, #\offset
    b .Lreport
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

.Lreport:
    msr daifset, #15
    // The exception may have interrupted code with an unusable stack.
    ldr x3, =__exception_stack_top
    mov sp, x3
    mrs x1, esr_el1
    mrs x2, elr_el1
    b exception_report
