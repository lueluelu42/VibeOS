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
Commands: help, echo [text], trap (halts)
> echo hello
hello
```

输入 `trap` 可以触发一条 ARM64 断点指令。内核会打印异常向量偏移、异常发生时的指令地址和异常原因寄存器，然后停机。按 Ctrl+C 退出 QEMU。

`make test` 会启动一个独立的 QEMU 实例，检查启动、串口交互和断点异常诊断。

## 从启动读起

1. `linker.ld` 规定内核在内存中的布局，并把入口设为 `_start`。QEMU 的 `-kernel` 负责加载 ELF。
2. `boot.S` 设置栈指针和 EL1 异常向量基地址，清零 BSS，然后调用 C 函数 `kernel_main`。
3. `kernel.c` 访问 QEMU 模拟的 PL011 串口寄存器，先打印启动消息，再读入命令并回复。串口地址目前固定为目标虚拟板的地址。
4. 发生异常时，CPU 跳到 `vectors.S` 中对应的表项。表项切换到专用异常栈，再把寄存器交给 C 代码打印。外部中断仍处于屏蔽状态。

启动顺序参考了 [VibeOS 的首次开发记录](https://github.com/kaansenol5/VibeOS/blob/main/SESSION_LOG_1.md#session-1)，自动验收参考了 [Ginux 的独立内核实验](https://github.com/gmkurtzer/ginux/tree/bootable-kernel)。本项目独立编写。
