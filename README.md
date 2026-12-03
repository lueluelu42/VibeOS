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
Commands: help, echo [text]
> echo hello
hello
```

按 Ctrl+C 退出 QEMU。`make test` 会启动一个独立的 QEMU 实例，检查启动消息、命令输出、退格、换行和超长输入后的恢复。

## 从启动读起

1. `linker.ld` 规定内核在内存中的布局，并把入口设为 `_start`。QEMU 的 `-kernel` 负责加载 ELF。
2. `boot.S` 设置栈指针，清零存放未初始化全局变量的 BSS 区域，然后调用 C 函数 `kernel_main`。
3. `kernel.c` 访问 QEMU 模拟的 PL011 串口寄存器，先打印启动消息，再读入命令并回复。串口地址目前固定为目标虚拟板的地址。
4. `smoke_test.py` 用刚构建的内核启动 QEMU，从串口输出验证每条命令。

启动顺序参考了 [VibeOS 的首次开发记录](https://github.com/kaansenol5/VibeOS/blob/main/SESSION_LOG_1.md#session-1)，自动验收参考了 [Ginux 的独立内核实验](https://github.com/gmkurtzer/ginux/tree/bootable-kernel)。本项目独立编写。
