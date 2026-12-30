// sh_engine.h - slicing, voices, per-slice effects, arp, pulse and the mix. Real-time: nothing here allocates.
//
// Signal flow: one sound -> Start / End trim -> up to 16 slices -> voices (each read head runs through its slice's
// crush, EQ, level and pan, and feeds the shared echo and reverb with that slice's send) -> echo + reverb returns
// -> Output -> Pulse -> soft limit.
//
// A voice has two read heads. When the current one is a few milliseconds from the end of its stretch, the next
// stretch starts on the other head and the two are cross-faded, so loops, turns and slice changes make no click.
//
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 GreasyCratez
#pragma once

#include "sh_fx.h"
#include "sh_params.h"

namespace sh {

constexpr int kTick = 32, kVoices = 16, kPool = 24, kHeld = 32;
constexpr int kOrig = kSlices;          // the pseudo-slice "Play Original" reads: the whole file, no effects
constexpr float kRateBeats[6] = { 1.0f, 0.5f, 1.0f / 3.0f, 0.25f, 1.0f / 6.0f, 0.125f };
constexpr float kPulseBeats[5] = { 2.0f, 1.0f, 0.5f, 0.25f, 0.125f };
constexpr float kFeel[3] = { 1.0f, 1.5f, 2.0f / 3.0f };
constexpr float kEchoBeats[5] = { 0.25f, 0.5f, 0.75f, 1.0f, 1.5f };

struct SliceCtl {
    float vol = 80, pan = 0, apan = 0, crush = 0, echo = 0, verb = 0, eqlo = 0, eqmid = 0, eqhi = 0, nstart = 0, nend = 0;
    int pitch = 0, cents = 0, filt = 0;
    bool rev = false, fxon = true, mute = false, solo = false;
};
struct Ctl {
    float start = 0, end = 1, attack = 1.2f, release = 120, sustain = 1, output = 0;
    int slices = 8, slicing = 0, keymode = 1, select = 1, playback = 0, transpose = 0;
    bool sync = false, arp = false;
    float sampleBpm = 39;
    int arpRate = 3, arpDir = 0, pulseRate = 3, pulseFeel = 0, echoTime = 2;
    float pulseDepth = 0, pulseSwing = 0, echoFb = 0.38f, echoTone = 0.5f, echoLevel = 0.7f, verbSize = 0.55f, verbDamp = 0.45f, verbLevel = 0.7f;
    SliceCtl s[kSlices];
};

class Engine {
public:
    Ctl c;

    void prepare(double sr)
    {
        sr_ = sr;
        decay_ = (float)(1 - std::exp(-1.0 / (0.1 * sr)));
        smooth_ = (float)(1 - std::exp(-1.0 / (0.002 * sr)));
        slow_ = (float)(1 - std::exp(-1.0 / (0.012 * sr)));
        edge_ = (float)(1 - std::exp(-1.0 / (0.001 * sr)));
        lastM_ = -1; toneWas_ = -1;
        echo_.prepare(sr);
        verb_.prepare(sr);
        kernels();
        reset();
    }

    void reset()
    {
        for (auto& v : voice_) v.on = false;
        echo_.clear();
        verb_.clear();
        held_ = 0;
        pedal_ = false;
        bend_ = 0;
        panic_ = 0;
        dcL_ = dcR_ = dxL_ = dxR_ = 0;
        pulse_ = pulse1_ = 1;
        depth_ = c.pulseDepth;
        fresh_ = true;
        lastArp_ = -1;
        free_ = 0;
        arpStep_ = 0;
        orig_ = false;
        order_ = 0;
        lastPick_ = -1;
    }

    const Sample* sample() const { return smp_; }
    // a new sound: whatever plays the old one is faded out fast; voices keep their own pointer until they end
    void setSample(const Sample* s)
    {
        if (s == smp_) return;
        for (auto& v : voice_) if (v.on) kill(v);
        smp_ = s;
        boundsKey_ = -1;
    }
    bool uses(const Sample* s) const { for (auto& v : voice_) if (v.on && v.smp == s) return true; return false; }

    // slice edges in sample frames, for the playing side and the display
    int count() const { return count_; }
    double edgeA(int i) const { return a_[i]; }
    double edgeZ(int i) const { return z_[i]; }

