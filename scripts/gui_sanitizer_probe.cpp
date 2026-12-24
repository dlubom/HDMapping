// Isolated Linux controls. Never link these into a product target.
#include <climits>
#include <csignal>
#include <cstdio>
#include <cstdlib>
#include <string_view>

[[gnu::noinline]] static void allocate(bool release)
{
    volatile int* value = new int(42);
    std::printf("value %d\n", *value);
    if (release)
    {
        delete value;
    }
}

int main(int argc, char** argv)
{
    if (argc != 2)
    {
        return 2;
    }
    const std::string_view mode = argv[1];
    std::printf("start %s\n", argv[1]);
    std::fflush(stdout);
    std::fprintf(stderr, "probe %s\n", argv[1]);

    if (mode == "uaf")
    {
        volatile int* value = new int(42);
        delete value;
        std::printf("%d\n", *value);
    }
    else if (mode == "ub")
    {
        volatile int value = INT_MAX;
        std::printf("%d\n", value + 1);
    }
    else if (mode == "clean" || mode == "leak" || mode == "killed" || mode == "quick")
    {
        allocate(mode == "clean");
        if (mode == "killed")
        {
            std::raise(SIGKILL);
        }
        if (mode == "quick")
        {
            std::_Exit(0);
        }
    }
    else
    {
        return 2;
    }
    std::fprintf(stderr, "return from main\n");
    return 0;
}
