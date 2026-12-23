#define WIN32_LEAN_AND_MEAN
#include <Windows.h>

#include <cmath>
#include <cstdint>

namespace survey_occupancy {

constexpr std::uint64_t X_COUNT = 4095ull;
constexpr std::uint64_t Z_COUNT = 4095ull;
constexpr std::uint64_t Y_COUNT = 255ull;
constexpr std::uint64_t TOTAL_REGIONS = X_COUNT * Z_COUNT * Y_COUNT;
constexpr int GRID_AXIS = 19;
constexpr int GRID_POINTS = GRID_AXIS * GRID_AXIS * GRID_AXIS;
constexpr int PREFIX_TOTAL = 122;

constexpr std::uint8_t PERMUTATION[256] = {
    151,160,137,91,90,15,131,13,201,95,96,53,194,233,7,225,
    140,36,103,30,69,142,8,99,37,240,21,10,23,190,6,148,
    247,120,234,75,0,26,197,62,94,252,219,203,117,35,11,32,
    57,177,33,88,237,149,56,87,174,20,125,136,171,168,68,175,
    74,165,71,134,139,48,27,166,77,146,158,231,83,111,229,122,
    60,211,133,230,220,105,92,41,55,46,245,40,244,102,143,54,
    65,25,63,161,1,216,80,73,209,76,132,187,208,89,18,169,
    200,196,135,130,116,188,159,86,164,100,109,198,173,186,3,64,
    52,217,226,250,124,123,5,202,38,147,118,126,255,82,85,212,
    207,206,59,227,47,16,58,17,182,189,28,42,223,183,170,213,
    119,248,152,2,44,154,163,70,221,153,101,155,167,43,172,9,
    129,22,39,253,19,98,108,110,79,113,224,232,178,185,112,104,
    218,246,97,228,251,34,242,193,238,210,144,12,191,179,162,241,
    81,51,145,235,249,14,239,107,49,192,214,31,181,199,106,157,
    184,84,204,176,115,121,50,45,127,4,150,254,138,236,205,93,
    222,114,67,29,24,72,243,141,128,195,78,66,215,61,156,180,
};

constexpr std::uint32_t GRAD3_PACKED[16] = {
    0x00010001u, 0x00010100u, 0x000100ffu, 0x0001ff00u,
    0x00ff0001u, 0x00ff0100u, 0x00ff00ffu, 0x00ffff00u,
    0x0000ff01u, 0x00000101u, 0x000001ffu, 0x0000ffffu,
    0x00010001u, 0x000100ffu, 0x00ff0100u, 0x00ffff00u,
};

inline float add(float a, float b) {
    return a + b;
}

inline float sub(float a, float b) {
    return a - b;
}

inline float mul(float a, float b) {
    return a * b;
}

inline float divide(float a, float b) {
    return a / b;
}

inline std::uint32_t rotate_right(
    std::uint32_t value, int bits
) {
    return (value >> bits) | (value << (32 - bits));
}

struct NoiseResult {
    float noise;
    float dx;
    float dy;
    float dz;
};

struct LegacyMwc {
    std::uint32_t value;
    std::uint32_t carry;

    inline std::uint32_t draw() {
        const std::uint64_t combined = static_cast<std::uint64_t>(value)
            * 0x5A76F899u + carry;
        value = static_cast<std::uint32_t>(combined);
        carry = static_cast<std::uint32_t>(combined >> 32);
        return value;
    }