    void updateBounds()
    {
        if (!smp_) { count_ = 0; return; }
        const int n = std::max(1, std::min(kSlices, c.slices));
        double key = c.start * 1000003.0 + c.end * 999983.0 + n * 131.0 + c.slicing * 7.0;
        for (int i = 0; i < n; ++i) key += (c.s[i].nstart * 17.0 + c.s[i].nend * 29.0) * (i + 3);
        if (key == boundsKey_) return;
        boundsKey_ = key;
        count_ = n;
        const double F = smp_->frames;
        double lo = std::min(c.start, c.end) * F, hi = std::max(c.start, c.end) * F;
        const double least = std::min(F, smp_->rate * 0.02);
        if (hi - lo < least) { hi = std::min(F, lo + least); lo = std::max(0.0, hi - least); }
        double cut[kSlices + 1];
        if (c.slicing == 0) for (int i = 0; i <= n; ++i) cut[i] = lo + (hi - lo) * i / n;
        else {
            int have = 0;
            const double gap = std::max(smp_->rate * 0.03, (hi - lo) / (n * 4.0));
            cut[have++] = lo;
            cut[have++] = hi;
            for (int k = 0; k < smp_->onsets && have < n + 1; ++k) {
                const double p = smp_->onset[k].pos;
                bool ok = p > lo && p < hi;
                for (int j = 0; j < have && ok; ++j) ok = std::fabs(cut[j] - p) >= gap;
                if (ok) cut[have++] = p;
            }
            std::sort(cut, cut + have);
            while (have < n + 1) {          // too few attacks: halve the longest piece
                int at = 0;
                for (int j = 1; j + 1 < have; ++j) if (cut[j + 1] - cut[j] > cut[at + 1] - cut[at]) at = j;
                for (int j = have; j > at + 1; --j) cut[j] = cut[j - 1];
                cut[at + 1] = 0.5 * (cut[at] + cut[at + 2]);
                ++have;
            }
        }
        for (int i = 0; i < n; ++i) {
            const double len = cut[i + 1] - cut[i];
            double a = cut[i] + len * c.s[i].nstart * 0.01, z = cut[i + 1] + len * c.s[i].nend * 0.01;
            a = std::max(0.0, std::min(F - 32, a));
            z = std::max(a + 32, std::min(F, z));
            a_[i] = std::floor(a);
            z_[i] = std::floor(z);
        }
    }

    // ----- playing --------------------------------------------------------------------------------------------------
    void noteOn(int note, int vel)
    {
        if (panic_ > 0) { const Sample* s = smp_; reset(); smp_ = s; }
        const float v = 0.25f + 0.75f * vel / 127.0f;
        for (int i = 0; i < held_; ++i) if (heldNote_[i] == note) { removeHeld(i); break; }
        if (held_ < kHeld) { heldNote_[held_] = note; heldVel_[held_] = v; heldKey_[held_] = true; ++held_; }
        if (c.arp) {
            if (held_ == 1) { arpStep_ = 0; lastArp_ = -1; if (!playing_) free_ = 0; }
            return;
        }
        for (auto& o : voice_) if (o.on && o.note == note && !o.orig && !o.dying) kill(o);
        trigger(note, v, false, 0);
    }
    void noteOff(int note)
    {
        for (int i = 0; i < held_; ++i)
            if (heldNote_[i] == note) {
                if (pedal_) heldKey_[i] = false;
                else { removeHeld(i); release(note); }
                break;
            }
    }
    void pedal(bool down)
    {
        pedal_ = down;
        if (!down)
            for (int i = held_ - 1; i >= 0; --i)
                if (!heldKey_[i]) { const int n = heldNote_[i]; removeHeld(i); release(n); }
    }
    void bend(float semis) { bend_ = semis; }
    void allOff() { held_ = 0; pedal_ = false; orig_ = false; panic_ = std::max(1, (int)(sr_ * 0.005)); }

    void audition(int slice) { if (smp_ && slice < count_) start(-1, slice, 1.0f, false, 0); }
    void playOriginal(bool on)
    {
        if (on && !orig_ && smp_) { start(-2, kOrig, 1.0f, false, 0); orig_ = true; }
        else if (!on && orig_) { for (auto& v : voice_) if (v.on && v.orig) kill(v); orig_ = false; }
    }
    bool originalPlaying() const { return orig_; }

    // where the newest voice is: slice, and position 0..1 of the file (-1: nothing sounds)
    float playPos() const
    {
        const Voice* best = nullptr;
        for (auto& v : voice_) if (v.on && !v.dying && v.smp == smp_ && (!best || v.born > best->born)) best = &v;
        if (!best || !smp_) return -1;
        const double p = best->head[best->cur].pos / smp_->frames;
        return (float)std::max(0.0, std::min(1.0, p));
    }
    bool sounding() const { for (auto& v : voice_) if (v.on) return true; return false; }
    int active() const { int n = 0; for (auto& v : voice_) n += v.on && !v.dying; return n; }
    int lastSliceStarted() const { return lastStarted_; }

