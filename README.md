A Qemu/KVM template, awesome for those who are too lazy to type anything.
Just for fun.
Linux host is recommended

Read Guide.txt before forking

contains :
- script for creating disks
- script for creating UEFI/Boot files
- script for Linux Guest VMs
- script for Windows Guest VMs

make sure to run mkovmf.sh and mkdisk.sh first before creating a Virtual Machine!

Yttrium GPU Driver is highly recommended for windows guests (WDDM 2.0 drivers) for smooth desktop experience. Get the driver here :
https://github.com/arehnman/yttrium-virtio-gpu/tree/yttrium-wddm2

run "bcdedit /set testsigning on" in Administrator CMD before installing the guest drivers

These scripts are generated/assisted by AI.

================================================================================
QEMU/KVM TEMPLATE FORKING GUIDE
Quick reference for understanding, customizing, and forking the .sh scripts
in this repository.
1. HOST PREREQUISITES (ARCH / CACHYOS)
Install these packages on your host before running any script:
sudo pacman -S --needed qemu-desktop virglrenderer edk2-ovmf util-linux
qemu-desktop  : Full QEMU system emulator with SDL/GTK + OpenGL display support
virglrenderer : Enables 3D OpenGL (virgl) and Vulkan (venus) GPU passthrough
edk2-ovmf     : Provides UEFI firmware (OVMF_CODE.4m.fd & OVMF_VARS.4m.fd)
util-linux    : Provides uuidgen for unique VM UUIDs
2. QUICK SETUP WORKFLOW
Step 1: Create a virtual disk
./mkdisk.sh
Step 2: Create an isolated UEFI NVRAM file
(Never share one OVMF_VARS file across multiple VMs or boot entries will clash)
./mkovmf.sh
Step 3: Copy a VM template, paste your paths into the top variables
(DISK_PATH, VARS_PATH, ISO_PATH), make it executable, and launch:
cp linux-template.sh my-vm.sh
chmod +x my-vm.sh
./my-vm.sh
3. FLAG CHEAT SHEET (WHAT EVERYTHING DOES)
[ DISPLAY & 3D ACCELERATION ]
SDL_VIDEODRIVER=wayland
What it does   : Forces native Wayland zero-copy scanout instead of XWayland.
When to change : Remove or set to x11 if running an X11 session (i3, XFCE).
-display sdl,gl=on
What it does   : Uses SDL with OpenGL acceleration for low-latency rendering.
When to change : Swap to -display gtk,gl=on if SDL stutters on your WM/DE.
virtio-vga-gl
What it does   : Paravirtualized 3D GPU device.
When to change : Keep as-is for 3D acceleration.
venus=true,blob=true
What it does   : Enables zero-copy Vulkan passthrough (venus) + DMA-BUF
buffers (blob). Required for Linux Vulkan and Windows
Yttrium (WDDM 2.0).
When to change : Set venus=false only on old distros lacking Mesa Venus.
hostmem=1G
What it does   : Reserves 1 GB of shared host memory for GPU blobs/textures.
When to change : Bump to 2G only if your host has 16 GB+ RAM and you run
heavy 3D games. Keep 1G on 8 GB hosts to prevent ZRAM/swap
spikes.
edid=on,xres=1920,yres=1080
What it does   : Exposes a virtual 1080p monitor profile to the guest OS.
When to change : Change xres/yres to match your monitor resolution.
[ MOUSE & KEYBOARD INPUT ]
-device virtio-tablet-pci  [DESKTOP MODE]
What it does   : Uses absolute coordinates so your cursor glides freely
across the QEMU window border without getting trapped.
When to change : Default for desktop usage.
-device virtio-mouse-pci   [GAMING MODE]
What it does   : Uses relative raw mouse movement required for 3D camera
look (FPS/TPS games).
When to change : Swap virtio-tablet-pci -> virtio-mouse-pci when gaming.
Press Ctrl + Alt + G to release the cursor.
-device virtio-keyboard-pci
What it does   : Low-latency paravirtualized PCI keyboard.
When to change : Keep as-is.
[ CPU & MEMORY ]
-cpu host,+topoext
What it does   : Passes your exact host CPU features + AMD SMT/topology
info to the guest.
When to change : Remove +topoext if running on an Intel host CPU.
hv-passthrough  (Windows only)
What it does   : Enables all Hyper-V timer/spinlock enlightenments so
Windows runs smoothly under KVM.
When to change : Keep on Windows VMs; not needed for Linux.
-smp 4,sockets=1,cores=2,threads=2
What it does   : Allocates 4 vCPUs (2 physical cores, 2 threads per core).
When to change : Adjust to match your host core/thread count (leave some
headroom for the host OS).
-m 4096M + memory-backend-memfd,share=on
What it does   : Allocates 4 GB RAM backed by shared memfd (required for
blob=true & venus=true).
When to change : Keep both -m and size= identical if changing RAM size
(e.g., 8192M).
[ STORAGE & PERFORMANCE ]
iothread + aio=io_uring
What it does   : Offloads disk I/O onto a dedicated host thread using Linux
io_uring for fast package installs and compiles.
When to change : Keep as-is on modern Linux kernels (5.10+).
discard=on + discard=unmap
What it does   : Enables TRIM so deleted files inside the guest shrink the
.qcow2 file on your host.
When to change : Run "sudo fstrim -av" (Linux) or "Optimize Drives"
(Windows) inside the guest to reclaim space.
virtio-rng-pci  (Linux only)
What it does   : Feeds host /dev/urandom entropy to the guest so boot, SSH,
and GPG keys never stall.
When to change : Keep on Linux guests.
4. COMMON TROUBLESHOOTING & SHORTCUTS
Cursor trapped inside VM window:
Press Ctrl + Alt + G to ungrab input.
Toggle Fullscreen:
Press Ctrl + Alt + F.
Open UEFI Boot Menu:
Spam Esc or F2 as soon as the TianoCore splash logo appears.
Exit QEMU cleanly from terminal (-monitor stdio):
Type "system_powerdown" (graceful ACPI shutdown) or "quit" (force stop)
directly into the terminal running the script.
Windows 11 DWM animations feel choppy:
Disable transparency effects and window animations inside Windows
(run SystemPropertiesPerformance.exe) to cut Venus composite overhead.
No internet or VirtIO disk missing during Windows setup:
Make sure VIRTIO_ISO (virtio-win.iso) is attached, click "Load driver" in
the Windows installer, and load amd64\w11 from the VirtIO CD.
================================================================================
