#pragma once

// Same order as score_bounds.FACTS. Only final scalar facts are used here.
struct SurveyBounds {
    static constexpr std::size_t width = 21;
    std::vector<std::int32_t> rows;

    template<class Planet>
    bool rejects(const Planet& p) const {
        if (rows.empty() || rows.size() % width || !p.available || p.biome != 0)
            return false;
        for (std::size_t i = 0; i < rows.size(); i += width) {
            if (rows[i] != p.biome_subtype) continue;
            const auto w = p.weather_type, t = p.terrain_setting_index;
            const auto d = p.day_colour_index, f = p.screen_filter_index;
            const bool swamp = p.biome_subtype == 25;
            const bool sea = p.sea_level > 20.0f;
            const auto water = p.water_colour_index;
            const bool humid = t == 12 || t == 13 || t == 18;
            const bool minor = f == 9 || f == 20 || f == 41 || f == 42 || f == 82;
            const bool severe = f == 15 || f == 75 || f == 77 || f == 78 || f == 80;
            const bool facts[] = {
                p.storm_frequency == 0 && w != 4,
                p.sentinel_levels[2] == 0, p.sentinel_levels[2] == 1,
                d == (swamp ? 1 : 0), swamp ? (d == 0 || d == 6) : (d == 10 || d == 11),
                sea, sea && water >= 0 && water <= 4, sea && water == 5, sea && water == 6,
                t == 1 || t == 2 || t == 5 || t == 6 || t == 7,
                humid || t == 22 || t == 23 || t == 24 || t == 25 || t == 28,
                humid && w == 12, humid && w == 10, p.rainbow_type == 0, w == 1,
                f == 76, minor, severe, f != 0 && f != 76 && !minor && !severe,
            };
            static_assert(sizeof(facts) / sizeof(bool) + 2 == width);
            std::int64_t margin = rows[i + 1];
            for (std::size_t k = 0; k < width - 2; ++k)
                if (facts[k]) margin += rows[i + 2 + k];
            return margin < 0;
        }
        return false;
    }
};
