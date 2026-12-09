#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

/* First PL011 UART on the targeted QEMU virt board. */
#define UART_BASE 0x09000000UL
#define UART_REG(offset) (*(volatile uint32_t *)(UART_BASE + (offset)))
#define UART_DR UART_REG(0x00)
#define UART_FR UART_REG(0x18)
#define UART_LCR_H UART_REG(0x2c)
#define UART_CR UART_REG(0x30)

enum {
    UART_RX_EMPTY = 1u << 4,
    UART_TX_FULL = 1u << 5,
    UART_FIFO_ENABLE = 1u << 4,
    UART_WORD_LENGTH_8 = 3u << 5,
    UART_ENABLE = 1u << 0,
    UART_TX_ENABLE = 1u << 8,
    UART_RX_ENABLE = 1u << 9,
    LINE_CAPACITY = 128,
};

static void uart_init(void)
{
    UART_CR = 0;
    UART_LCR_H = UART_FIFO_ENABLE | UART_WORD_LENGTH_8;
    UART_CR = UART_ENABLE | UART_TX_ENABLE | UART_RX_ENABLE;
}

static void uart_putc(char byte)
{
    while ((UART_FR & UART_TX_FULL) != 0) {
    }
    UART_DR = (uint8_t)byte;
}

/* Keep the polling entry addressable by the debugger. */
static __attribute__((noinline)) char uart_getc(void)
{
    while ((UART_FR & UART_RX_EMPTY) != 0) {
    }
    return (char)(UART_DR & 0xff);
}

static void uart_puts(const char *text)
{
    while (*text != '\0') {
        uart_putc(*text++);
    }
}

static void uart_put_hex(uint64_t value)
{
    const char digits[] = "0123456789abcdef";
    uart_puts("0x");
    for (int shift = 60; shift >= 0; shift -= 4) {
        uart_putc(digits[(value >> shift) & 0xf]);
    }
}

static void print_exception(uint64_t vector, uint64_t syndrome, uint64_t pc)
{
    uart_puts("Kernel exception: vector=");
    uart_put_hex(vector);
    uart_puts(" ELR_EL1=");
    uart_put_hex(pc);
    // IRQ and FIQ do not update ESR_EL1.
    unsigned int slot = (vector >> 7) & 3;
    if (slot == 0 || slot == 3) {
        uart_puts(" ESR_EL1=");
        uart_put_hex(syndrome);
    }
    uart_puts("\r\n");
}

_Noreturn void exception_report(uint64_t vector, uint64_t syndrome, uint64_t pc)
{
    uart_init();
    print_exception(vector, syndrome, pc);
    uart_puts("Kernel halted.\r\n");

    for (;;) {
        __asm__ volatile("wfe");
    }
}

extern void trigger_shell_trap(void);

void handle_el1_sync(uint64_t syndrome, uint64_t pc)
{
    const uint64_t vector = 0x200;
    const unsigned int breakpoint_class = 0x3c;
    unsigned int exception_class = (syndrome >> 26) & 0x3f;
    unsigned int comment = syndrome & 0xffff;
    if (exception_class != breakpoint_class || comment != 0x42 ||
        pc != (uintptr_t)trigger_shell_trap) {
        exception_report(vector, syndrome, pc);
    }

    print_exception(vector, syndrome, pc);
    uart_puts("BRK #0x42 handled.\r\n");
}

static void run_command(const char *line)
{
    const char *arguments = line;
    while (*arguments != '\0' && *arguments != ' ') {
        ++arguments;
    }

    size_t length = (size_t)(arguments - line);
    while (*arguments == ' ') {
        ++arguments;
    }

    if (length == 0) {
        return;
    }
    if (length == 4 && line[0] == 'h' && line[1] == 'e' &&
        line[2] == 'l' && line[3] == 'p') {
        uart_puts("Commands: help, echo [text], trap (demo)\r\n");
    } else if (length == 4 && line[0] == 'e' && line[1] == 'c' &&
               line[2] == 'h' && line[3] == 'o') {
        uart_puts(arguments);
        uart_puts("\r\n");
    } else if (length == 4 && line[0] == 't' && line[1] == 'r' &&
               line[2] == 'a' && line[3] == 'p') {
        trigger_shell_trap();
    } else {
        uart_puts("Unknown command. Type help.\r\n");
    }
}

void kernel_main(void)
{
    char line[LINE_CAPACITY];
    size_t used = 0;
    bool overflow = false;
    bool previous_cr = false;

    uart_init();
    __asm__ volatile("debug_uart_ready:" ::: "memory");
    uart_puts("VibeOS ARM64 kernel booted\r\n> ");

    for (;;) {
        char byte = uart_getc();
        bool crlf = previous_cr && byte == '\n';
        previous_cr = byte == '\r';
        if (crlf) {
            continue;
        }

        if (byte == '\r' || byte == '\n') {
            uart_puts("\r\n");
            if (overflow) {
                uart_puts("Input too long.\r\n");
            } else {
                line[used] = '\0';
                run_command(line);
            }
            used = 0;
            overflow = false;
            uart_puts("> ");
        } else if (!overflow && (byte == '\b' || byte == '\x7f')) {
            if (used > 0) {
                --used;
                uart_puts("\b \b");
            }
        } else if (!overflow && byte >= ' ' && byte <= '~') {
            if (used == sizeof line - 1) {
                overflow = true;
                uart_putc('\a');
            } else {
                line[used++] = byte;
                uart_putc(byte);
            }
        }
    }
}