    inline float draw_float() {
        return static_cast<float>(static_cast<double>(draw()) / 4294967296.0);
    }
};

inline std::uint32_t suffix_from_ordinal(
    std::uint64_t ordinal
) {
    ordinal %= TOTAL_REGIONS;
    const int x = -2047 + static_cast<int>(ordinal % X_COUNT);
    ordinal /= X_COUNT;
    const int z = -2047 + static_cast<int>(ordinal % Z_COUNT);
    const int y = -127 + static_cast<int>(ordinal / Z_COUNT);
    return (static_cast<std::uint32_t>(y) & 0xffu) << 24
        | (static_cast<std::uint32_t>(z) & 0xfffu) << 12
        | (static_cast<std::uint32_t>(x) & 0xfffu);
}

inline void decode_suffix(
    std::uint32_t suffix, int& x, int& y, int& z
) {
    const int raw_x = static_cast<int>(suffix & 0xfffu);
    const int raw_z = static_cast<int>((suffix >> 12) & 0xfffu);
    const int raw_y = static_cast<int>((suffix >> 24) & 0xffu);
    x = raw_x & 0x800 ? raw_x - 0x1000 : raw_x;
    y = raw_y & 0x80 ? raw_y - 0x100 : raw_y;
    z = raw_z & 0x800 ? raw_z - 0x1000 : raw_z;
}

inline std::uint8_t permutation(int index) {
    return PERMUTATION[index & 255];
}

inline NoiseResult corner(
    int gradient_index, float x, float y, float z
) {
    const float radius = sub(
        0.60000002384185791015625f,
        add(add(mul(x, x), mul(y, y)), mul(z, z))
    );
    if (radius <= 0.0f) {
        return {0.0f, 0.0f, 0.0f, 0.0f};
    }
    const std::uint32_t packed = GRAD3_PACKED[gradient_index];
    const float gx = static_cast<float>(
        static_cast<std::int8_t>(packed & 0xffu)
    );
    const float gy = static_cast<float>(
        static_cast<std::int8_t>((packed >> 8) & 0xffu)
    );
    const float gz = static_cast<float>(
        static_cast<std::int8_t>((packed >> 16) & 0xffu)
    );
    const float dot = add(add(mul(gx, x), mul(gy, y)), mul(gz, z));
    const float radius2 = mul(radius, radius);
    const float radius3 = mul(radius2, radius);
    const float radius4 = mul(radius2, radius2);
    const float contribution = mul(radius4, dot);
    const float common = mul(mul(-8.0f, radius3), dot);
    return {
        contribution,
        add(mul(common, x), mul(radius4, gx)),
        add(mul(common, y), mul(radius4, gy)),
        add(mul(common, z), mul(radius4, gz)),
    };
}

NoiseResult simplex3(float x, float y, float z) {
    constexpr float F3 = 0.3333333432674407958984375f;
    constexpr float G3 = 0.16666667163372039794921875f;
    const float skew = mul(add(add(x, y), z), F3);
    const int i = static_cast<int>(std::floor(add(x, skew)));
    const int j = static_cast<int>(std::floor(add(y, skew)));
    const int k = static_cast<int>(std::floor(add(z, skew)));
    const float unskew = mul(static_cast<float>(i + j + k), G3);
    const float x0 = sub(x, sub(static_cast<float>(i), unskew));
    const float y0 = sub(y, sub(static_cast<float>(j), unskew));
    const float z0 = sub(z, sub(static_cast<float>(k), unskew));

    int i1 = 0, j1 = 0, k1 = 0;
    int i2 = 0, j2 = 0, k2 = 0;
    if (x0 >= y0) {
        if (y0 >= z0) {
            i1 = 1; i2 = 1; j2 = 1;
        } else if (x0 >= z0) {
            i1 = 1; i2 = 1; k2 = 1;
        } else {
            k1 = 1; i2 = 1; k2 = 1;
        }
    } else if (y0 < z0) {
        k1 = 1; j2 = 1; k2 = 1;
    } else if (x0 < z0) {
        j1 = 1; j2 = 1; k2 = 1;
    } else {
        j1 = 1; i2 = 1; j2 = 1;
    }

    const float two_g3 = mul(2.0f, G3);
    const float three_g3 = mul(3.0f, G3);
    const float x1 = add(sub(x0, static_cast<float>(i1)), G3);
    const float y1 = add(sub(y0, static_cast<float>(j1)), G3);
    const float z1 = add(sub(z0, static_cast<float>(k1)), G3);
    const float x2 = add(sub(x0, static_cast<float>(i2)), two_g3);
    const float y2 = add(sub(y0, static_cast<float>(j2)), two_g3);
    const float z2 = add(sub(z0, static_cast<float>(k2)), two_g3);
    const float x3 = add(sub(x0, 1.0f), three_g3);
    const float y3 = add(sub(y0, 1.0f), three_g3);
    const float z3 = add(sub(z0, 1.0f), three_g3);

    const int g0 = permutation(i + permutation(j + permutation(k))) & 15;
    const int g1 = permutation(
        i + i1 + permutation(j + j1 + permutation(k + k1))
    ) & 15;
    const int g2 = permutation(
        i + i2 + permutation(j + j2 + permutation(k + k2))
    ) & 15;
    const int g3 = permutation(
        i + 1 + permutation(j + 1 + permutation(k + 1))
    ) & 15;
    NoiseResult result{0.0f, 0.0f, 0.0f, 0.0f};
    NoiseResult value = corner(g0, x0, y0, z0);
    result.noise = add(result.noise, value.noise);
    result.dx = add(result.dx, value.dx);
    result.dy = add(result.dy, value.dy);
    result.dz = add(result.dz, value.dz);
    value = corner(g1, x1, y1, z1);
    result.noise = add(result.noise, value.noise);
    result.dx = add(result.dx, value.dx);
    result.dy = add(result.dy, value.dy);
    result.dz = add(result.dz, value.dz);
    value = corner(g2, x2, y2, z2);
    result.noise = add(result.noise, value.noise);
    result.dx = add(result.dx, value.dx);
    result.dy = add(result.dy, value.dy);
    result.dz = add(result.dz, value.dz);
    value = corner(g3, x3, y3, z3);
    result.noise = add(result.noise, value.noise);
    result.dx = add(result.dx, value.dx);
    result.dy = add(result.dy, value.dy);
    result.dz = add(result.dz, value.dz);
    result.noise = mul(result.noise, 28.0f);
    result.dx = mul(result.dx, 28.0f);
    result.dy = mul(result.dy, 28.0f);
    result.dz = mul(result.dz, 28.0f);
    return result;
}

float normalized_fractal_noise3(float x, float y, float z) {
    float frequency = 1.0f;
    float amplitude = 1.0f;
    float total = 0.5f;
    float cumulative_dx = 0.0f;
    float cumulative_dy = 0.0f;
    float cumulative_dz = 0.0f;
    for (int octave = 0; octave < 4; ++octave) {
        const NoiseResult value = simplex3(
            mul(x, frequency), mul(y, frequency), mul(z, frequency)
        );
        cumulative_dx = add(cumulative_dx, value.dx);
        cumulative_dy = add(cumulative_dy, value.dy);
        cumulative_dz = add(cumulative_dz, value.dz);
        const float gradient_sq = add(
            add(mul(cumulative_dx, cumulative_dx), mul(cumulative_dy, cumulative_dy)),
            mul(cumulative_dz, cumulative_dz)
        );
        const float weighted = divide(
            mul(value.noise, amplitude), add(gradient_sq, 1.0f)
        );
        total = add(total, weighted);
        frequency = mul(frequency, 1.25f);
        amplitude = mul(amplitude, 0.89999997615814208984375f);
    }
    return total;
}

inline LegacyMwc initial_mwc(
    std::uint32_t suffix, std::uint32_t galaxy
) {
    const std::uint32_t value = suffix ? suffix : 1u;
    return {value, rotate_right(suffix, 16) ^ galaxy ^ suffix};
}

std::uint32_t face_hash(
    int boundary, int other_a, int other_b
) {
    const std::uint32_t eax = static_cast<std::uint32_t>(boundary)
        - 0x80000000u;
    const std::int64_t signed_low = static_cast<std::int32_t>(eax);
    const std::uint64_t rcx = static_cast<std::uint64_t>(signed_low);
    std::uint64_t r8 = (rcx & ~0xffffffffull)
        | (static_cast<std::uint32_t>(rcx) & ~0x80000000u);
    if (boundary >= 0) {
        r8 = rcx;
    }
    std::uint32_t ecx = static_cast<std::uint32_t>(
        (r8 & 0xffffu) + static_cast<std::uint32_t>(other_a ^ other_b)
    );
    std::uint32_t edx = ((static_cast<std::uint32_t>(r8) >> 5) & 0x07fff800u)
        ^ (ecx << 16) ^ ecx;
    edx += static_cast<std::uint32_t>((r8 >> 32) & 0xffffu) + (edx >> 11);
    const std::uint32_t shifted_high = static_cast<std::uint32_t>(r8 >> 32);
    const std::uint32_t r8d = ((shifted_high >> 5) & 0x07fff800u)
        ^ (edx << 16) ^ edx;
    ecx = r8d + (r8d >> 11);
    edx = (ecx << 3) ^ ecx;
    ecx = edx + (edx >> 5);
    edx = (ecx << 4) ^ ecx;
    ecx = edx + (edx >> 17);
    edx = (ecx << 25) ^ ecx;
    return edx + (edx >> 6);
}

inline void face_random_pair(
    std::uint32_t seed, float& first, float& second
) {
    LegacyMwc state{
        seed ? seed : 1u,
        rotate_right(seed, 16) ^ seed,
    };
    first = state.draw_float();
    second = state.draw_float();
}

LegacyMwc helper_seed_state(
    int x, int y, int z, std::uint32_t galaxy
) {
    const std::uint64_t packed = (
        static_cast<std::uint64_t>(
            (((z & 0xfff) | ((y & 0xffff) << 12)) & 0xfffff)
            | ((galaxy & 0xffu) << 20)
        ) << 12
    ) | static_cast<std::uint64_t>(x & 0xfff);
    std::uint64_t mixed = packed ^ (packed >> 33);
    mixed *= 0x64DD81482CBD31D7ull;
    mixed ^= mixed >> 33;
    mixed *= 0xE36AA5C613612997ull;
    mixed ^= mixed >> 33;
    const std::uint32_t low = static_cast<std::uint32_t>(mixed);
    return {
        low ? low : 1u,
        rotate_right(low, 16) ^ static_cast<std::uint32_t>(mixed >> 32) ^ low,
    };
}

inline float distance3(
    const float a[3], const float b[3]
) {
    const float dx = sub(b[0], a[0]);
    const float dy = sub(b[1], a[1]);
    const float dz = sub(b[2], a[2]);
    return std::sqrt(add(add(mul(dx, dx), mul(dy, dy)), mul(dz, dz)));
}

int prefix_path_a_count(
    std::uint32_t suffix, std::uint32_t galaxy
) {
    int x = 0, y = 0, z = 0;
    decode_suffix(suffix, x, y, z);
    float nodes[7][3] = {};
    float first = 0.0f, second = 0.0f;
    face_random_pair(face_hash(z - 1, x, y), first, second);
    nodes[0][0] = first; nodes[0][1] = second; nodes[0][2] = -1.0f;
    face_random_pair(face_hash(z, x, y), first, second);
    nodes[1][0] = first; nodes[1][1] = second; nodes[1][2] = 1.0f;
    face_random_pair(face_hash(y - 1, z, x), first, second);
    nodes[2][0] = first; nodes[2][1] = -1.0f; nodes[2][2] = second;
    face_random_pair(face_hash(y, z, x), first, second);
    nodes[3][0] = first; nodes[3][1] = 1.0f; nodes[3][2] = second;
    face_random_pair(face_hash(x - 1, z, y), first, second);
    nodes[4][0] = -1.0f; nodes[4][1] = first; nodes[4][2] = second;
    face_random_pair(face_hash(x, z, y), first, second);
    nodes[5][0] = 1.0f; nodes[5][1] = first; nodes[5][2] = second;
    LegacyMwc centre = helper_seed_state(x, y, z, galaxy);
    nodes[6][0] = sub(centre.draw_float(), 0.5f);
    nodes[6][1] = sub(centre.draw_float(), 0.5f);
    nodes[6][2] = sub(centre.draw_float(), 0.5f);

    bool edges[6][6] = {};
    for (int left = 0; left < 6; ++left) {
        for (int right = left + 1; right < 6; ++right) {
            edges[left][right] = distance3(nodes[left], nodes[right]) <= 1.0f;
        }
    }
    LegacyMwc state = initial_mwc(suffix, galaxy);
    state.draw();
    int count = 0;
    for (int left = 0; left < 6; ++left) {
        for (int pass = -1; pass < 6; ++pass) {
            const int right = pass < 0 ? 6 : pass;
            if (right != 6 && (right <= left || !edges[left][right])) {
                continue;
            }
            float start[3];
            float end[3];
            for (int axis = 0; axis < 3; ++axis) {
                start[axis] = mul(nodes[left][axis], 50.0f);
                end[axis] = mul(nodes[right][axis], 50.0f);
            }
            const float length = distance3(start, end);
            if (length <= 0.0f) {
                continue;
            }
            const float low = divide(5.0f, length);
            const float high = divide(10.0f, length);
            float progress = low;
            while (progress <= 1.0f) {
                ++count;
                float spacing = 0.0f;
                for (int draw = 0; draw < 6; ++draw) {
                    spacing = state.draw_float();
                }
                progress = add(
                    progress,
                    add(low, mul(spacing, sub(high, low)))
                );
            }
        }
    }
    return count;
}

std::uint32_t generated_count(std::uint32_t suffix, std::uint32_t galaxy) {
    if (suffix == 0u && galaxy == 0u) {
        return 0;
    }
    const int prefix = prefix_path_a_count(suffix, galaxy);
    LegacyMwc state = initial_mwc(suffix, galaxy);
    for (int draw = 0; draw < 855 - prefix; ++draw) {
        state.draw();
    }
    const std::uint32_t selector = state.draw();
    const std::uint32_t metric = static_cast<std::uint32_t>(
        (static_cast<std::uint64_t>(selector) * 100ull) >> 32
    );
    const float threshold = metric < 15u
        ? mul(0.680000007152557373046875f, 1.2000000476837158203125f)
        : 0.680000007152557373046875f;

    int x = 0, y = 0, z = 0;
    decode_suffix(suffix, x, y, z);
    const float base_x = mul(mul(static_cast<float>(x), 0.1f), 0.15f);
    const float base_y = mul(mul(static_cast<float>(y), 0.1f), 0.15f);
    const float base_z = mul(mul(static_cast<float>(z), 0.1f), 0.15f);
    const float step = divide(15.0f, 19.0f);
    std::uint32_t accepted = 0u;
    for (int point = 0; point < GRID_POINTS; ++point) {
        const int xi = point / (GRID_AXIS * GRID_AXIS);
        const int remainder = point % (GRID_AXIS * GRID_AXIS);
        const int yi = remainder / GRID_AXIS;
        const int zi = remainder % GRID_AXIS;
        const float nx = add(base_x, mul(static_cast<float>(xi - 9), step));
        const float ny = add(base_y, mul(static_cast<float>(yi - 9), step));
        const float nz = add(base_z, mul(static_cast<float>(zi - 9), step));
        if (normalized_fractal_noise3(nx, ny, nz) > threshold) {
            ++accepted;
        }
    }
    return static_cast<std::uint32_t>(PREFIX_TOTAL) + accepted;
}

}  // namespace survey_occupancy

extern "C" __declspec(dllexport) std::uint32_t survey_region_system_count(
    std::uint32_t suffix,
    std::uint32_t galaxy
) {
    if (galaxy > 255u) {
        return 0;
    }
    return survey_occupancy::generated_count(suffix, galaxy);
}
