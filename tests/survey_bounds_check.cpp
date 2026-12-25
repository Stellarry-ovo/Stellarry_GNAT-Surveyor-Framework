#include <cstdint>
#include <iostream>
#include <vector>
#include "../native_runtime/source/game_runtime/survey_bounds.hpp"

struct Sample {
    bool available = true;
    int biome = 0, biome_subtype, storm_frequency, weather_type, sentinel_levels[4]{},
        day_colour_index, water_colour_index, terrain_setting_index, rainbow_type, screen_filter_index;
    float sea_level;
};

int main() {
    Sample p{};
    SurveyBounds bounds;
    bounds.rows.resize(SurveyBounds::width);
    while (std::cin >> p.biome_subtype >> p.storm_frequency >> p.weather_type
           >> p.sentinel_levels[2] >> p.day_colour_index >> p.sea_level >> p.water_colour_index
           >> p.terrain_setting_index >> p.rainbow_type >> p.screen_filter_index) {
        for (auto& value : bounds.rows)
            if (!(std::cin >> value)) return 1;
        std::cout << bounds.rejects(p) << '\n';
    }
}
