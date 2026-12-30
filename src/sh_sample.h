// sh_sample.h - one loaded sound: band-limited half-rate copies, attack positions and a band-limited reader.
// Everything here that allocates runs on the worker thread or in the constructor; read() is real-time safe.
//
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 GreasyCratez
#pragma once

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

namespace sh {

constexpr float kMaxSeconds = 30.0f;
constexpr int kLevels = 5;          // full, 1/2 ... 1/16 rate
constexpr int kPad = 64;            // zeros either side, so the reader never checks bounds tap by tap
constexpr int kPeaks = 256, kOnsets = 128;
constexpr double kPi = 3.14159265358979323846;

struct Audio {
    std::vector<float> L, R;        // R empty: mono
    float rate = 44100;
    std::string path, name;
    double fileSeconds = 0;
};

struct Onset { int pos; float strength; };

struct Sample {
    std::vector<float> ch[2][kLevels];
    int frames = 0, len[kLevels] = {};
    float rate = 44100;
    bool stereo = false;
    float peaks[kPeaks] = {};       // 0..1
    Onset onset[kOnsets] = {};      // strongest first
    int onsets = 0;
    double bpm = 120, fileSeconds = 0;
    std::string name, path;
};

inline double bessel0(double x)
{
    double sum = 1, t = 1;
    for (int k = 1; k < 32; ++k) { t *= (x * x) / (4.0 * k * k); sum += t; }
    return sum;
}

// Windowed-sinc kernels for read ratios 1 .. 2 in eighth-of-an-octave steps; above 2 the half-rate copies take over.
struct Kernels {
    static constexpr int K = 9, PHASES = 128;
    int taps[K];
    std::vector<float> t[K];        // (PHASES + 1) rows of taps
    std::vector<float> d[K];        // next row minus this one
    Kernels()
    {
        for (int k = 0; k < K; ++k) {
            const double r = std::pow(2.0, k / 8.0), fc = 0.443 / r;     // the stop band starts at the output's half rate
            const int n = 4 * (int)std::ceil(8.0 * r - 1e-9);              // 32 .. 64, a multiple of four
            taps[k] = n;
            t[k].assign((size_t)((PHASES + 1) * n), 0.0f);
            for (int p = 0; p <= PHASES; ++p) {
                const double frac = (double)p / PHASES;
                double sum = 0;
                float* row = &t[k][(size_t)(p * n)];
                for (int i = 0; i < n; ++i) {
                    const double x = (i - (n / 2 - 1)) - frac, u = x / (n / 2);
                    const double s = std::fabs(x) < 1e-9 ? 2 * fc : std::sin(2 * kPi * fc * x) / (kPi * x);
                    const double w = std::fabs(u) >= 1 ? 0 : bessel0(6.0 * std::sqrt(1 - u * u)) / bessel0(6.0);
                    row[i] = (float)(s * w);
                    sum += s * w;
                }
                for (int i = 0; i < n; ++i) row[i] = (float)(row[i] / sum);
            }
            d[k].resize((size_t)(PHASES * n));
            for (int i = 0; i < PHASES * n; ++i) d[k][(size_t)i] = t[k][(size_t)(i + n)] - t[k][(size_t)i];
        }
    }
};
inline const Kernels& kernels() { static const Kernels k; return k; }

// Which copy and kernel a read ratio needs.
struct ReadPlan {
    int level = 0, kernel = 0;
    double scale = 1;               // position in the copy = position * scale
    void set(double ratio)
    {
        double r = std::fabs(ratio);
        level = 0;
        while (r >= 2.0 && level < kLevels - 1) { r *= 0.5; ++level; }
        kernel = r <= 1.0 ? 0 : std::min(Kernels::K - 1, (int)std::ceil(8.0 * std::log2(r) - 1e-6));
        scale = 1.0 / (double)(1 << level);
    }
};

typedef float V4 __attribute__((vector_size(16)));
inline V4 load4(const float* p) { V4 v; std::memcpy(&v, p, 16); return v; }
inline void add4(float* p, V4 v) { v += load4(p); std::memcpy(p, &v, 16); }

// N taps, four at a time (SSE / NEON through the compiler's vector types), two sums side by side. The length is a
// template value so the compiler unrolls the whole thing.
template <int N, bool Stereo>
inline void readTaps(const float* x, const float* y, const float* a, const float* d, float pf, float* out)
{
    V4 l0 = { 0, 0, 0, 0 }, l1 = l0, r0 = l0, r1 = l0;
    const V4 f4 = { pf, pf, pf, pf };
    for (int k = 0; k + 8 <= N; k += 8) {
        const V4 c0 = load4(a + k) + load4(d + k) * f4, c1 = load4(a + k + 4) + load4(d + k + 4) * f4;
        l0 += load4(x + k) * c0;
        l1 += load4(x + k + 4) * c1;
        if (Stereo) { r0 += load4(y + k) * c0; r1 += load4(y + k + 4) * c1; }
    }
    if (N & 4) {
        const V4 c0 = load4(a + N - 4) + load4(d + N - 4) * f4;
        l0 += load4(x + N - 4) * c0;
        if (Stereo) r0 += load4(y + N - 4) * c0;
    }
    l0 += l1;
    out[0] = (l0[0] + l0[1]) + (l0[2] + l0[3]);
    if (Stereo) { r0 += r1; out[1] = (r0[0] + r0[1]) + (r0[2] + r0[3]); }
    else out[1] = out[0];
}

// n samples from pos, moving by step each; leaves pos after the last one. out holds left, right pairs.
template <int N, bool Stereo>
inline void readRunN(const Sample& s, const ReadPlan& plan, bool unity, double& pos, double step, int n, float* out)
{
    const int L = plan.level, len = s.len[L];
    const float* table = kernels().t[plan.kernel].data();
    const float* delta = kernels().d[plan.kernel].data();
    const float* x = s.ch[0][L].data();
    const float* y = Stereo ? s.ch[1][L].data() : x;
    double at = pos;
    for (int j = 0; j < n; ++j, at += step) {
        const double p = at * plan.scale;
        int i = (int)p;
        if (p < i) --i;
        const double frac = p - i;
        if (i < -8) i = -8;
        if (i > len + 8) i = len + 8;
        if (unity && frac == 0.0) {
            out[2 * j] = x[i + kPad];
            out[2 * j + 1] = y[i + kPad];
            continue;
        }
        const double ph = frac * Kernels::PHASES;
        const int pi = (int)ph;
        const int first = i - (N / 2 - 1) + kPad;
        readTaps<N, Stereo>(x + first, y + first, table + pi * N, delta + pi * N, (float)(ph - pi), out + 2 * j);
    }
    pos = at;
}

template <bool Stereo>
inline void readRun(const Sample& s, const ReadPlan& plan, bool unity, double& pos, double step, int n, float* out)
{
    switch (kernels().taps[plan.kernel]) {
        case 32: readRunN<32, Stereo>(s, plan, unity, pos, step, n, out); break;
        case 36: readRunN<36, Stereo>(s, plan, unity, pos, step, n, out); break;
        case 40: readRunN<40, Stereo>(s, plan, unity, pos, step, n, out); break;
        case 44: readRunN<44, Stereo>(s, plan, unity, pos, step, n, out); break;
        case 48: readRunN<48, Stereo>(s, plan, unity, pos, step, n, out); break;
        case 52: readRunN<52, Stereo>(s, plan, unity, pos, step, n, out); break;
        case 56: readRunN<56, Stereo>(s, plan, unity, pos, step, n, out); break;
        case 60: readRunN<60, Stereo>(s, plan, unity, pos, step, n, out); break;
        default: readRunN<64, Stereo>(s, plan, unity, pos, step, n, out); break;
    }
}

// "Loop 90bpm" says its own tempo
inline double tempoInName(const std::string& s)
{
    std::string low = s;
    for (auto& c : low) if (c >= 'A' && c <= 'Z') c = (char)(c + 32);
    const size_t k = low.find("bpm");
    if (k == std::string::npos) return 0;
    size_t e = k;
    while (e > 0 && (low[e - 1] == ' ' || low[e - 1] == '_')) --e;
    size_t b = e;
    while (b > 0 && ((low[b - 1] >= '0' && low[b - 1] <= '9') || low[b - 1] == '.')) --b;
    if (b == e) return 0;
    const double v = std::atof(low.substr(b, e - b).c_str());
    return v >= 40 && v <= 240 ? v : 0;
}

inline void findOnsets(Sample& s)
{
    const int hop = std::max(32, (int)(s.rate / 200.0f)), count = s.frames / hop;
    if (count < 4) return;
    std::vector<float> e((size_t)count), flux((size_t)count, 0.0f);
    float top = 1e-9f;
    const float* x = s.ch[0][0].data() + kPad;
    for (int k = 0; k < count; ++k) {
        float sum = 0;
        for (int i = k * hop; i < (k + 1) * hop; ++i) sum += x[i] * x[i];
        e[(size_t)k] = std::sqrt(sum / hop);
        top = std::max(top, e[(size_t)k]);
    }
    const float floorE = top * 0.02f;
    for (int k = 0; k < count; ++k) {
        const float before = k > 1 ? std::max(e[(size_t)k - 1], e[(size_t)k - 2]) : 0.0f;
        flux[(size_t)k] = e[(size_t)k] < floorE ? 0.0f : std::max(0.0f, std::log((e[(size_t)k] + floorE) / (before + floorE)));
    }
    std::vector<Onset> found;
    const int near = std::max(1, (int)(0.03f * s.rate / hop));
    for (int k = 1; k < count; ++k) {
        const float v = flux[(size_t)k];
        if (v < 0.35f) continue;
        bool peak = true;
        for (int j = std::max(0, k - near); j <= std::min(count - 1, k + near) && peak; ++j)
            if (flux[(size_t)j] > v || (j < k && flux[(size_t)j] == v)) peak = false;
        if (!peak) continue;
        // cut at the quietest sample in the 6 ms before the rise
        int best = k * hop;
        for (int i = k * hop; i >= std::max(0, k * hop - (int)(0.006f * s.rate)); --i)
            if (std::fabs(x[i]) < std::fabs(x[best])) best = i;
        found.push_back({ best, v * std::sqrt(e[(size_t)k]) });
    }
    std::sort(found.begin(), found.end(), [](const Onset& a, const Onset& b) { return a.strength > b.strength || (a.strength == b.strength && a.pos < b.pos); });
    s.onsets = (int)std::min<size_t>(kOnsets, found.size());
    for (int k = 0; k < s.onsets; ++k) s.onset[k] = found[(size_t)k];
}

inline Sample* makeSample(Audio&& a)
{
    Sample* s = new Sample();
    s->frames = (int)a.L.size();
    s->rate = a.rate;
    s->stereo = !a.R.empty();
    s->name = a.name;
    s->path = a.path;
    s->fileSeconds = a.fileSeconds;
    // half-band decimator, 63 taps
    float h[63];
    double sum = 0;
    for (int i = 0; i < 63; ++i) {
        const double x = i - 31, u = x / 32.0;
        const double v = (std::fabs(x) < 1e-9 ? 0.46 : std::sin(2 * kPi * 0.23 * x) / (kPi * x)) * bessel0(6.0 * std::sqrt(1 - u * u)) / bessel0(6.0);
        h[i] = (float)v; sum += v;
    }
    for (float& v : h) v = (float)(v / sum);
    for (int c = 0; c < (s->stereo ? 2 : 1); ++c) {
        std::vector<float>& src = c ? a.R : a.L;
        src.resize((size_t)s->frames, 0.0f);
        s->ch[c][0].assign((size_t)(s->frames + 2 * kPad), 0.0f);
        std::copy(src.begin(), src.end(), s->ch[c][0].begin() + kPad);
        s->len[0] = s->frames;
        for (int L = 1; L < kLevels; ++L) {
            const int from = s->len[L - 1], n = (from + 1) / 2;
            s->len[L] = n;
            s->ch[c][L].assign((size_t)(n + 2 * kPad), 0.0f);
            const float* in = s->ch[c][L - 1].data() + kPad;
            for (int i = 0; i < n; ++i) {
                float v = 0;
                for (int k = 0; k < 63; ++k) v += h[k] * in[2 * i + k - 31];
                s->ch[c][L][(size_t)(i + kPad)] = v;
            }
        }
        std::vector<float>().swap(src);
    }
    float top = 1e-6f;
    for (int c = 0; c < kPeaks; ++c) {
        float v = 0;
        for (int i = (int)((int64_t)c * s->frames / kPeaks); i < (int)((int64_t)(c + 1) * s->frames / kPeaks); ++i)
            v = std::max(v, std::fabs(s->ch[0][0][(size_t)(i + kPad)]));
        s->peaks[c] = v;
        top = std::max(top, v);
    }
    for (float& v : s->peaks) v = std::sqrt(v / top);
    findOnsets(*s);
    const double secs = std::max(0.05, s->frames / (double)s->rate);
    s->bpm = tempoInName(s->name);
    if (s->bpm <= 0) {                // else a power of two beats landing nearest 105 bpm
        double err = 1e9;
        for (int b = 1; b <= 64; b *= 2) {
            const double bpm = b * 60.0 / secs, d = std::fabs(std::log2(bpm / 105.0));
            if (d < err) { err = d; s->bpm = bpm; }
        }
    }
    return s;
}

}  // namespace sh
