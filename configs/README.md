mkarchiso profiles
==================

Three profiles remain: `releng-ppc` (32-bit PowerMac, NewWorld Open Firmware), `releng-ppc64` (64-bit PowerPC: POWER and PowerMac G5), and `releng-ppc64le` (OpenPOWER). Everything else (x86, PS3, Xbox 360, baseline) was removed.

| Profile | Target | Kernels | Boot modes |
|---|---|---|---|
| `releng-ppc` | 32-bit PowerMac (NewWorld) | `linux`, `linux-lts-6.1` | `pmac.yaboot`, `openpower.grub` |
| `releng-ppc64` | 64-bit PowerPC (PowerMac G5, POWER) | `linux-ppc64` | `pmac.yaboot`, `openpower.grub` |
| `releng-ppc64le` | OpenPOWER | `linux`, `linux-4k` | `openpower.grub` |

Supported boot modes are only `pmac.yaboot` and `openpower.grub`. mkarchiso no longer builds syslinux, UEFI, kboot or netboot images.

ISO layout
----------

mkarchiso builds the ISO with a single `xorriso -as mkisofs` call and no longer uses `grub-mkrescue`. Both boot modes make it an ISO 9660 + HFS+ hybrid with an Apple Partition Map (2048-byte blocks) and a protective MBR.

`openpower.grub` serves three kinds of firmware from the same `/boot/grub/grub.cfg`:

| Firmware | Entry point on the ISO |
|---|---|
| OpenPOWER petitboot | `/boot/grub/grub.cfg` |
| IBM POWER SMS (CHRP) | `/ppc/bootinfo.txt` → `/boot/grub/powerpc.elf` |
| PowerMac Open Firmware | blessed HFS+ folder `/System/Library/CoreServices`, `BootX` (type `tbxi`) → `/boot/grub/powerpc.elf` |

`/ppc/bootinfo.txt` is a copy of the profile's `bootinfo.txt`. `BootX` is a copy of the profile's `ofboot.b`, or of its `bootinfo.txt` if it has none (see below). mkarchiso builds `/boot/grub/powerpc-ieee1275/core.elf` with `grub-mkimage` from the build host's `/usr/lib/grub/powerpc-ieee1275`, copies it to `/boot/grub/powerpc.elf`, and adds xz-compressed modules. The build host therefore still needs the `grub` package, with its `powerpc-ieee1275` platform files, and `xz`. If `grub-render-label` is present, it draws the optional HFS+ volume label.

`pmac.yaboot` only adds yaboot and `yaboot.conf` to `/boot`. Firmware does not start yaboot on its own: run `boot cd:,\boot\yaboot` at the Open Firmware prompt.

Common settings
---------------

 * Root file system: squashfs with xz, 256 KiB blocks and dictionary to limit decompression memory.
 * Initramfs: gzip compression, with the minimal hook set.
 * Package lists contain only what installing ArchPOWER needs (`arch-install-scripts`, `mac-fdisk`, `hfsutils`/`hfsprogs`, `gptfdisk`, `parted`, `e2fsprogs`, `xfsprogs`, `btrfs-progs`, `grub`, `openssh`, `nano`).
 * Services for sound, cloud-init, Hyper-V, VMware, VirtualBox, ModemManager, iwd, and mirror selection were removed.

PowerMac profiles
-----------------

`releng-ppc` and `releng-ppc64` include the MountByLabel initramfs hook (`/dev/disk/by-label` for the CD and disks).

bootinfo.txt and ofboot.b
-------------------------

Every profile with `openpower.grub` must have a `bootinfo.txt`. mkarchiso installs it unchanged as `/ppc/bootinfo.txt` for IBM SMS. The PowerMac profiles (`releng-ppc`, `releng-ppc64`) also have an `ofboot.b`, which mkarchiso installs as `/System/Library/CoreServices/BootX`; without one, `BootX` is the `bootinfo.txt`. The NewWorld boot picker (Option at startup) shows the BootX description and icon.

`bootinfo.txt` follows the layout of GRUB's own `powerpc-ieee1275` `bootinfo.txt`: lowercase CHRP tags (`<chrp-boot>`, `<description>`, `<os-name>`, `<boot-script>`) and a standard `<icon size=64,64 color-space=3,3,2>` with one bitmap of space-separated 3-3-2 RGB bytes.

`ofboot.b` follows the `ofboot.b` from Debian's netinst CDs, which the boot picker lists: uppercase Apple tags, `MacRISC MacRISC3 MacRISC4` as `<COMPATIBLE>`, a Forth `<BOOT-SCRIPT>`, and an `<OS-BADGE-ICONS>` badge with normal, selected and mask bitmaps in the Mac 8-bit system palette. The badge may be up to 64×64; Debian's was 16×16, ours is 64×64. Its boot script is:

```
load-base release-load-area
boot &device;:,\boot\grub\powerpc.elf
```

Debian's version also ran `" screen" output`, which moves the console to the screen and would hide GRUB on a serial console, and chose a yaboot configuration by CPU, which GRUB does not need. Validation rejects an `ofboot.b` whose only boot command is not the one above.

`bootinfo.txt` must boot GRUB, and validation rejects a profile whose file does not contain this line:

```
<boot-script>boot &device;:,\boot\grub\powerpc.elf</boot-script>
```

SLOF, and SMS firmware derived from it, only matches the lowercase tags. It takes everything between `&device;:` and `</boot-script>` as the file path, so the script must stay on one line and cannot use `&partition;`. Keep the `,` after `&device;:`: the path becomes the boot path GRUB starts with, and GRUB reads everything before the first `,` as the partition. Without it, GRUB on SLOF finds no root device and stops at `grub rescue>`. GRUB's own IBM `bootinfo.txt` lacks the comma and has this problem. Regenerate both files with `make badge` (`scripts/mkbadge.py`), which writes the scripts and draws the logo: at 64×64 on a white background for `bootinfo.txt`, because its icon has no transparency, and at 64×64 with a mask for `ofboot.b`.

The [QEMU mac99 test guide](../docs/README.mac99.md) covers the 32-bit NewWorld build, boot, installation and memory checks.

Packages that the archive does not provide, such as `qemu-guest-agent`, are not included.

The `testing-any`+`testing` repos and the testing-only packages are enabled during development.
For release ISOs they are commented out.
