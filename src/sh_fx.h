// sh_fx.h - filters for one slice, the shared echo and the shared reverb.
//
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 GreasyCratez
#pragma once

#include "sh_sample.h"

#include <cstring>

namespace sh {

struct Coef { float b0 = 1, b1 = 0, b2 = 0, a1 = 0, a2 = 0; bool on = false; };
typedef float V2 __attribute__((vector_size(8)));         // left and right in one go
struct State { V2 z1 = { 0, 0 }, z2 = { 0, 0 }; };
inline V2 biquad(const Coef& c, State& s, V2 x)
{
    const V2 y = c.b0 * x + s.z1;
    s.z1 = c.b1 * x - c.a1 * y + s.z2;
    s.z2 = c.b2 * x - c.a2 * y;
    return y;
}

// Several sections in one pass: the processor overlaps their feedback paths, which separate passes cannot.
template <int N>
inline void cascade(const Coef* const* c, State* const* s, V2* io, int n)
{
    Coef a[N];
    State z[N];
    for (int f = 0; f < N; ++f) { a[f] = *c[f]; z[f] = *s[f]; }
    for (int j = 0; j < n; ++j) {
        V2 x = io[j];
        for (int f = 0; f < N; ++f) x = biquad(a[f], z[f], x);
        io[j] = x;
    }
    for (int f = 0; f < N; ++f) *s[f] = z[f];
}

// RBJ cookbook: type 0 low shelf, 1 peak, 2 high shelf, 3 high pass, 4 low pass
inline Coef design(int type, double sr, double f, double db, double q = 0.707)    // 0 dB gives a filter that changes nothing
{
    Coef c;
    f = std::min(f, sr * 0.45);
    const double A = std::pow(10.0, db / 40.0), w = 2 * kPi * f / sr, cw = std::cos(w), al = std::sin(w) / (2 * q);
    double b0 = 1, b1 = 0, b2 = 0, a0 = 1, a1 = 0, a2 = 0;
    const double sq = 2 * std::sqrt(A) * al;
    if (type == 0) {
        b0 = A * ((A + 1) - (A - 1) * cw + sq); b1 = 2 * A * ((A - 1) - (A + 1) * cw); b2 = A * ((A + 1) - (A - 1) * cw - sq);
        a0 = (A + 1) + (A - 1) * cw + sq; a1 = -2 * ((A - 1) + (A + 1) * cw); a2 = (A + 1) + (A - 1) * cw - sq;
    } else if (type == 2) {
        b0 = A * ((A + 1) + (A - 1) * cw + sq); b1 = -2 * A * ((A - 1) + (A + 1) * cw); b2 = A * ((A + 1) + (A - 1) * cw - sq);
        a0 = (A + 1) - (A - 1) * cw + sq; a1 = 2 * ((A - 1) - (A + 1) * cw); a2 = (A + 1) - (A - 1) * cw - sq;
    } else if (type == 1) {
        b0 = 1 + al * A; b1 = -2 * cw; b2 = 1 - al * A; a0 = 1 + al / A; a1 = -2 * cw; a2 = 1 - al / A;
    } else {
        const double s = type == 3 ? 1 + cw : 1 - cw;
        b0 = s / 2; b1 = type == 3 ? -s : s; b2 = s / 2; a0 = 1 + al; a1 = -2 * cw; a2 = 1 - al;
    }
    c.b0 = (float)(b0 / a0); c.b1 = (float)(b1 / a0); c.b2 = (float)(b2 / a0); c.a1 = (float)(a1 / a0); c.a2 = (float)(a2 / a0);
    c.on = true;
    return c;
}

inline float soft(float x)      // straight to 0.9, then bends; never past 1
{
    const float a = std::fabs(x);
    if (a <= 0.9f) return x;
    const float o = (a - 0.9f) * 10.0f, y = 0.9f + 0.1f * (o / (1.0f + o));
    return x < 0 ? -y : y;
}

// Tape echo: two lines, dark repeats, soft limit. A new time is cross-faded to (no jump, no pitch bend).
struct Echo {
    std::vector<float> l, r;
    int w = 0;
    float len = 1000, from = 1000, target = 1000, fade = 1, fadeStep = 0.001f, lpL = 0, lpR = 0, hpL = 0, hpR = 0, k = 0.5f, hk = 0.02f, fb = 0.3f;
    void prepare(double sr)
    {
        l.assign((size_t)(sr * 2.4) + 4, 0.0f); r = l; w = 0;
        hk = (float)(1 - std::exp(-2 * kPi * 120.0 / sr)); fadeStep = (float)(1.0 / (0.05 * sr));
        clear();
    }
    void clear() { std::fill(l.begin(), l.end(), 0.0f); std::fill(r.begin(), r.end(), 0.0f); lpL = lpR = hpL = hpR = 0; fade = 1; }
    void read(float back, float& oL, float& oR) const
    {
        const int n = (int)l.size();
        float rd = (float)w - back;
        if (rd < 0) rd += (float)n;
        const int i = (int)rd, j = i + 1 < n ? i + 1 : 0;
        const float f = rd - (float)i;
        oL = l[(size_t)i] + (l[(size_t)j] - l[(size_t)i]) * f;
        oR = r[(size_t)i] + (r[(size_t)j] - r[(size_t)i]) * f;
    }
    void tick(float inL, float inR, float& oL, float& oR)
    {
        const int n = (int)l.size();
        if (fade >= 1 && std::fabs(target - len) > 0.5f) { from = len; len = target; fade = 0; }
        read(len, oL, oR);
        if (fade < 1) {
            float aL, aR;
            read(from, aL, aR);
            const float g = fade * fade * (3 - 2 * fade);
            oL = aL + (oL - aL) * g;
            oR = aR + (oR - aR) * g;
            fade = std::min(1.0f, fade + fadeStep);
        }
        lpL += k * (oL - lpL); lpR += k * (oR - lpR);
        hpL += hk * (lpL - hpL); hpR += hk * (lpR - hpR);
        l[(size_t)w] = soft(inL + (lpL - hpL) * fb);
        r[(size_t)w] = soft(inR + (lpR - hpR) * fb);
        if (++w >= n) w = 0;
    }
};

// Reverb: two all-pass diffusers into eight damped lines mixed by a Hadamard matrix.
struct Reverb {
    static constexpr int N = 8;
    std::vector<float> line[N], ap[4];
    int at[N] = {}, apAt[4] = {};
    float lp[N] = {}, gain[N] = {}, damp = 0.5f;
    double sr_ = 44100;
    void prepare(double sr)
    {
        sr_ = sr;
        static const double ms[N] = { 29.7, 37.1, 41.1, 43.7, 53.3, 59.9, 67.7, 73.1 }, am[4] = { 4.8, 3.6, 5.9, 4.1 };
        for (int i = 0; i < N; ++i) line[i].assign((size_t)(ms[i] * sr / 1000) | 1, 0.0f);
        for (int i = 0; i < 4; ++i) ap[i].assign((size_t)(am[i] * sr / 1000) | 1, 0.0f);
        clear();
        set(0.55f, 0.45f);
    }
    void clear()
    {
        for (auto& v : line) std::fill(v.begin(), v.end(), 0.0f);
        for (auto& v : ap) std::fill(v.begin(), v.end(), 0.0f);
        for (float& v : lp) v = 0;
    }
    void set(float size, float dampAmt)
    {
        const double rt = 0.3 * std::pow(30.0, (double)size);     // 0.3 .. 9 s
        for (int i = 0; i < N; ++i) gain[i] = (float)std::pow(10.0, -3.0 * line[i].size() / (rt * sr_));
        damp = 1.0f - 0.85f * dampAmt;
    }
    float diffuse(int i, float x)
    {
        float& d = ap[i][(size_t)apAt[i]];
        const float y = d - 0.6f * x;
        d = x + 0.6f * y;
        if (++apAt[i] >= (int)ap[i].size()) apAt[i] = 0;
        return y;
    }
    void tick(float inL, float inR, float& oL, float& oR)
    {
        const float a = diffuse(1, diffuse(0, inL)), b = diffuse(3, diffuse(2, inR));
        float v[N];
        for (int i = 0; i < N; ++i) { lp[i] += damp * (line[i][(size_t)at[i]] - lp[i]); v[i] = lp[i]; }
        oL = (v[0] - v[2] + v[4] - v[6]) * 0.5f;
        oR = (v[1] - v[3] + v[5] - v[7]) * 0.5f;
        for (int h = 1; h < N; h *= 2)
            for (int i = 0; i < N; i += h * 2)
                for (int j = i; j < i + h; ++j) { const float x = v[j], y = v[j + h]; v[j] = x + y; v[j + h] = x - y; }
        for (int i = 0; i < N; ++i) {
            line[i][(size_t)at[i]] = v[i] * 0.353553f * gain[i] + ((i & 1) ? b : a) * 0.5f;
            if (++at[i] >= (int)line[i].size()) at[i] = 0;
        }
    }
};

}  // namespace sh
