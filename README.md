# VibeOS

一个从零编写的 ARM64 实验操作系统。第一版运行在 QEMU 的 `virt` 虚拟板上，启动后通过串口接受 `help` 和 `echo` 命令。

## 构建和运行

依赖 Clang、LLD、Make、QEMU。自动测试还需要 Python 3。在 macOS 上可用 Homebrew 安装 LLD 和 QEMU，Clang 和 Make 可使用命令行开发者工具提供的版本。

```sh
brew install lld qemu
make run
```

```text
VibeOS ARM64 kernel booted
> help
Commands: help, echo [text], trap (demo)
> echo hello
hello
```

输入 `trap` 会执行内核里指定的 `BRK #0x42`。内核打印异常向量偏移、指令地址和原因寄存器，恢复寄存器，再用 `eret` 返回 Shell。其他未识别的异常会打印诊断并停机。按 Ctrl+C 退出 QEMU。

`make test` 会启动一个独立的 QEMU 实例，检查启动、串口交互和两次连续的断点恢复。

## 双栏调试客户端

在支持 curses 的终端中运行 `make debug`。这个目标还需要 LLVM 的 `llvm-nm`。如果它位于自定义路径，可以通过 `make debug LLVM_NM=/path/to/llvm-nm` 指定。

- 左侧是实时串口。跑到 Shell 后，可以直接输入 `help`、`echo hello` 或 `trap`。
- 右侧逐步解释内核在做什么，并显示对应源码。断点步骤显示暂停时的 PC，命令输入和结果来自实际串口。按 ↑ 和 ↓ 可回看。
- 客户端先停在 `_start`。按 Ctrl+N 逐步经过栈、异常向量、BSS、C 入口和 UART。Ctrl+R 会继续运行到 Shell，并保留实际命中的启动节点供回看。
- 输入 `trap` 后，用 Ctrl+N 依次经过同步异常入口、保存寄存器、C 处理程序、恢复寄存器、`eret` 和返回地址。看到新提示符后可再次输入 `trap`。按 Ctrl+X 退出。

## 从启动读起

1. `linker.ld` 规定内核在内存中的布局，并把入口设为 `_start`。QEMU 的 `-kernel` 负责加载 ELF。
2. `boot.S` 设置栈指针和 EL1 异常向量基地址，清零 BSS，然后调用 C 函数 `kernel_main`。
3. `kernel.c` 访问 QEMU 模拟的 PL011 串口寄存器，先打印启动消息，再读入命令并回复。串口地址目前固定为目标虚拟板的地址。
4. 同步异常进入 `vectors.S`，切到专用异常栈并保存 X0–X30、ELR 和 SPSR。C 处理程序确认指定的断点后，汇编把 ELR 加 4、恢复寄存器，再执行 `eret`。

启动顺序参考了 [VibeOS 的首次开发记录](https://github.com/kaansenol5/VibeOS/blob/main/SESSION_LOG_1.md#session-1)，自动验收参考了 [Ginux 的独立内核实验](https://github.com/gmkurtzer/ginux/tree/bootable-kernel)。本项目独立编写。