    void run(float* L, float* R, int n, double bpm, double ppq, bool playing)
    {
        playing_ = playing;
        bpm_ = bpm;
        int done = 0;
        while (done < n) {
            const int m = std::min(kTick, n - done);
            const double beatsPerSample = bpm / (60.0 * sr_);
            const double beat = playing ? ppq + beatsPerSample * done : free_;
            tick(m, beat, beatsPerSample);
            render(L + done, R + done, m, beat, beatsPerSample);
            free_ += beatsPerSample * m;
            done += m;
        }
    }

private:
    struct Head {
        int slice = 0, dir = 1;
        double pos = 0, a = 0, z = 0;
        State st[4];
        float hold[2] = {};
        double holdPhase = 1;
    };
    struct Voice {
        bool on = false, dying = false, gate = false, gated = false, orig = false, releasing = false, fading = false;
        const Sample* smp = nullptr;
        int note = -1, root = 0, step = 0, cur = 0, stage = 0, fadeN = 1, fadeAt = 0, gateLeft = 0;
        float vel = 1, env = 0, relStep = 0, keyShift = 0;
        uint32_t born = 0;
        Head head[2];
        double semis[2] = { 1e9, 1e9 }, pw[2] = { 1, 1 };
    };

    void removeHeld(int i)
    {
        for (int j = i; j + 1 < held_; ++j) { heldNote_[j] = heldNote_[j + 1]; heldVel_[j] = heldVel_[j + 1]; heldKey_[j] = heldKey_[j + 1]; }
        --held_;
    }
    void release(int note)
    {
        if (c.arp) return;
        for (auto& v : voice_)
            if (v.on && v.note == note && !v.dying) { v.gate = false; if (v.gated) rel(v, c.release); }
    }
    void rel(Voice& v, float ms)
    {
        v.releasing = true;
        v.relStep = std::max(v.env, 0.0001f) / std::max(1.0f, (float)(ms * 0.001 * sr_));
    }
    void kill(Voice& v) { v.dying = true; rel(v, 4.0f); }

    bool audible(int i) const
    {
        bool anySolo = false;
        for (int k = 0; k < count_; ++k) anySolo = anySolo || c.s[k].solo;
        return i < count_ && !c.s[i].mute && (!anySolo || c.s[i].solo);
    }
    float uniform()
    {
        rng_ ^= rng_ << 13; rng_ ^= rng_ >> 17; rng_ ^= rng_ << 5;
        return (float)(rng_ >> 8) * (1.0f / 16777216.0f);
    }
    // Pitch Keys: which slice the next key gets
    int walk()
    {
        int pool[kSlices], n = 0;
        for (int i = 0; i < count_; ++i) if (audible(i)) pool[n++] = i;
        if (n == 0) return -1;
        int pick;
        if (c.select == 0) pick = pool[order_++ % (uint32_t)n];
        else {
            pick = pool[std::min(n - 1, (int)(uniform() * n))];
            if (c.select == 1 && n > 1 && pick == lastPick_)
                for (int k = 0; k < n; ++k) if (pool[k] == lastPick_) { pick = pool[(k + 1 + std::min(n - 2, (int)(uniform() * (n - 1)))) % n]; break; }
        }
        lastPick_ = pick;
        return pick;
    }
    void trigger(int note, float vel, bool gated, int gateSamples)
    {
        updateBounds();
        if (!smp_ || count_ == 0) return;
        if (c.keymode == 1) {
            const int k = (note - 36) % count_;
            const int slice = k < 0 ? k + count_ : k;
            if (audible(slice)) start(note, slice, vel, gated, gateSamples);
        } else {
            const int slice = walk();
            if (slice >= 0) start(note, slice, vel, gated, gateSamples, (float)(note - 60));
        }
    }
    void place(Voice& v, Head& h, int slice, int dir)
    {
        h.slice = slice;
        if (slice == kOrig) { h.a = 0; h.z = v.smp->frames; }
        else { h.a = a_[slice]; h.z = z_[slice]; if (c.s[slice].rev) dir = -dir; }
        h.dir = dir;
        h.pos = dir > 0 ? h.a : h.z - 1;
        for (auto& s : h.st) s = State();
        h.hold[0] = h.hold[1] = 0;
        h.holdPhase = 1;
    }
    void start(int note, int slice, float vel, bool gated, int gateSamples, float keyShift = 0)
    {
        int playing = 0;
        Voice* oldest = nullptr;
        for (auto& v : voice_) if (v.on && !v.dying) { ++playing; if (!oldest || v.born < oldest->born) oldest = &v; }
        if (playing >= kVoices && oldest) kill(*oldest);
        Voice* v = nullptr;
        for (auto& x : voice_) if (!x.on) { v = &x; break; }
        if (!v) for (auto& x : voice_) if (x.dying && (!v || x.env < v->env)) v = &x;
        if (!v) return;
        *v = Voice();
        v->on = true; v->smp = smp_; v->note = note; v->vel = vel; v->root = slice; v->born = ++serial_;
        v->orig = slice == kOrig; v->keyShift = keyShift;
        v->gate = true; v->gateLeft = gateSamples;
        v->gated = gated || (!v->orig && c.playback != 0 && note >= 0);
        place(*v, v->head[0], slice, 1);
        lastStarted_ = slice;
    }
    // the stretch after this one, for the loop and Evolving: N forward, N+1 backward, N+1 forward, N+2 backward ...
    bool next(Voice& v, int& slice, int& dir)
    {
        if (v.orig || c.playback == 0 || v.note < 0) return false;
        if (c.playback == 1) { slice = v.root < count_ ? v.root : 0; dir = 1; return true; }
        ++v.step;
        dir = (v.step & 1) ? -1 : 1;
        slice = v.root < count_ ? v.root : 0;
        for (int m = (v.step + 1) / 2, guard = 0; m > 0 && guard < 4096; ++guard) {
            slice = (slice + 1) % count_;
            bool any = false;
            for (int k = 0; k < count_; ++k) any = any || audible(k);
            if (!any || audible(slice)) --m;
        }
        return true;
    }

