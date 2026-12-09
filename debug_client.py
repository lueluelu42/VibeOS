"""Show the QEMU serial console beside live ARM64 breakpoints."""

import curses
import os
import select
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unicodedata
from collections import deque
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path


@dataclass(frozen=True)
class Step:
    title: str
    explanation: str
    evidence: str = ""
    source: str = ""
    code: str = ""
    anchor: str = ""
    boot: bool = False


@lru_cache(maxsize=None)
def source_excerpt(filename, code, anchor):
    if not filename:
        return "", ""
    lines = Path(__file__).with_name(filename).read_text(encoding="utf-8").splitlines()
    search = not anchor
    for number, line in enumerate(lines, start=1):
        if search and line.strip() == code:
            return f"{filename}:{number}", line.strip()
        if line.strip() == anchor:
            search = True
    return filename, ""


def kernel_layout(nm, kernel):
    with open(kernel, "rb") as image:
        header = image.read(64)
    if len(header) != 64 or header[:6] != b"\x7fELF\x02\x01":
        raise RuntimeError("Expected a little-endian 64-bit kernel ELF")
    entry = struct.unpack_from("<Q", header, 24)[0]
    output = subprocess.check_output([nm, "--defined-only", kernel], text=True)
    symbols = {}
    for line in output.splitlines():
        fields = line.split()
        if len(fields) == 3:
            address, _, name = fields
            symbols[name] = int(address, 16)
    try:
        if entry != symbols["_start"]:
            raise RuntimeError("The kernel ELF entry does not point to _start")
        bss_size = symbols["__bss_end"] - symbols["__bss_start"]
        points = {
            symbols["_start"]: Step(
                "CPU 执行内核第一条指令", "入口先屏蔽中断，再准备内核的运行环境。",
                "_start", "boot.S", "msr daifset, #15", boot=True,
            ),
            symbols["boot_stack_ready"]: Step(
                "设好内核栈", "SP 指向预留栈的顶端，后面的 C 函数可用它存放局部数据。",
                f"栈顶 0x{symbols['__stack_top']:08x}", "boot.S", "mov sp, x0", boot=True,
            ),
            symbols["boot_vectors_ready"]: Step(
                "装好异常入口", "VBAR_EL1 记录向量表的地址，CPU 可据此找到处理代码。",
                f"表地址 0x{symbols['exception_vectors']:08x}", "boot.S",
                "msr vbar_el1, x0", boot=True,
            ),
            symbols["boot_bss_ready"]: Step(
                "完成 BSS 初始化",
                "BSS 为 0 字节，清零循环直接跳过。" if bss_size == 0
                else f"清零 {bss_size} 字节，让未初始化的全局变量从零开始。",
                source="boot.S",
                code="b.hs boot_bss_ready" if bss_size == 0 else "str xzr, [x0], #8",
                boot=True,
            ),
            symbols["kernel_main"]: Step(
                "汇编跳入 C 内核", "BL 跳到 kernel_main，内核从这里开始准备串口。",
                "kernel_main", "boot.S", "bl kernel_main", boot=True,
            ),
            symbols["debug_uart_ready"]: Step(
                "配置好 PL011 串口", "先关闭串口，设置 8 位数据和 FIFO，再打开收发。",
                "UART 控制寄存器 0x09000030", "kernel.c",
                "UART_CR = UART_ENABLE | UART_TX_ENABLE | UART_RX_ENABLE;", boot=True,
            ),
            symbols["uart_getc"]: Step(
                "准备轮询 UART 接收状态", "反复读 0x09000018，有数据才读 0x09000000。",
                "uart_getc", "kernel.c", "while ((UART_FR & UART_RX_EMPTY) != 0) {",
                boot=True,
            ),
            symbols["exception_vectors"] + 0x200: Step(
                "CPU 进入同步异常", "BRK 触发同步异常，CPU 跳到 EL1 的向量入口。",
                "EL1 + 0x200", "vectors.S", "vector 0x200",
            ),
            symbols["trap_registers_saved"]: Step(
                "保存寄存器完成", "异常栈已保存 X0–X30、返回地址和处理器状态。",
                "trap_registers_saved", "vectors.S", "stp x0, x1, [sp, #RETURN_STATE]",
            ),
            symbols["handle_el1_sync"]: Step(
                "进入 C 异常处理程序", "检查 ESR 和出错地址，识别 Shell 的 BRK #0x42。",
                "handle_el1_sync", "kernel.c", "unsigned int comment = syndrome & 0xffff;",
            ),
            symbols["trap_restore_registers"]: Step(
                "准备恢复寄存器", "处理程序已返回。把返回地址加 4，再从栈里恢复寄存器。",
                "trap_restore_registers", "vectors.S", "add x0, x0, #4",
            ),
            symbols["trap_eret"]: Step(
                "寄存器已恢复，准备 ERET", "内核栈已切回。ERET 会恢复执行状态并跳转到新地址。",
                "trap_eret", "vectors.S", "eret",
            ),
            symbols["trap_resume"]: Step(
                "ERET 已返回", "CPU 到了 BRK 后面的 RET，接下来返回 Shell。",
                "trap_resume", "vectors.S", "ret", "trap_resume:",
            ),
            symbols["exception_report"]: Step(
                "内核报告异常", "读取并打印触发异常的指令地址和原因。",
                "exception_report", "kernel.c", "uart_put_hex(pc);",
            ),
        }
    except KeyError as error:
        raise RuntimeError(f"Missing ELF symbol: {error.args[0]}") from error
    return entry, points


