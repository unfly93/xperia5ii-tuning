MYKPM_VERSION := 1.1.0
KP_DIR := ../../KernelPatch
CC := aarch64-linux-gnu-gcc

CFLAGS := -Wall -Wextra -Wno-unused-parameter -O2 \
          -fno-PIC -fno-asynchronous-unwind-tables -fno-unwind-tables \
          -fno-stack-protector -fno-common -ffreestanding \
          -mgeneral-regs-only -ffixed-x18 -mno-outline-atomics -fno-builtin \
          -DMYKPM_VERSION=\"$(MYKPM_VERSION)\"

INCLUDE_DIRS := . include patch/include linux/include linux/arch/arm64/include linux/tools/arch/arm64/include
INCLUDE_FLAGS := $(foreach dir,$(INCLUDE_DIRS),-I$(KP_DIR)/kernel/$(dir))

TARGET := xperia_ii_batt_guard_$(MYKPM_VERSION).kpm
OBJS := xperia_ii_batt_guard.o

all: $(TARGET)

$(TARGET): $(OBJS)
	$(CC) -r -o $@ $^

%.o: %.c Makefile
	$(CC) $(CFLAGS) $(INCLUDE_FLAGS) -c -o $@ $<

clean:
	rm -f $(OBJS) $(TARGET)
