// Isolated X11 control. Never link the deliberate stall into a product target.
#include <X11/Xlib.h>
#include <X11/keysym.h>
#include <chrono>
#include <cstdio>
#include <string_view>
#include <sys/prctl.h>
#include <thread>
#include <unistd.h>

static void work(bool stall)
{
    if (stall)
    {
        // Only the driver holds the write end. It releases us after collecting both stacks.
        std::puts("waiting for release");
        std::getchar();
        std::puts("released");
    }
    else
    {
        for (int step = 1; step <= 10; ++step)
        {
            std::this_thread::sleep_for(std::chrono::milliseconds(350));
            std::printf("progress %d\n", step);
        }
    }
}

int main(int argc, char** argv)
{
    if (argc != 2)
    {
        return 2;
    }
    const bool stall = std::string_view(argv[1]) == "stall";
    // Allow the parent's debugger to inspect this child on Linux with restricted ptrace.
    if (access("/proc/sys/kernel/yama/ptrace_scope", F_OK) == 0 && prctl(PR_SET_PTRACER, getppid(), 0, 0, 0) != 0)
    {
        std::perror("PR_SET_PTRACER");
        return 2;
    }
    std::setbuf(stdout, nullptr);
    Display* display = XOpenDisplay(nullptr);
    if (!display)
    {
        return 2;
    }
    const int screen = DefaultScreen(display);
    const Window window = XCreateSimpleWindow(display, RootWindow(display, screen), 200, 200, 420, 160, 0, 0, WhitePixel(display, screen));
    const GC gc = DefaultGC(display, screen);
    XStoreName(display, window, "Window control");
    Atom close = XInternAtom(display, "WM_DELETE_WINDOW", False);
    const Atom protocols = XInternAtom(display, "WM_PROTOCOLS", False);
    XSetWMProtocols(display, window, &close, 1);
    XSelectInput(display, window, ExposureMask | KeyPressMask | ButtonPressMask | FocusChangeMask);
    XMapWindow(display, window);

    auto draw = [&](std::string_view status)
    {
        XClearWindow(display, window);
        XDrawRectangle(display, window, gc, 20, 20, 120, 50);
        XDrawString(display, window, gc, 40, 50, "Start", 5);
        XDrawString(display, window, gc, 20, 110, status.data(), static_cast<int>(status.size()));
        XSync(display, False);
    };
    int replies = 0;
    bool started = false;
    for (;;)
    {
        XEvent event;
        XNextEvent(display, &event);
        if (event.type == Expose)
        {
            draw(started ? "Done" : "Ready");
            std::printf("exposed %lu\n", window);
        }
        else if (event.type == FocusIn || event.type == FocusOut)
        {
            std::puts(event.type == FocusIn ? "focus in" : "focus out");
        }
        else if (event.type == KeyPress && XLookupKeysym(&event.xkey, 0) == XK_p)
        {
            std::printf("pong %d\n", ++replies);
        }
        else if (
            event.type == ButtonPress && event.xbutton.button == Button1 && !started && event.xbutton.x >= 20 && event.xbutton.x <= 140 &&
            event.xbutton.y >= 20 && event.xbutton.y <= 70)
        {
            started = true;
            draw("Working - press P to check the event loop");
            std::puts("started");
            std::thread worker(work, stall);
            worker.join();
            draw("Done");
            std::puts("done");
        }
        else if (
            event.type == ClientMessage && event.xclient.message_type == protocols && event.xclient.data.l[0] == static_cast<long>(close))
        {
            break;
        }
    }
    XDestroyWindow(display, window);
    XCloseDisplay(display);
    std::puts("closed");
    return 0;
}