class DebugWire:
    """The small subset of GDB remote packets used by this client."""

    def __init__(self, connection):
        self.connection = connection

    def read_byte(self):
        byte = self.connection.recv(1)
        if not byte:
            raise RuntimeError("QEMU closed the debug connection")
        return byte

    def send(self, payload):
        body = payload.encode("ascii")
        checksum = f"{sum(body) & 0xff:02x}".encode("ascii")
        self.connection.sendall(b"$" + body + b"#" + checksum)
        if self.read_byte() != b"+":
            raise RuntimeError(f"QEMU rejected debug packet: {payload}")

    def receive(self):
        if self.read_byte() != b"$":
            raise RuntimeError("Expected a GDB remote reply from QEMU")
        body = bytearray()
        while (byte := self.read_byte()) != b"#":
            body.extend(byte)
        checksum = int(self.read_byte() + self.read_byte(), 16)
        if checksum != sum(body) & 0xff:
            raise RuntimeError("Invalid GDB remote checksum")
        self.connection.sendall(b"+")
        return body.decode("ascii")

    def breakpoint(self, address, enable):
        operation = "Z" if enable else "z"
        self.send(f"{operation}1,{address:x},4")
        if self.receive() != "OK":
            raise RuntimeError(f"Could not update breakpoint at 0x{address:x}")

    def stopped_pc(self):
        stop = self.receive()
        if not stop.startswith(("T", "S")):
            raise RuntimeError(f"Unexpected debugger stop reply: {stop}")
        self.send("g")
        # With QEMU's default AArch64 register packet: x0-x30, then SP, then PC.
        pc = bytes.fromhex(self.receive()[512:528])
        if len(pc) != 8:
            raise RuntimeError("QEMU did not provide the AArch64 PC")
        return int.from_bytes(pc, "little")


