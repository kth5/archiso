#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Smoke-test the 32-bit ArchPOWER NewWorld installer on QEMU."""

import argparse
import base64
import errno
import hashlib
import os
from pathlib import Path
import pty
import re
import select
import subprocess
import tempfile
import time
import tty


KERNELS = ("linux", "linux-lts-6.1")
ROOT = Path(__file__).resolve().parents[1]
LOGIN = rb"\n[^\r\n]+ login: "


def inspect(iso, results):
    size = iso.stat().st_size / 1024**2
    print(f"ISO size {size:.1f} MiB", flush=True)
    if size > 700:
        raise ValueError("ISO exceeds the 700 MiB optical media limit")
    if size > 650:
        print("ISO exceeds the 650 MiB target for older optical drives", flush=True)

    report = results / "iso.log"
    with tempfile.TemporaryDirectory(prefix="inspect-", dir=results) as directory:
        stage = Path(directory)
        paths = {
            "/boot/grub/grub.cfg": "grub.cfg",
            "/boot/yaboot.conf": "yaboot.conf",
            "/arch/boot/ppc": "boot",
            "/arch/ppc": "root",
        }
        command = ["xorriso", "-no_rc", "-indev", str(iso), "-pvd_info",
                   "-report_system_area", "plain", "-osirrox", "on"]
        for source, name in paths.items():
            command.extend(("-extract", source, str(stage / name)))
        with report.open("wb") as log:
            subprocess.run(command, stdout=log, stderr=subprocess.STDOUT,
                           env=dict(os.environ, LC_ALL="C"), check=True)

        metadata = report.read_text()
        label_match = re.search(r"^Volume id\s*:\s*'?(ARCH_\d{6})'?\s*$", metadata, re.M)
        if not label_match or "HFSPLUS_Hybrid" not in metadata or "Apple_HFS" not in metadata:
            raise ValueError(f"Missing ArchPOWER volume label or HFS+ partition in {report}")
        label = label_match[1]
        grub = (stage / "grub.cfg").read_text()
        for config in (grub, (stage / "yaboot.conf").read_text()):
            if set(re.findall(r"\barchisolabel=([^\s\"']+)", config)) != {label}:
                raise ValueError(f"Boot configuration labels differ from {label}")

        entries = re.split(r"^\s*menuentry\s+", grub, flags=re.M)[1:]
        serial_indices = {}
        for kernel in KERNELS:
            kernel_path = f"/arch/boot/ppc/vmlinuz-{kernel}"
            matches = [
                index for index, entry in enumerate(entries)
                if re.search(rf"^\s*linux\s+{re.escape(kernel_path)}\s+.*\bconsole=ttyPZ0(?:,\d+)?(?:\s|$)",
                             entry, re.M)
            ]
            if len(matches) != 1:
                raise ValueError(f"Expected one PowerMac serial GRUB entry for {kernel}")
            index = matches[0]
            title = re.match(r"""(['"])(.*?)\1""", entries[index])
            if not title:
                raise ValueError(f"Expected a quoted GRUB menu title for {kernel}")
            serial_indices[kernel] = (index, title[2])
            with (stage / "boot" / f"vmlinuz-{kernel}").open("rb") as binary:
                header = binary.read(20)
            if not header.startswith(b"\x7fELF\x01\x02") or header[18:20] != b"\x00\x14":
                raise ValueError(f"{kernel} is not a 32-bit big-endian PowerPC ELF")
            if not (stage / "boot" / f"initramfs-{kernel}.img").stat().st_size:
                raise ValueError(f"Empty initramfs for {kernel}")

        root = stage / "root"
        expected = re.fullmatch(r"([a-fA-F0-9]{128}) [ *]airootfs\.sfs\s*",
                                (root / "airootfs.sha512").read_text())
        digest = hashlib.sha512()
        with (root / "airootfs.sfs").open("rb") as image:
            if image.read(4) != b"hsqs":
                raise ValueError("Live root is not SquashFS")
            image.seek(0)
            for block in iter(lambda: image.read(1024 * 1024), b""):
                digest.update(block)
        if not expected or digest.hexdigest() != expected[1].lower():
            raise ValueError("Live root SHA-512 mismatch")
        return serial_indices


