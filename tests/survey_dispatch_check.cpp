#include <cassert>
#include <string>
#include "../native_runtime/source/game_runtime/survey_dispatch.hpp"

int main() {
    SurveyDispatch dispatch;
    auto tick = [&](std::string ready, double elapsed) {
        std::string calls;
        double now = 0;
        auto consume = [&](char job) {
            calls += job;
            return ready.find(job) != std::string::npos;
        };
        dispatch.frame([&]{return consume('S');}, [&]{return consume('L');},
                       [&]{return consume('R');}, [&]{return consume('P');},
                       [&]{now += elapsed; return consume('G');},
                       [&]{return consume('D');}, [&]{return now;});
        return calls;
    };
    assert(tick("SLRPGD", 10) == "S");
    assert(tick("LRPGD", 10) == "SL");
    assert(tick("RPGD", 10) == "SLR");
    assert(tick("PGD", 10) == "SLRP");
    assert(tick("GD", 7.9) == "SLRPGD");
    assert(tick("GD", 8) == "SLRPG");
    assert(tick("GD", 12) == "SLRPD");
    assert(tick("G", 12) == "SLRPG");
    assert(tick("G", 12) == "SLRPDG");
    assert(tick("SGD", 12) == "S");
    assert(tick("GD", 1) == "SLRPGD");
    for (char barrier : std::string("LRP")) {
        assert(tick("GD", 12) == "SLRPG");
        const auto calls = tick(std::string(1, barrier) + "GD", 1);
        assert(calls.back() == barrier && calls.find_first_of("GD") == std::string::npos);
        assert(tick("GD", 1) == "SLRPGD");
    }
    auto idle = [] { return false; };
    auto clock = [] { return 0.0; };
    dispatch.frame(idle, idle, idle, idle, [&] {
        assert(tick("GD", 1).empty());
        return true;
    }, idle, clock);
    assert(tick("GD", 1) == "SLRPGD");
    for (int i = 0; i < 1000; ++i) {
        assert(tick("GD", 30) == "SLRPG");
        assert(tick("GD", 30) == "SLRPD");
    }
}