class Trace:
    def __init__(self, guest, wire, breakpoints, entry):
        self.guest = guest
        self.wire = wire
        self.breakpoints = breakpoints
        self.events = [
            Step(
                "Make 准备内核产物", "$< 是输入源码，$@ 是输出目标文件，最后由 LLD 链接。",
                "构建目标已就绪，可复用已有产物", "Makefile",
                '$(CLANG) $(TARGET) -c "$<" -o "$@"',
            ),
            Step(
                "ELF 记录内核入口", "链接脚本指定 _start，链接器把地址写进 ELF 头。",
                f"ELF 入口 0x{entry:08x}", "linker.ld", "ENTRY(_start)",
            ),
            Step(
                "QEMU 建好虚拟板", "virt 提供 ARM64 CPU、RAM 和 PL011。调试连接已建立。",
                "QEMU GDB 接口已连接", "Makefile",
                "QEMU_FLAGS := -machine virt,secure=off,virtualization=off -cpu cortex-a53 -m 128M \\",
            ),
        ]
        self.selected = None
        self.lines = deque(maxlen=200)
        self.line = ""
        self.running = False
        self.fast_boot = False
        self.shell_seen = False
        self.reporting_exception = False
        self.returning_to_shell = False
        self.previous_exception_stop = None
        self.halted = False
        self.command = None
        self.input_overflow = False
        self.reading_command = False
        for address in breakpoints:
            wire.breakpoint(address, enable=True)

    def continue_guest(self):
        self.wire.send("c")
        self.running = True

    def read_ready(self):
        connection = self.wire.connection
        sources = [self.guest.stdout]
        if self.running:
            sources.append(connection)
        ready, _, _ = select.select(sources, [], [], 0)
        if self.guest.stdout in ready:
            data = os.read(self.guest.stdout.fileno(), 4096)
            if not data:
                raise RuntimeError("QEMU closed the serial console")
            self.read_console(data)
        if connection in ready:
            pc = self.wire.stopped_pc()
            step = self.breakpoints.get(pc)
            if step is not None:
                self.wire.breakpoint(pc, enable=False)
                if step.boot:
                    del self.breakpoints[pc]
                else:
                    # Rearm the previous stop once execution reaches a different address.
                    if self.previous_exception_stop not in (None, pc):
                        self.wire.breakpoint(self.previous_exception_stop, enable=True)
                    self.previous_exception_stop = pc
                if step.evidence == "exception_report":
                    self.reporting_exception = True
                elif step.evidence == "trap_resume":
                    self.returning_to_shell = True
            else:
                step = Step("CPU 暂停", "调试接口报告 CPU 已暂停。")
            self.events.append(replace(step, evidence=f"{step.evidence}  PC 0x{pc:08x}".strip()))
            self.running = False
            if self.fast_boot and step.boot:
                self.continue_guest()

    def read_console(self, data):
        for byte in data:
            if byte == 10:
                self.lines.append(self.line)
                self.record_line()
                self.line = ""
            elif byte == 7 and self.reading_command:
                self.input_overflow = True
            elif byte == 8:
                self.line = self.line[:-1]
            elif 32 <= byte <= 126:
                self.line += chr(byte)
                if self.line == "> " and self.command is None:
                    self.reading_command = True
                    if not self.shell_seen:
                        self.events.append(Step(
                            "终端收到 Shell 提示符",
                            "内核逐字节把启动消息和提示符写到串口。",
                            "串口提示符 > ", "kernel.c", "UART_DR = (uint8_t)byte;",
                        ))
                        self.shell_seen = True
                    elif self.returning_to_shell:
                        self.events.append(Step(
                            "已回到 Shell", "新提示符已写到串口，可以继续输入命令。",
                            "串口提示符 > ", "kernel.c", 'uart_puts("> ");',
                        ))
                        self.returning_to_shell = False

    def record_line(self):
        if self.reporting_exception:
            if self.line == "Kernel halted.":
                self.halted = True
                self.events.append(Step(
                    "内核已停机", "诊断输出完成，CPU 进入等待循环。",
                    "串口输出", "kernel.c", '__asm__ volatile("wfe");',
                ))
        elif self.reading_command:
            self.reading_command = False
            entered = self.line[2:]
            name = entered.partition(" ")[0]
            if name or self.input_overflow:
                self.command = (name, self.input_overflow)
                self.events.append(Step(
                    f"收到命令 {entered}" if entered else "收到串口输入",
                    "按回车后，内核处理刚收到的一行。",
                    "串口输入回显", "kernel.c", "run_command(line);",
                ))
            self.input_overflow = False
        elif self.command is not None:
            name, overflow = self.command
            if overflow:
                step = Step("输入太长", "一行最多 127 个字符，内核已丢弃这行。")
            elif name == "trap":
                if self.line == "BRK #0x42 handled.":
                    self.command = None
                return
            elif name == "echo":
                step = Step("内核回显文本", "echo 把命令后面的文本发回串口。",
                            source="kernel.c", code="uart_puts(arguments);")
            elif self.line == "Unknown command. Type help.":
                step = Step(
                    "命令未识别", "Shell 找不到这条命令。输入 help 查看列表。",
                    source="kernel.c",
                    code=r'uart_puts("Unknown command. Type help.\r\n");',
                )
            elif name == "help":
                step = Step("内核列出可用命令", "可用命令有 help、echo 和 trap。")
            else:
                step = Step("内核写回串口", "左侧显示内核返回的内容。")
            self.events.append(replace(step, evidence="串口输出"))
            self.command = None


def wrap_cells(value, width):
    """Wrap Chinese and ASCII to terminal column widths."""
    line = ""
    used = 0
    for char in value:
        cells = 2 if unicodedata.east_asian_width(char) in ("W", "F") else 1
        if used + cells > width:
            yield line
            line = ""
            used = 0
        line += char
        used += cells
    yield line


