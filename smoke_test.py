"""Check boot and serial I/O against the actual QEMU guest."""

import os
import select
import subprocess
import sys
import time


def expect(guest, expected, transcript):
    deadline = time.monotonic() + 10
    start = len(transcript)
    while expected not in transcript[start:]:
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not select.select([guest.stdout], [], [], remaining)[0]:
            raise AssertionError(f"Timed out waiting for {expected!r}")
        chunk = os.read(guest.stdout.fileno(), 4096)
        if not chunk:
            raise AssertionError(f"QEMU exited while waiting for {expected!r}")
        transcript.extend(chunk)


def main(command):
    transcript = bytearray()
    with subprocess.Popen(
        command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
    ) as guest:
        try:
            expect(guest, b"VibeOS ARM64 kernel booted\r\n> ", transcript)
            cases = (
                (b"help\r\n", b"help\r\nCommands: help, echo [text]\r\n> "),
                (b"echo hello\r", b"echo hello\r\nhello\r\n> "),
                (b"echo ox\x7fk\n", b"echo ox\b \bk\r\nok\r\n> "),
                (b"oops\r", b"oops\r\nUnknown command. Type help.\r\n> "),
                (b"x" * 128 + b"\r", b"\r\nInput too long.\r\n> "),
                (b"echo recovered\r", b"echo recovered\r\nrecovered\r\n> "),
            )
            for request, expected in cases:
                guest.stdin.write(request)
                guest.stdin.flush()
                expect(guest, expected, transcript)
        except AssertionError:
            sys.stderr.buffer.write(transcript)
            raise
        finally:
            if guest.poll() is None:
                guest.terminate()
                try:
                    guest.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    guest.kill()
    print("PASS: boot and all six serial-console checks")


if __name__ == "__main__":
    main(sys.argv[1:])
