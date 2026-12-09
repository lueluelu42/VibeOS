CLANG ?= clang
LINKER ?= ld.lld
QEMU ?= qemu-system-aarch64
PYTHON ?= python3
LLVM_NM ?= $(or $(wildcard /opt/homebrew/opt/llvm/bin/llvm-nm),llvm-nm)
BUILD_DIR ?= build

TARGET := --target=aarch64-none-elf
CFLAGS := -std=c11 -O2 -Wall -Wextra -Werror -ffreestanding \
          -fno-stack-protector -fno-pic -mgeneral-regs-only
KERNEL := $(BUILD_DIR)/kernel.elf
OBJECTS := $(BUILD_DIR)/boot.o $(BUILD_DIR)/vectors.o $(BUILD_DIR)/kernel.o
QEMU_FLAGS := -machine virt,secure=off,virtualization=off -cpu cortex-a53 -m 128M \
              -display none -monitor none -serial stdio

.PHONY: all run debug test
all: $(KERNEL)

$(BUILD_DIR):
	mkdir -p "$@"

$(BUILD_DIR)/%.o: %.S | $(BUILD_DIR)
	$(CLANG) $(TARGET) -c "$<" -o "$@"

$(BUILD_DIR)/kernel.o: kernel.c | $(BUILD_DIR)
	$(CLANG) $(TARGET) $(CFLAGS) -c "$<" -o "$@"

$(KERNEL): $(OBJECTS) linker.ld
	$(LINKER) -T linker.ld -o "$@" $(OBJECTS)

run: $(KERNEL)
	$(QEMU) $(QEMU_FLAGS) -kernel "$(KERNEL)"

debug: $(KERNEL)
	$(PYTHON) debug_client.py "$(LLVM_NM)" "$(KERNEL)" \
		$(QEMU) $(QEMU_FLAGS) -kernel "$(KERNEL)"

test: $(KERNEL)
	$(PYTHON) smoke_test.py $(QEMU) $(QEMU_FLAGS) -kernel "$(KERNEL)"