def draw(screen, trace):
    screen.erase()
    height, width = screen.getmaxyx()

    def write(y, x, value, limit, style=0):
        if y < height and limit > 0:
            screen.addstr(y, x, next(wrap_cells(value, limit)), style)

    if height < 18 or width < 70:
        write(0, 0, "请把终端调整到至少 70 列 × 18 行。", width - 1)
        screen.refresh()
        return

    split = width // 2
    right = width - split - 3
    screen.vline(2, split, curses.ACS_VLINE, height - 4)
    write(0, 1, "VibeOS / Live Debug", width - 2, curses.A_BOLD)
    write(2, 1, "串口控制台", split - 2, curses.A_BOLD)
    write(2, split + 2, "执行记录  ↑↓ 回看", right, curses.A_BOLD)

    display_lines = [
        line[index:index + split - 2]
        for line in (*trace.lines, trace.line)
        for index in range(0, max(1, len(line)), split - 2)
    ]
    for row, line in enumerate(display_lines[-(height - 6):], start=4):
        write(row, 1, line, split - 2)

    if trace.events:
        detail_top = height - 10
        capacity = detail_top - 5
        selected = len(trace.events) - 1 if trace.selected is None else trace.selected
        first = min(selected, max(0, len(trace.events) - capacity))
        for index, step in enumerate(trace.events[first:first + capacity], start=first):
            current = index == selected
            write(4 + index - first, split + 2, ("> " if current else "  ") + step.title,
                  right, curses.A_REVERSE if current else curses.A_NORMAL)

        step = trace.events[selected]
        write(detail_top, split + 2, "这一步在做什么", right, curses.A_BOLD)
        for offset, line in enumerate(list(wrap_cells(step.explanation, right))[:2], start=1):
            write(detail_top + offset, split + 2, line, right)
        write(detail_top + 3, split + 2, step.evidence, right, curses.A_DIM)
        location, code = source_excerpt(step.source, step.code, step.anchor)
        write(detail_top + 4, split + 2, location, right, curses.A_BOLD)
        for offset, line in enumerate(list(wrap_cells(code, right))[:2], start=5):
            write(detail_top + offset, split + 2, line, right)

    if trace.halted:
        status = "已停机  |  ↑↓ 回看  |  Ctrl+X 退出"
    elif trace.running and trace.shell_seen:
        status = "等待输入  |  试试 help、echo hi 或 trap  |  Ctrl+X 退出"
    elif trace.running:
        status = "运行中  |  Ctrl+X 退出"
    else:
        status = "已暂停  |  Ctrl+N 下一步  |  Ctrl+R 跑到 Shell  |  Ctrl+X 退出"
        if trace.events and not trace.events[-1].boot:
            status = "已暂停  |  Ctrl+N 下一步  |  ↑↓ 回看  |  Ctrl+X 退出"
    write(height - 2, 1, status, width - 2)
    screen.refresh()


def interface(screen, trace):
    curses.curs_set(0)
    curses.raw()
    screen.timeout(50)
    trace.continue_guest()
    while True:
        trace.read_ready()
        draw(screen, trace)
        key = screen.getch()
        if key in (3, 24):  # Ctrl+C or Ctrl+X
            return
        if key in (curses.KEY_UP, curses.KEY_DOWN) and trace.events:
            last = len(trace.events) - 1
            current = last if trace.selected is None else trace.selected
            target = current - 1 if key == curses.KEY_UP else current + 1
            trace.selected = min(last, max(0, target))
            if trace.selected == last:
                trace.selected = None
            continue
        if not trace.running:
            if key == 14 or (key == 18 and trace.events[-1].boot):
                trace.selected = None
                trace.fast_boot = key == 18  # Ctrl+R
                trace.continue_guest()
            continue
        if trace.halted:
            continue
        if key in (10, 13, curses.KEY_ENTER):
            os.write(trace.guest.stdin.fileno(), b"\r")
        elif key in (8, 127, curses.KEY_BACKSPACE):
            os.write(trace.guest.stdin.fileno(), b"\x7f")
        elif 32 <= key <= 126:
            os.write(trace.guest.stdin.fileno(), bytes([key]))


def connect(connection, path, guest):
    deadline = time.monotonic() + 5
    while True:
        try:
            connection.connect(path)
            return
        except (FileNotFoundError, ConnectionRefusedError):
            if guest.poll() is not None or time.monotonic() >= deadline:
                detail = os.read(guest.stdout.fileno(), 4096) if guest.poll() is not None else b""
                raise RuntimeError("Could not connect to QEMU. " + detail.decode(errors="replace"))
            time.sleep(0.02)


def main(nm, kernel, *qemu):
    entry, points = kernel_layout(nm, kernel)
    with tempfile.TemporaryDirectory(prefix="vibeos-", dir="/tmp") as directory:
        path = str(Path(directory) / "gdb.sock")
        command = [
            *qemu,
            "-chardev", f"socket,id=debug,path={path},server=on,wait=off",
            "-gdb", "chardev:debug", "-S",
        ]
        with subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
        ) as guest, socket.socket(socket.AF_UNIX) as connection:
            try:
                connection.settimeout(2)
                connect(connection, path, guest)
                trace = Trace(guest, DebugWire(connection), points, entry)
                curses.wrapper(interface, trace)
            finally:
                connection.close()
                if guest.poll() is None:
                    guest.terminate()
                    try:
                        guest.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        guest.kill()


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except (OSError, RuntimeError, curses.error, subprocess.CalledProcessError) as error:
        sys.exit(f"Debug client: {error}")
    except KeyboardInterrupt:
        pass