    void tick(int m, double beat, double bps)
    {
        updateBounds();
        // arp: one step each time the beat grid is crossed
        if (c.arp && held_ > 0 && smp_) {
            const double len = kRateBeats[c.arpRate];
            const long long at = (long long)std::floor((beat + bps * m * 0.5) / len);
            if (at != lastArp_) {
                lastArp_ = at;
                int idx[kHeld];
                for (int i = 0; i < held_; ++i) idx[i] = i;
                for (int i = 1; i < held_; ++i)
                    for (int j = i; j > 0 && heldNote_[idx[j]] < heldNote_[idx[j - 1]]; --j) std::swap(idx[j], idx[j - 1]);
                const int n = held_, cycle = n > 1 ? 2 * n - 2 : 1;
                int k = (int)(arpStep_ % (uint32_t)n);
                if (c.arpDir == 1) { const int p = (int)(arpStep_ % (uint32_t)cycle); k = p < n ? p : cycle - p; }
                else if (c.arpDir == 2) { const int p = (int)(arpStep_ % (uint32_t)cycle); k = n - 1 - (p < n ? p : cycle - p); }
                else if (c.arpDir == 3) k = std::min(n - 1, (int)(uniform() * n));
                ++arpStep_;
                const int gate = std::max(64, (int)(len * 0.9 / bps));
                trigger(heldNote_[idx[k]], heldVel_[idx[k]], true, gate);
            }
        }
        // per-slice targets, smoothed
        bool anySolo = false;
        for (int i = 0; i < count_; ++i) anySolo = anySolo || c.s[i].solo;
        const bool now = fresh_;
        if (m != lastM_) {
            lastM_ = m;
            glide_ = (float)(1 - std::exp(-(double)m / (0.004 * sr_)));
        }
        const float k = now ? 1.0f : glide_;
        if (now) depth_ = c.pulseDepth;
        // one LFO value per tick; each slice is its own fixed angle round the circle from it
        if (panCount_ != count_) {
            panCount_ = count_;
            for (int i = 0; i <= kSlices; ++i) {
                const double a = 2 * kPi * (double)i / std::max(1, count_);
                panCos_[i] = (float)std::cos(a);
                panSin_[i] = (float)std::sin(a);
            }
        }
        const float lfoS = (float)std::sin(kPi * beat), lfoC = (float)std::cos(kPi * beat);
        for (int i = 0; i <= kSlices; ++i) {
            Slice& o = slice_[i];
            SliceCtl s;
            if (i < kSlices) s = c.s[i];
            const bool heard = i == kOrig || (!s.mute && (!anySolo || s.solo));
            const bool fx = s.fxon;
            float pan = s.pan * 0.01f;
            if (fx && s.apan > 0) pan += s.apan * 0.01f * (lfoS * panCos_[i] + lfoC * panSin_[i]);
            pan = std::max(-1.0f, std::min(1.0f, pan));
            const float vol = heard ? (i == kOrig ? 0.8f : s.vol * 0.01f) : 0.0f;
            const float gl = vol * std::min(1.0f, 1.0f - pan), gr = vol * std::min(1.0f, 1.0f + pan);
            const float se = fx ? s.echo * 0.01f : 0.0f, sv = fx ? s.verb * 0.01f : 0.0f;
            o.gl0 = now ? gl : o.gl; o.gr0 = now ? gr : o.gr; o.se0 = now ? se : o.se; o.sv0 = now ? sv : o.sv;
            o.gl = o.gl0 + (gl - o.gl0) * k; o.gr = o.gr0 + (gr - o.gr0) * k;
            o.se = o.se0 + (se - o.se0) * k; o.sv = o.sv0 + (sv - o.sv0) * k;
            o.crush = fx ? s.crush * 0.01f : 0.0f;
            if (o.crush != o.crushWas) { o.crushWas = o.crush; o.q = 2.0f + std::pow(2.0f, 14.0f * (1.0f - o.crush)); o.iq = 1.0f / o.q; }
            // EQ: the dB value glides, and render() ramps the coefficients sample by sample while it does
            const float want[3] = { fx ? s.eqlo : 0.0f, fx ? s.eqmid : 0.0f, fx ? s.eqhi : 0.0f };
            static constexpr double freq[3] = { 200, 1000, 4000 }, q[3] = { 0.707, 0.8, 0.707 };
            for (int f = 0; f < 3; ++f) {
                const float to = std::fabs(want[f]) < 0.05f ? 0.0f : want[f];
                float& db = o.db[f];
                db += (to - db) * (now ? 1.0f : k * 0.5f);
                if (std::fabs(db - to) < 0.01f) db = to;
                const bool moved = now || db != o.made[f];
                o.ramp[f] = moved && !now;
                o.co0[f] = o.co[f];
                if (moved) {
                    if (!now && o.made[f] == 0.0f) o.co0[f] = design(f, sr_, freq[f], 0.0, q[f]);    // was skipped: ramp from flat
                    o.made[f] = db;
                    o.co[f] = design(f, sr_, freq[f], db, q[f]);
                }
                o.on[f] = o.ramp[f] || db != 0.0f;
            }
            // high / low pass: cross-faded in and out of the dry sound; a change of kind goes through dry
            const int filt = fx ? s.filt : 0;
            const bool other = filt != o.kind;
            if (now || (other && o.wet <= 0.0f)) {
                o.kind = filt;
                o.co[3] = filt == 1 ? design(3, sr_, 350, 0) : filt == 2 ? design(4, sr_, 2500, 0) : Coef();
            }
            const float to = o.kind != 0 && o.kind == filt ? 1.0f : 0.0f, step = (float)(m / (0.03 * sr_));
            o.wet0 = now ? to : o.wet;
            o.wet = now ? to : to > o.wet ? std::min(to, o.wet + step) : std::max(to, o.wet - step);
        }
        fresh_ = false;
        // echo and reverb settings
        echo_.target = (float)std::min((double)echo_.l.size() - 4, std::max(32.0, kEchoBeats[c.echoTime] / bps));
        if (echoFresh_) { echo_.len = echo_.target; echoFresh_ = false; }
        echo_.fb += (c.echoFb - echo_.fb) * std::min(1.0f, (float)(m / (0.02 * sr_)));
        if (c.echoTone != toneWas_) {
            toneWas_ = c.echoTone;
            echo_.k = (float)(1 - std::exp(-2 * kPi * (900.0 * std::pow(12.0, (double)c.echoTone)) / sr_));
        }
        if (c.verbSize != vSize_ || c.verbDamp != vDamp_) { vSize_ = c.verbSize; vDamp_ = c.verbDamp; verb_.set(vSize_, vDamp_); }
    }

