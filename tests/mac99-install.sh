#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Runs in the live VM with only the fresh qcow2 attached.
set -euxo pipefail

disk=/dev/sda
test "$(lsblk -dno MODEL "$disk")" = 'QEMU HARDDISK'
test "$(blockdev --getsz "$disk")" = 33554432
test "$(lsblk -nro TYPE "$disk")" = disk

mac-fdisk "$disk" <<'PARTITIONS'
i
33554432
C
64
32M
bootstrap
Apple_Bootstrap
c
65600
14G
root
c
29425728
1G
swap
w
y
q
PARTITIONS

udevadm settle
test -b /dev/sda2
test -b /dev/sda3
test -b /dev/sda4
mkfs.ext4 -q /dev/sda3
mount -t ext4 /dev/sda3 /mnt
test "$(findmnt -n -o SOURCE /mnt)" = /dev/sda3
mkswap /dev/sda4
swapon /dev/sda4

install -d /mnt/etc
printf '%s\n' KEYMAP=us >/mnt/etc/vconsole.conf
test "$(pacman-conf Architecture)" = powerpc
sed -i -e 's/^ParallelDownloads.*/ParallelDownloads = 1/' \
    -e '/^\[options\]/a NoProgressBar' /etc/pacman.conf
pacstrap -P /mnt base linux-lts-6.1 grub hfsutils archpower-keyring
test -s /mnt/boot/initramfs-linux-lts-6.1.img

hformat /dev/sda2
install -d /mnt/boot/grub
mount -t hfs /dev/sda2 /mnt/boot/grub
genfstab -U /mnt >/mnt/etc/fstab
printf '%s\n' mac99-test >/mnt/etc/hostname
printf '%s\n' LANG=C.UTF-8 >/mnt/etc/locale.conf
cat >>/mnt/etc/default/grub <<'GRUB'

GRUB_CMDLINE_LINUX_DEFAULT="console=ttyPZ0,115200 loglevel=7"
GRUB_TERMINAL=console
GRUB_TIMEOUT=3
GRUB_DISABLE_OS_PROBER=true
GRUB
arch-chroot /mnt grub-mkconfig -o /boot/grub/grub.cfg
arch-chroot /mnt grub-install --target=powerpc-ieee1275 --no-nvram
sync
echo MAC99_INSTALL_OK