class SerialVM:
    def __init__(self, arguments, log, timeout):
        self.arguments = arguments
        self.log_path = log
        self.timeout = timeout
        self.pending = b""

    def __enter__(self):
        self.master, slave = pty.openpty()
        self.log = self.log_path.open("wb")
        try:
            tty.setraw(slave)
            self.process = subprocess.Popen(
                ["qemu-system-ppc", *self.arguments], stdin=slave, stdout=slave, stderr=slave
            )
        except BaseException:
            self.log.close()
            os.close(self.master)
            raise
        finally:
            os.close(slave)
        return self

    def __exit__(self, *_):
        try:
            if self.process.poll() is None:
                self.process.terminate()
                try:
                    self.process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait()
        finally:
            os.close(self.master)
            self.log.close()

    def send(self, data):
        while data:
            data = data[os.write(self.master, data):]

    def expect(self, pattern, stage, timeout=None):
        deadline = time.monotonic() + (self.timeout if timeout is None else timeout)
        while True:
            match = re.search(pattern, self.pending)
            if match:
                self.pending = self.pending[match.end():]
                return match[0]
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not select.select([self.master], [], [], remaining)[0]:
                raise RuntimeError(f"Timed out during {stage}. See {self.log_path}")
            try:
                data = os.read(self.master, 16384)
            except OSError as error:
                if error.errno != errno.EIO:
                    raise
                data = b""
            if not data:
                raise RuntimeError(f"QEMU exited during {stage}. See {self.log_path}")
            self.log.write(data)
            self.log.flush()
            self.pending = (self.pending + data)[-65536:]


def machine(ram):
    return ["-M", "mac99", "-cpu", "7400", "-m", str(ram), "-nographic", "-no-reboot"]


def drive(disk, snapshot=False):
    path = str(disk).replace(",", ",,")
    options = f"file={path},format=qcow2,if=ide"
    return ["-drive", options + (",snapshot=on" if snapshot else "")]


def live(iso, kernel, entries, ram, log, timeout, install_disk=None, install_timeout=None):
    args = machine(ram) + ["-boot", "order=d", "-cdrom", str(iso)]
    network = "user,model=sungem"
    if install_disk:
        args += drive(install_disk)
    else:
        network += ",restrict=on"
    with SerialVM(args + ["-nic", network], log, timeout) as vm:
        vm.expect(re.escape(entries[KERNELS[-1]][1].encode()), "GRUB menu")
        for _ in range(entries[kernel][0]):
            vm.send(b"\x1b[B")
            time.sleep(0.12)
        vm.send(b"\r")
        vm.expect(LOGIN, f"{kernel} serial login")
        vm.send(b"root\r")
        vm.expect(rb"root@archiso", "live root shell")
        # The boot test uses the VM's host-supplied RTC and restricted networking.
        command = (
            f"if grep -Fq 'BOOT_IMAGE=/arch/boot/ppc/vmlinuz-{kernel} ' /proc/cmdline && "
            "test \"$(uname -m)\" = ppc && test \"$(getconf LONG_BIT)\" = 32 && "
            "LC_ALL=C lscpu | grep -q 'Byte Order:.*Big Endian' && "
            "test \"$(findmnt -n -o FSTYPE /run/archiso/bootmnt)\" = iso9660 && "
            "test \"$(findmnt -n -o FSTYPE /)\" = overlay && "
            "free -m && df -h /run/archiso/cowspace && "
            "systemctl stop systemd-time-wait-sync.service && "
            "systemctl start pacman-init.service && "
            "test \"$(findmnt -n -o FSTYPE /etc/pacman.d/gnupg)\" = tmpfs; "
            "then echo MAC99_LIVE_OK; else echo MAC99_LIVE_FAILED; fi"
        )
        vm.send(command.encode() + b"\r")
        status = vm.expect(rb"\nMAC99_LIVE_(?:OK|FAILED)\r+\n", "live root and keyring checks")
        if b"FAILED" in status:
            raise RuntimeError(f"Live root or keyring check failed. See {log}")
        if install_disk:
            payload = base64.encodebytes((ROOT / "tests/mac99-install.sh").read_bytes())
            vm.send(b"base64 -d >/run/mac99-install.sh <<'MAC99_SCRIPT'\r"
                    + payload.replace(b"\n", b"\r") + b"MAC99_SCRIPT\r")
            vm.send(b"if bash /run/mac99-install.sh; then systemctl poweroff; "
                    b"else echo MAC99_INSTALL_FAILED; fi\r")
            status = vm.expect(rb"\nMAC99_INSTALL_(?:OK|FAILED)\r+\n",
                               "pacstrap and GRUB installation", install_timeout)
            if b"FAILED" in status:
                raise RuntimeError(f"Installation failed. See {log}")
            vm.expect(rb"(?:reboot: Power down|QEMU: Terminated)", "installer shutdown")
            vm.process.wait(timeout=10)
    print(f"PASS live {kernel} at {ram} MiB ({log.name})", flush=True)