    // n samples of one head: read, crush, EQ, filter. j0 is where in the tick they start.
    void headBlock(Voice& v, Head& h, double ratio, const ReadPlan& plan, int j0, int n, float inv, V2* out)
    {
        const Slice& s = slice_[h.slice];
        float* raw = reinterpret_cast<float*>(out);
        if (v.smp->stereo) readRun<true>(*v.smp, plan, ratio == 1.0, h.pos, ratio * h.dir, n, raw);
        else readRun<false>(*v.smp, plan, ratio == 1.0, h.pos, ratio * h.dir, n, raw);
        if (s.crush > 0.001f) {
            // fewer samples per second and fewer bits
            const double rate = 1.0 / (1.0 + s.crush * s.crush * 23.0);
            for (int j = 0; j < n; ++j) {
                h.holdPhase += rate;
                if (h.holdPhase >= 1.0) {
                    h.holdPhase -= 1.0;
                    for (int ch = 0; ch < 2; ++ch) h.hold[ch] = (float)(int)(out[j][ch] * s.q + (out[j][ch] < 0 ? -0.5f : 0.5f)) * s.iq;
                }
                out[j] = V2{ h.hold[0], h.hold[1] };
            }
        }
        const bool filter = s.kind != 0 && (s.wet > 0.0f || s.wet0 > 0.0f), full = filter && s.wet >= 1.0f && s.wet0 >= 1.0f;
        const Coef* co[4];
        State* st[4];
        int count = 0;
        auto flush = [&] {          // run the settled sections gathered so far
            if (count == 1) cascade<1>(co, st, out, n);
            else if (count == 2) cascade<2>(co, st, out, n);
            else if (count == 3) cascade<3>(co, st, out, n);
            else if (count == 4) cascade<4>(co, st, out, n);
            count = 0;
        };
        for (int f = 0; f < 3; ++f) {
            if (!s.on[f]) continue;
            if (!s.ramp[f]) { co[count] = &s.co[f]; st[count] = &h.st[f]; ++count; continue; }
            flush();
            State z = h.st[f];
            const Coef a = s.co0[f], b = s.co[f];
            for (int j = 0; j < n; ++j) {
                const float t = (j0 + j + 1) * inv;
                Coef x;
                x.b0 = a.b0 + (b.b0 - a.b0) * t; x.b1 = a.b1 + (b.b1 - a.b1) * t; x.b2 = a.b2 + (b.b2 - a.b2) * t;
                x.a1 = a.a1 + (b.a1 - a.a1) * t; x.a2 = a.a2 + (b.a2 - a.a2) * t;
                out[j] = biquad(x, z, out[j]);
            }
            h.st[f] = z;
        }
        if (full) { co[count] = &s.co[3]; st[count] = &h.st[3]; ++count; }
        flush();
        if (filter && !full) {          // fading in or out of the dry sound
            State z = h.st[3];
            const Coef a = s.co[3];
            for (int j = 0; j < n; ++j) {
                const float w = s.wet0 + (s.wet - s.wet0) * ((j0 + j + 1) * inv);
                const V2 x = out[j];
                out[j] = x + (biquad(a, z, x) - x) * w;
            }
            h.st[3] = z;
        }
    }

