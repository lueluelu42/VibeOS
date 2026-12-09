.section .text.boot, "ax"
.global _start
.type _start, %function

_start:
    // Keep interrupts masked until device handlers are implemented.
    msr daifset, #15
    msr spsel, #1
    ldr x0, =__stack_top
    mov sp, x0

boot_stack_ready:
    // Keep the interrupted SP_EL1 intact by using SP_EL0 for exception frames.
    ldr x0, =__exception_stack_top
    msr sp_el0, x0
    ldr x0, =exception_vectors
    msr vbar_el1, x0
    isb

boot_vectors_ready:
    ldr x0, =__bss_start
    ldr x1, =__bss_end
.Lclear_bss:
    cmp x0, x1
    b.hs boot_bss_ready
    str xzr, [x0], #8
    b .Lclear_bss

boot_bss_ready:
    bl kernel_main
.Lhalt:
    wfe
    b .Lhalt

.size _start, . - _start