def disk_boot(disk, ram, log, timeout):
    args = machine(ram) + ["-boot", "order=c", "-prom-env", r"boot-device=hd:,\grub",
                           "-nic", "none"] + drive(disk, snapshot=True)
    with SerialVM(args, log, timeout) as vm:
        # Check the transcript as a whole because swap and getty can start concurrently.
        vm.expect(LOGIN, f"installed system serial login at {ram} MiB")
        transcript = log.read_bytes()
        if not re.search(rb"EXT4-fs \(sda\d+\): mounted filesystem", transcript):
            raise ValueError(f"No ext4 root mount in {log}")
        if not re.search(rb"Adding \d+k swap on /dev/sda\d+", transcript):
            vm.expect(rb"Adding \d+k swap on /dev/sda\d+", "installed swap activation")
    print(f"PASS installed disk at {ram} MiB ({log.name})", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("iso", nargs="?", type=Path, help="built releng-ppc ISO")
    parser.add_argument("--build", action="store_true", help="run mkarchiso first on a PPC-capable Linux builder")
    parser.add_argument("--inspect-only", action="store_true", help="validate the ISO without booting QEMU")
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--disk", type=Path, help="boot an existing mac99 qcow2 with ext4 root and swap")
    target.add_argument("--install", action="store_true", help="install over the network onto a new 16 GiB qcow2")
    parser.add_argument("--ram", type=int, help="test both kernels and the installed disk at this RAM size in MiB")
    parser.add_argument("--timeout", type=int, default=300, help="seconds per boot checkpoint (default: 300)")
    parser.add_argument("--install-timeout", type=int, default=1800, help="seconds for pacstrap and GRUB (default: 1800)")
    parser.add_argument("--results", type=Path, help="new directory for logs and test artifacts")
    options = parser.parse_args()
    if options.build == (options.iso is not None):
        parser.error("supply an ISO or --build")
    if options.build and (os.uname().sysname != "Linux" or os.geteuid() != 0):
        parser.error("--build requires root on a PPC-capable Linux builder")
    if options.inspect_only and (options.disk or options.install):
        parser.error("--inspect-only cannot be combined with disk tests")
    if (options.ram is not None and options.ram <= 0) or min(options.timeout, options.install_timeout) <= 0:
        parser.error("RAM and timeouts must be positive")

    try:
        disk = options.disk.resolve(strict=True) if options.disk else None
        if disk and not disk.is_file():
            raise ValueError("The installed disk must be a regular qcow2 file")
        if options.results:
            results = options.results.resolve()
            results.mkdir(parents=True)
        else:
            output = ROOT / "out"
            output.mkdir(exist_ok=True)
            results = Path(tempfile.mkdtemp(prefix="mac99-tests-", dir=output))
        print(f"Results in {results}", flush=True)
        if options.build:
            with (results / "build.log").open("wb") as log:
                subprocess.run(
                    [str(ROOT / "archiso/mkarchiso"), "-v", "-w", str(results / "work"),
                     "-o", str(results), str(ROOT / "configs/releng-ppc")],
                    stdout=log, stderr=subprocess.STDOUT, check=True,
                )
            with (results / "build.log").open(errors="replace") as log:
                build_log = log.read()
            if re.search(r"==> ERROR:|The image may not be complete", build_log):
                raise ValueError(f"Initramfs build reported errors. See {results / 'build.log'}")
            (iso,) = results.glob("archpower-*-ppc.iso")
        else:
            iso = options.iso.resolve(strict=True)
            if not iso.is_file():
                raise ValueError("The ISO must be a regular file")
        entries = inspect(iso, results)
        print("PASS ISO structure, kernel architecture, and live root checksum", flush=True)
        if options.inspect_only:
            return

        matrix = [(kernel, options.ram or 1024) for kernel in KERNELS]
        if options.ram is None:
            matrix.append((KERNELS[-1], 512))
        if options.install:
            disk = results / "installed.qcow2"
            install_ram = options.ram or 1024
            subprocess.run(["qemu-img", "create", "-f", "qcow2", str(disk), "16G"], check=True)
            live(iso, KERNELS[-1], entries, install_ram, results / "install.log",
                 options.timeout, disk, options.install_timeout)
            print(f"PASS fresh install ({disk.name})", flush=True)
            matrix.remove((KERNELS[-1], install_ram))
        for kernel, ram in matrix:
            live(iso, kernel, entries, ram, results / f"{kernel}-{ram}.log", options.timeout)
        if disk:
            for ram in ((options.ram,) if options.ram else (1024, 512)):
                disk_boot(disk, ram, results / f"disk-{ram}.log", options.timeout)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"FAIL {error}\n")


if __name__ == "__main__":
    main()