    // gains (and sends) of one head into the tick's buses, two samples at a time
    template <class S> static void mixHead(const S& s, const V2* in, const float* g, int j0, int n, float inv, float* dry, float* echo, float* room)
    {
        const bool sends = s.se != 0 || s.sv != 0 || s.se0 != 0 || s.sv0 != 0;
        const V4 pan0 = { s.gl0, s.gr0, s.gl0, s.gr0 }, panD = { s.gl - s.gl0, s.gr - s.gr0, s.gl - s.gl0, s.gr - s.gr0 };
        const float* x = reinterpret_cast<const float*>(in);
        int q = 0;
        for (; q + 2 <= n; q += 2) {
            const float t0 = (j0 + q + 1) * inv, t1 = (j0 + q + 2) * inv;
            const V4 t = { t0, t0, t1, t1 }, amp = { g[q], g[q], g[q + 1], g[q + 1] };
            const V4 y = load4(x + 2 * q) * amp * (pan0 + panD * t);
            add4(dry + 2 * (j0 + q), y);
            if (sends) {
                add4(echo + 2 * (j0 + q), y * (s.se0 + (s.se - s.se0) * t));
                add4(room + 2 * (j0 + q), y * (s.sv0 + (s.sv - s.sv0) * t));
            }
        }
        if (q < n) {
            const float t = (j0 + q + 1) * inv;
            for (int ch = 0; ch < 2; ++ch) {
                const float y = x[2 * q + ch] * g[q] * ((ch ? s.gr0 : s.gl0) + ((ch ? s.gr - s.gr0 : s.gl - s.gl0)) * t);
                const int at = 2 * (j0 + q) + ch;
                dry[at] += y;
                if (sends) { echo[at] += y * (s.se0 + (s.se - s.se0) * t); room[at] += y * (s.sv0 + (s.sv - s.sv0) * t); }
            }
        }
    }

