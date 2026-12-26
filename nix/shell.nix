# Dev shell with everything the VM scripts need on NixOS.
#   nix-shell nix/shell.nix
#   nix-shell nix/shell.nix --arg armBios true   (adds U-Boot, may compile)
{ pkgs ? import <nixpkgs> { }, armBios ? false }:

let
  # The scripts expect Arch-style file names, so link them under those names.
  ovmf = pkgs.runCommand "ovmf-arch-names" { } ''
    mkdir $out
    ln -s ${pkgs.OVMF.fd}/FV/OVMF_CODE.fd $out/OVMF_CODE.4m.fd
    ln -s ${pkgs.OVMF.fd}/FV/OVMF_VARS.fd $out/OVMF_VARS.4m.fd
  '';
  ovmfSecboot = pkgs.runCommand "ovmf-secboot-arch-names" { } ''
    mkdir $out
    ln -s ${pkgs.OVMFFull.fd}/FV/OVMF_CODE.fd $out/OVMF_CODE.secboot.4m.fd
    ln -s ${pkgs.OVMFFull.fd}/FV/OVMF_VARS.fd $out/OVMF_VARS.4m.fd
  '';
  uboot64 = pkgs.pkgsCross.aarch64-multiplatform.ubootQemuAarch64;
  uboot32 = pkgs.pkgsCross.armv7l-hf-multiplatform.ubootQemuArm;
in
pkgs.mkShell ({
  packages = with pkgs; [
    qemu swtpm virglrenderer util-linux gcc
    python3Packages.virt-firmware
  ];
  OVMF_DIR = "${ovmf}";
  OVMF_SECBOOT_DIR = "${ovmfSecboot}";
} // pkgs.lib.optionalAttrs armBios {
  UBOOT_ARM64 = "${uboot64}/u-boot.bin";
  UBOOT_ARM32 = "${uboot32}/u-boot.bin";
})
