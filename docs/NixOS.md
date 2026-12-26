# Installing the dependencies on NixOS

`Install-deps.sh` does not support NixOS. Use the steps below instead.

## 1. Enable KVM and graphics

Add to `/etc/nixos/configuration.nix` (replace `youruser`):

```nix
{
  boot.kernelModules = [ "kvm-amd" ];   # Intel CPU: "kvm-intel"
  hardware.graphics.enable = true;      # needed for 3D
  users.users.youruser.extraGroups = [ "kvm" ];
}
```

Apply, then log out and back in:

```bash
sudo nixos-rebuild switch
ls -l /dev/kvm
```

Also enable virtualization (SVM / VT-x) in your BIOS/UEFI settings.

## 2. Get the tools (recommended: nix-shell)

From the repo root:

```bash
nix-shell nix/shell.nix
```

This installs nothing system-wide. It provides QEMU, swtpm, virglrenderer,
virt-firmware, gcc and util-linux, and sets `OVMF_DIR` and `OVMF_SECBOOT_DIR`.
Run the VM scripts from inside this shell.

## 3. Run a VM

```bash
mkdir -p ~/vm
DISK="$HOME/vm/anyos.qcow2" VARS="$HOME/vm/anyos_VARS.fd" ISO="$HOME/iso/linux.iso" \
  ./AnyOS/x64/UEFI/AnyOS_AMD64-UEFI.sh
```

Windows 11 (Secure Boot) needs the Secure Boot firmware folder:

```bash
OVMF_DIR="$OVMF_SECBOOT_DIR" \
DISK="$HOME/vm/win11.qcow2" VARS="$HOME/vm/win11_secboot.fd" ISO="$HOME/iso/win11.iso" \
  ./Windows/x64/UEFI/Windows11-SecureBoot-TPM-AMD64_UEFI.sh
```

Use the same for `UEFI-boot/mkovmf.sh` when you answer "y" to Secure Boot.

## ARM "BIOS" scripts

They boot U-Boot. Add it to the shell with:

```bash
nix-shell nix/shell.nix --arg armBios true
```

This cross-builds U-Boot if it is not in the binary cache, which takes a while.

## Alternative: install system-wide

```nix
{ pkgs, ... }: {
  environment.systemPackages = with pkgs; [
    qemu swtpm virglrenderer util-linux gcc python3Packages.virt-firmware
  ];
}
```

You then have to set `OVMF_DIR` yourself, so `nix-shell` is easier.

## Problems

| Symptom | Fix |
|---|---|
| `No access to /dev/kvm` | Check the `kvm` group (`id`), log in again, check BIOS virtualization |
| `OVMF missing` | Run the script inside `nix-shell nix/shell.nix` |
| Black window or GL errors | `GPU3D=false` |
| Old VARS file is read-only | `chmod 644 your_VARS.fd` |
