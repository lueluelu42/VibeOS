.section .text.boot, "ax"
.global _start
.type _start, %function

_start:
    // Mask interrupts until an exception vector table is installed.
    msr daifset, #15
    ldr x0, =__stack_top
    mov sp, x0

    ldr x0, =__bss_start
    ldr x1, =__bss_end
.Lclear_bss:
    cmp x0, x1
    b.hs .Lenter_kernel
    str xzr, [x0], #8
    b .Lclear_bss

.Lenter_kernel:
    bl kernel_main
.Lhalt:
    wfe
    b .Lhalt

.size _start, . - _start