    void render(float* L, float* R, int m, double beat, double bps)
    {
        float dry[2 * kTick] = {}, echo[2 * kTick] = {}, room[2 * kTick] = {};       // left, right pairs
        const float inv = 1.0f / (float)m;
        const double speed = c.sync && smp_ ? std::max(0.25, std::min(4.0, bpm_ / (c.sampleBpm >= 40 ? c.sampleBpm : smp_->bpm))) : 1.0;
        const float attack = 1.0f / std::max(1.0f, (float)(c.attack * 0.001 * sr_));
        for (auto& v : voice_) {
            if (!v.on) continue;
            if (v.gated && !v.releasing && v.gateLeft > 0 && (v.gateLeft -= m) <= 0) { v.gate = false; rel(v, c.release); }
            double ratio[2];
            ReadPlan plan[2];
            auto plan_ = [&](int i) {
                const Head& h = v.head[i];
                const SliceCtl* s = h.slice < kSlices ? &c.s[h.slice] : nullptr;
                const double semis = s ? s->pitch + s->cents * 0.01 + c.transpose + v.keyShift + bend_ : 0.0;
                if (semis != v.semis[i]) { v.semis[i] = semis; v.pw[i] = std::pow(2.0, semis / 12.0); }
                double r = (double)v.smp->rate / sr_ * (s ? speed * v.pw[i] : 1.0);
                ratio[i] = std::max(1.0 / 16, std::min(16.0, r));
                plan[i].set(ratio[i]);
            };
            plan_(v.cur);
            if (v.fading) plan_(v.cur ^ 1);
            for (int j = 0; j < m && v.on;) {
                Head& h = v.head[v.cur];
                // how many samples run before anything changes (the next stretch starts, a fade ends, the sound ends)
                const double left = (h.dir > 0 ? h.z - h.pos : h.pos - h.a + 1) / ratio[v.cur];
                const int fadeN = std::max(1, (int)std::min(0.005 * sr_, (h.z - h.a) / ratio[v.cur] * 0.25));
                int n = m - j;
                bool ending = false;
                if (!v.fading) {
                    if (left <= fadeN) {
                        int slice, dir;
                        if (next(v, slice, dir)) {
                            v.fading = true; v.fadeN = fadeN; v.fadeAt = 0;
                            place(v, v.head[v.cur ^ 1], slice, dir);
                            plan_(v.cur ^ 1);
                        } else {
                            if (left <= 0) { finish(v); break; }
                            ending = true;
                            n = std::min(n, std::max(1, (int)std::ceil(left)));
                        }
                    } else n = (int)std::min((double)n, std::max(1.0, std::ceil(left - fadeN)));
                }
                if (v.fading) n = std::min(n, v.fadeN - v.fadeAt);
                // envelope
                float amp[kTick];
                int run = 0;
                for (; run < n; ++run) {
                    if (v.releasing) { v.env -= v.relStep; if (v.env <= 0) break; }
                    else if (v.stage == 0) { v.env += attack; if (v.env >= 1) { v.env = 1; v.stage = 1; } }
                    else v.env += (c.sustain - v.env) * decay_;
                    amp[run] = v.env * v.vel * (ending ? (float)((left - run) / fadeN) : 1.0f);
                }
                const int heads = v.fading ? 2 : 1;
                for (int k = 0; k < heads && run > 0; ++k) {
                    const int i = v.cur ^ k;
                    V2 buf[kTick];
                    headBlock(v, v.head[i], ratio[i], plan[i], j, run, inv, buf);
                    float g[kTick];
                    if (v.fading) {
                        const float per = 1.0f / v.fadeN;
                        for (int q = 0; q < run; ++q) { const float mix = (float)(v.fadeAt + q) * per; g[q] = amp[q] * (k ? mix : 1.0f - mix); }
                    }
                    mixHead(slice_[v.head[i].slice], buf, v.fading ? g : amp, j, run, inv, dry, echo, room);
                }
                if (run < n) { finish(v); break; }
                if (v.fading && (v.fadeAt += run) >= v.fadeN) { v.fading = false; v.cur ^= 1; }
                j += run;
            }
        }
        if (c.output != outWas_) { outWas_ = c.output; outGain_ = c.output <= -39.9f ? 0.0f : std::pow(10.0f, c.output * 0.05f) * 0.8f; }
        const float out = outGain_;
        if (gain_ < 0) gain_ = out;
        const double step = kPulseBeats[c.pulseRate] * kFeel[c.pulseFeel];
        const float smooth = smooth_, slow = slow_, edge = edge_;
        const float dcR = (float)(1 - 2 * kPi * 8.0 / sr_);
        const double pair = 2 * step, first = step * (1.0 + c.pulseSwing * 0.005);
        double pt = 0;
        if (depth_ > 0 || c.pulseDepth > 0) { pt = std::floor(beat / pair) * pair; }
        for (int j = 0; j < m; ++j) {
            float a, b, x, y;
            echo_.tick(echo[2 * j], echo[2 * j + 1], a, b);
            verb_.tick(room[2 * j], room[2 * j + 1], x, y);
            elev_ += (c.echoLevel - elev_) * smooth * 0.2f;
            vlev_ += (c.verbLevel - vlev_) * smooth * 0.2f;
            float l = dry[2 * j] + a * elev_ + x * vlev_, r = dry[2 * j + 1] + b * elev_ + y * vlev_;
            const float yl = l - dxL_ + dcR * dcL_, yr = r - dxR_ + dcR * dcR_;
            dxL_ = l; dxR_ = r; dcL_ = yl; dcR_ = yr;
            gain_ += (out - gain_) * smooth * 0.25f;
            float p = 1.0f;
            depth_ += (c.pulseDepth - depth_) * slow;          // turning Depth does not step the gate
            if (depth_ < 1e-5f && c.pulseDepth <= 0) depth_ = 0;
            if (depth_ > 0) {
                double t = (beat + bps * j) - pt;       // pt: where this tick's gate pair began
                while (t >= pair) t -= pair;
                if (t < 0) t += pair;
                const bool on = t < first ? t < first * 0.5 : t - first < (pair - first) * 0.5;
                p = on ? 1.0f : 1.0f - depth_;
            }
            pulse1_ += (p - pulse1_) * edge;             // twice over: the gate's corners are round too
            pulse_ += (pulse1_ - pulse_) * edge;
            float g = gain_ * pulse_;
            if (panic_ > 0) {
                g *= (float)panic_ / (float)(sr_ * 0.005);
                if (--panic_ == 0) {
                    for (auto& v : voice_) v.on = false;
                    echo_.clear(); verb_.clear();
                    dcL_ = dcR_ = dxL_ = dxR_ = 0;
                    orig_ = false;
                    L[j] = R[j] = 0;
                    continue;
                }
            }
            const float ol = soft(yl * g), orr = soft(yr * g);
            L[j] = std::fabs(ol) < 1e-15f ? 0.0f : ol;       // tails end in true zero
            R[j] = std::fabs(orr) < 1e-15f ? 0.0f : orr;
        }
    }
    void finish(Voice& v) { v.on = false; if (v.orig) orig_ = false; }

