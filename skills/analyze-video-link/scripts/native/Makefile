CC ?= gcc
CFLAGS ?= -O3 -std=c11 -Wall -Wextra -fPIC
LDFLAGS ?= -shared -lm
TARGET := libreellens_dsp.so

.PHONY: all clean

all: $(TARGET)

$(TARGET): reellens_dsp.c
	$(CC) $(CFLAGS) reellens_dsp.c -o $(TARGET) $(LDFLAGS)

clean:
	rm -f $(TARGET)
