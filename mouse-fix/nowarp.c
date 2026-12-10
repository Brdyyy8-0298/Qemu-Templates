/* Stops QEMU from warping the host pointer in relative (gaming) mouse mode.
 * QEMU passes guest cursor coordinates to the warp call without correcting for
 * window scale or borders, which shows up as pointer drift and jumps.
 * Loaded with LD_PRELOAD by the VM scripts when MOUSE=mouse. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stddef.h>

static void *real(const char *name, const char *lib)
{
    void *f = dlsym(RTLD_NEXT, name);
    if (!f) {
        void *h = dlopen(lib, RTLD_LAZY | RTLD_NOLOAD);
        if (h) f = dlsym(h, name);
    }
    return f;
}

/* SDL: drop the warp while in relative mode. */
void SDL_WarpMouseInWindow(void *window, int x, int y)
{
    const char *lib = "libSDL2-2.0.so.0";
    int (*relative)(void) = real("SDL_GetRelativeMouseMode", lib);
    void (*warp)(void *, int, int) = real("SDL_WarpMouseInWindow", lib);

    if (warp && !(relative && relative()))
        warp(window, x, y);
}

/* GTK: only allow the jump back to the monitor centre, which QEMU needs so the
 * pointer doesn't stop at the screen edge. */
void gdk_device_warp(void *device, void *screen, int x, int y)
{
    const char *lib = "libgdk-3.so.0";
    void *(*get_display)(void *) = real("gdk_device_get_display", lib);
    void (*get_pos)(void *, void **, int *, int *) = real("gdk_device_get_position", lib);
    void *(*monitor_at)(void *, int, int) = real("gdk_display_get_monitor_at_point", lib);
    void (*geometry)(void *, int *) = real("gdk_monitor_get_geometry", lib);
    void (*warp)(void *, void *, int, int) = real("gdk_device_warp", lib);
    int px = 0, py = 0, r[4]; /* x, y, width, height */

    if (!warp || !get_display || !get_pos || !monitor_at || !geometry)
        return;
    get_pos(device, NULL, &px, &py);
    geometry(monitor_at(get_display(device), px, py), r);
    if (x == r[0] + r[2] / 2 && y == r[1] + r[3] / 2)
        warp(device, screen, x, y);
}