    struct Slice {
        float gl = 0, gr = 0, se = 0, sv = 0, gl0 = 0, gr0 = 0, se0 = 0, sv0 = 0, crush = 0, crushWas = -1, q = 1, iq = 1;
        float db[3] = {}, made[3] = {}, wet = 0, wet0 = 0;
        int kind = 0;
        bool on[3] = {}, ramp[3] = {};
        Coef co[4], co0[3];
    };
    float edge_ = 0, panCos_[kSlices + 1] = {}, panSin_[kSlices + 1] = {}, glide_ = 0, decay_ = 0, smooth_ = 0, slow_ = 0, outWas_ = 1e9f, outGain_ = 0, toneWas_ = -1, depth_ = 0;
    int panCount_ = -1, lastM_ = -1;


    const Sample* smp_ = nullptr;
    double sr_ = 44100, a_[kSlices] = {}, z_[kSlices] = {}, boundsKey_ = -1, free_ = 0, bpm_ = 120;
    int count_ = 0, held_ = 0, heldNote_[kHeld] = {}, panic_ = 0, lastPick_ = -1, lastStarted_ = -1;
    float heldVel_[kHeld] = {}, bend_ = 0, gain_ = -1, elev_ = 0.7f, vlev_ = 0.7f, pulse_ = 1, pulse1_ = 1, dcL_ = 0, dcR_ = 0, dxL_ = 0, dxR_ = 0, vSize_ = -1, vDamp_ = -1;
    bool heldKey_[kHeld] = {}, pedal_ = false, fresh_ = true, echoFresh_ = true, playing_ = false, orig_ = false;
    long long lastArp_ = -1;
    uint32_t arpStep_ = 0, order_ = 0, serial_ = 0, rng_ = 0x51A2D5u;
    Voice voice_[kPool];
    Slice slice_[kSlices + 1];
    Echo echo_;
    Reverb verb_;
};

}  // namespace sh
