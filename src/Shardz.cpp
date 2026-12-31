// GreasyCratez Shardz: one sound broken into sixteen pieces.
//
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 GreasyCratez
//
// Signal flow: src/sh_engine.h (top). Loading and reading sound src/sh_sample.h, files src/sh_files.h, parameters and
// programs src/sh_params.h (written by tools/spec.py; never reorder). Parameter 0 is Output, which the MPC nudges on
// every load.
//
// Threads:
//   audio   plays; takes a loaded file from pending_ and gives the old one back through retired_; keeps the edit
//           knobs and the selected slice in step; alone tells the host that a value moved (at most eight a block,
//           none in the two seconds after a load)
//   worker  reads files, browses, writes the display's texts, writes the capture file
#include "sh_engine.h"
#include "sh_files.h"
#include "gc_preset_report.h"
#include "gc_banks.h"
#include "mpc_plugin.h"

#include <atomic>
#include <chrono>
#include <condition_variable>
#include <memory>
#include <mutex>
#include <thread>
#if defined(__linux__)
#include <sys/resource.h>
#include <sys/syscall.h>
#include <unistd.h>
#endif

using namespace sh;

namespace {

constexpr int kFactory = 7, kLines = 5, kRing = 1 << 18, kCaptureSeconds = 60;
const char* const kFactoryNames[kFactory] = { "Break Loop", "Vocal Chop", "Chord Stabs", "Pluck Riff", "Bell Line", "Bass Walk", "Glass Air" };
constexpr uint32_t kMagic = 0x31524853;      // "SHR1"

int64_t nowMs() { return std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now().time_since_epoch()).count(); }
inline int sliceParam(int slice, int field) { return kSlice0 + slice * kFields + field; }
inline int pick(float v, int n) { return std::min(n - 1, std::max(0, (int)(v + 0.5f))); }
}  // namespace

class Shardz : public mpc::Plugin {
    enum CaptureState { kIdle, kAsked, kRecording, kStopping };

public:
    static mpc::PluginInfo info()
    {
        mpc::PluginInfo i;
        i.name = "Shardz"; i.vendor = "GreasyCratez"; i.uniqueId = MPC_FOURCC('S', 'h', 'r', 'd'); i.version = 1010;
        i.isInstrument = true; i.numInputs = 0; i.numOutputs = 2; i.tailSamples = 441000;
        return i;
    }

    Shardz() : mpc::Plugin(info()), eng_(std::make_unique<Engine>())
    {
        std::vector<float> seed;
        for (int i = 0; i < kNumParams; ++i) {
            const ParamSpec& s = kParams[i];
            std::vector<std::string> ch;
            for (const char* a = s.choices; *a;) {
                const char* e = std::strchr(a, '|');
                ch.push_back(e ? std::string(a, e) : std::string(a));
                a = e ? e + 1 : a + std::strlen(a);
            }
            mpc::Param q = s.kind == kLog ? mpc::logParam(s.id, s.name, s.min, s.max, s.def, "", s.dec)
                         : s.kind == kInt ? mpc::intParam(s.id, s.name, (int)s.min, (int)s.max, (int)s.def)
                         : s.kind == kBool ? mpc::boolParam(s.id, s.name, s.def >= 0.5f)
                         : s.kind == kChoice ? mpc::choiceParam(s.id, s.name, ch, (int)s.def)
                                             : mpc::floatParam(s.id, s.name, s.min, s.max, s.def, "", s.dec);   // the unit is part of the value text
            q.automatable = s.automatable != 0;
            addParam(q);
            seed.push_back(s.def);
        }
        for (int k = 0; k < kNumPrograms; ++k) {
            std::vector<float> v(seed.begin(), seed.begin() + kSound);
            for (int j = 0; j < kProgramSizes[k]; ++j) v[(size_t)kPrograms[k][j].id] = kPrograms[k][j].value;
            addProgram(kProgramNames[k], v);
        }
#if defined(_WIN32)
        pluginDir_ = mpc::detail::computePluginFolder();
#else
        pluginDir_ = mpc::detail::computePluginFolder();     // not mpc::pluginFolder(): its static crashes at unload
#endif
        for (int k = 0; k < kFactory; ++k) {
            Audio a;
            if (loadWav(factoryPath(k), 0.0f, kMaxSeconds, a)) factory_[k].reset(makeSample(std::move(a)));
        }
        ring_.assign((size_t)kRing * 2, 0.0f);
        kernels();
        eng_->prepare(44100);
        shelf_.look(pluginDir_);                            // the Bank knob's names
        openFolder("", "");
        for (int j = p_brup; j < p_brup + 9; ++j) keyLast_[j - p_brup] = get(j);
        quietUntil_.store(nowMs() + 2000);
    }

    ~Shardz() override
    {
        stopWorker();
        delete pending_.exchange(nullptr);
        delete retired_.exchange(nullptr);
        delete user_;
        delete old_;
    }

    void startWorker() { if (!worker_.joinable()) worker_ = std::thread([this] { workerLoop(); }); }
    void stopWorker()
    {
        { std::lock_guard<std::mutex> lk(wakeMutex_); stop_.store(true); }
        wake_.notify_all();
        if (worker_.joinable()) worker_.join();
    }

    void prepare(double rate, int) override
    {
        wanted_.store(rate >= 16000 && rate <= 192000 ? (float)rate : 44100.0f);
        hard_.store(true);
        // the host's own thread: a moment for a saved file, so that a quick offline render is not silent
        for (int k = 0; k < 60 && worker_.joinable() && (!loaded_.load() || restored_.load()); ++k)
            std::this_thread::sleep_for(std::chrono::milliseconds(10));
    }
    void reset() override { soft_.store(true); }

    // ----- a program pick: the player's own file stays when Keep says so ----------------------------------------------
    void beforePick()
    {
        const int keys[6] = { p_sample, p_start, p_end, p_slices, p_slicing, p_sample_bpm };
        for (int k = 0; k < 6; ++k) kept_[k] = get(keys[k]);
    }
    void afterPick()
    {
        const int keys[6] = { p_sample, p_start, p_end, p_slices, p_slicing, p_sample_bpm };
        if ((int)(kept_[0] + 0.5f) == 0 && getInt(p_keep) == 0)
            for (int k = 0; k < 6; ++k) set(keys[k], kept_[k]);
    }
    bool presetReportSkips(int j) const { return j >= kSound; }

    void saveExtraState(std::vector<uint8_t>& out) override
    {
        auto put = [&](uint32_t v) { for (int i = 0; i < 4; ++i) out.push_back((uint8_t)(v >> (8 * i))); };
        std::lock_guard<std::mutex> lk(txt_);
        put(kMagic);
        put((uint32_t)userPath_.size());
        out.insert(out.end(), userPath_.begin(), userPath_.end());
    }
    void loadExtraState(const uint8_t* d, size_t size) override
    {
        quietUntil_.store(nowMs() + 2000);
        auto get32 = [](const uint8_t* p) { return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24); };
        if (size < 8 || get32(d) != kMagic) return;
        const uint32_t n = get32(d + 4);
        if (n > 4096 || n > size - 8) return;
        { std::lock_guard<std::mutex> lk(txt_); userPath_.assign((const char*)d + 8, n); }
        restored_.store(true);
    }

    bool formatValue(int j, float v, std::string& out) override
    {
        char b[48];
        auto text = [&](const std::string& s) { std::lock_guard<std::mutex> lk(txt_); out = s; return true; };
        if (j >= p_t_line1 && j < p_t_line1 + kLines) return text(lines_[j - p_t_line1]);
        if (j == p_t_path) return text(path_);
        if (j == p_t_status) return text(status_);
        if (j == p_t_sname) return text(sname_);
        if (j == p_t_sinfo) return text(sinfo_);
        if (j == p_bank) { out = shelf_.text((int)std::floor(v + 0.5f)); return true; }
        if (j >= p_w00) { out.clear(); return true; }
        const int n = (int)std::floor(v + 0.5f);
        if (j == p_sample_bpm) {
            if (n < 40) std::snprintf(b, sizeof b, "Auto %.0f", (double)fileBpm_.load()); else std::snprintf(b, sizeof b, "%d", n);
            out = b; return true;
        }
        if (j == p_transpose) { std::snprintf(b, sizeof b, n ? "%+d st" : "0 st", n); out = b; return true; }
        if (j == p_volume) { if (v <= -39.9f) out = "Off"; else { std::snprintf(b, sizeof b, "%.1f dB", (double)v); out = b; } return true; }
        int field = -1;
        if (j >= kSlice0 && j < kSound) field = (j - kSlice0) % kFields;
        else if (j >= p_edit && j < p_edit + kFields) field = j - p_edit;
        if (field == f_pitch) { std::snprintf(b, sizeof b, n ? "%+d st" : "0 st", n); out = b; return true; }
        if (field == f_cents) { std::snprintf(b, sizeof b, n ? "%+d ct" : "0 ct", n); out = b; return true; }
        if (field == f_pan) { if (std::abs(v) < 0.5f) out = "Centre"; else { std::snprintf(b, sizeof b, "%s %d", v < 0 ? "L" : "R", std::abs(n)); out = b; } return true; }
        const std::string u = kParams[j].unit;
        if (u.empty()) return false;
        if (u == "ms" && v >= 999.5f) { std::snprintf(b, sizeof b, "%.2f s", v * 0.001); out = b; return true; }
        out = param(j).display(v) + (u == "%" ? "" : " ") + u;
        return true;
    }

    void process(mpc::ProcessContext& ctx) override
    {
        if (ctx.numOutputs < 2 || ctx.numFrames < 1) return;
        const float rate = wanted_.load();
        const bool wipe = hard_.exchange(false) || rate != sr_;
        const bool load = soft_.exchange(false) || wipe;
        sr_ = rate;
        if (wipe) eng_->prepare(sr_);
        else if (load) eng_->reset();
        if (load) {                                 // a button left on in a saved project does nothing
            const int off[] = { p_audition, p_playorig, p_randomise, p_clearfx, p_capture };
            for (int p : off) if (get(p) > 0.5f) { set(p, 0); mark(p); }
            refresh_ = true;
        }
        const int n = ctx.numFrames;
        takeSample();
        buttons();
        editSync();
        controls();

        const mpc::Transport& t = ctx.transport;
        const double bpm = t.tempoValid && t.bpm > 20 && t.bpm < 999 ? t.bpm : 120.0;
        const bool playing = t.valid && t.playing && t.ppqValid && std::isfinite(t.ppqPos) && std::fabs(t.ppqPos) < 1e9;
        float* L = ctx.outputs[0];
        float* R = ctx.outputs[1];
        int done = 0, event = 0;
        while (done < n) {
            while (event < ctx.numMidiEvents && ctx.midi[event].sampleOffset <= done) midi(ctx.midi[event++]);
            int m = n - done;
            if (event < ctx.numMidiEvents) m = std::min(m, std::max(1, ctx.midi[event].sampleOffset - done));
            eng_->run(L + done, R + done, m, bpm, t.ppqPos + bpm / (60.0 * sr_) * done, playing);
            done += m;
        }
        while (event < ctx.numMidiEvents) midi(ctx.midi[event++]);
        capture(L, R, n);
        screen(n);
    }

private:
    // ============================================= audio thread ======================================================
    void midi(const mpc::MidiEvent& e)
    {
        if (e.isNoteOn()) eng_->noteOn(e.note(), e.velocity());
        else if (e.isNoteOff()) eng_->noteOff(e.note());
        else if (e.isAllNotesOff()) { eng_->allOff(); if (get(p_playorig) > 0.5f) { set(p_playorig, 0); mark(p_playorig); } }
        else if (e.isController() && e.controller() == 64) eng_->pedal(e.controllerValue() >= 64);
        else if (e.isPitchBend()) eng_->bend(2.0f * mpc::clamp(e.pitchBend() / 8191.0f, -1.0f, 1.0f));
    }
    void mark(int j) { if (!dirty_[j].exchange(true)) dirtyCount_.fetch_add(1); }
    void put(int j, float plain) { if (get(j) != plain) { set(j, plain); mark(j); } }

    void takeSample()
    {
        if (old_ && !eng_->uses(old_) && retired_.load() == nullptr) { retired_.store(old_); old_ = nullptr; }
        if (!old_ && pending_.load() != nullptr) {
            Sample* s = pending_.exchange(nullptr);
            if (s) { old_ = user_; user_ = s; }
        }
        const int src = pick(get(p_sample), kFactory + 1);
        const Sample* s = src == 0 ? user_ : factory_[src - 1].get();
        if (s && s->frames < 32) s = nullptr;
        eng_->setSample(s);
        fileBpm_.store(s ? (float)s->bpm : 120.0f);
    }

    void buttons()
    {
        if (get(p_audition) > 0.5f) { eng_->updateBounds(); eng_->audition(getInt(p_sel)); set(p_audition, 0); mark(p_audition); }
        if (get(p_randomise) > 0.5f) { randomise(false); set(p_randomise, 0); mark(p_randomise); }
        if (get(p_clearfx) > 0.5f) { randomise(true); set(p_clearfx, 0); mark(p_clearfx); }
        const bool orig = get(p_playorig) > 0.5f;
        if (orig != origWanted_) { origWanted_ = orig; eng_->playOriginal(orig); }
        else if (orig && !eng_->originalPlaying()) { set(p_playorig, 0); mark(p_playorig); origWanted_ = false; }
    }

    float uniform()
    {
        rng_ ^= rng_ << 13; rng_ ^= rng_ >> 17; rng_ ^= rng_ << 5;
        return (float)(rng_ >> 8) * (1.0f / 16777216.0f);
    }
    // random effects on every unlocked slice in use (or all of them back to none). Pitch is never touched.
    void randomise(bool clear)
    {
        const bool pan = getInt(p_rnd_pan), apan = getInt(p_rnd_apan), crush = getInt(p_rnd_crush), echo = getInt(p_rnd_echo),
                   verb = getInt(p_rnd_verb), eq = getInt(p_rnd_eq), rev = getInt(p_rnd_rev);
        for (int i = 0; i < getInt(p_slices); ++i) {
            if (getBool(sliceParam(i, f_lock))) continue;
            auto w = [&](int field, float v) { put(sliceParam(i, field), clear ? kParams[sliceParam(i, field)].def : std::floor(v + 0.5f)); };
            auto some = [&](float share, float lo, float hi) { const float r = uniform(), x = uniform(); return r < share ? lo + (hi - lo) * x : 0.0f; };
            if (clear || pan) w(f_pan, -60 + 120 * uniform());
            if (clear || apan) w(f_apan, some(0.4f, 30, 90));
            if (clear || crush) w(f_crush, some(0.3f, 15, 60));
            if (clear || echo) w(f_echo, some(0.4f, 20, 70));
            if (clear || verb) w(f_verb, some(0.45f, 15, 70));
            if (clear || eq) { w(f_eqlo, -6 + 12 * uniform()); w(f_eqmid, -6 + 12 * uniform()); w(f_eqhi, -6 + 12 * uniform()); }
            if (clear || rev) w(f_rev, uniform() < 0.25f ? 1.0f : 0.0f);
            if (clear) { w(f_filt, 0); w(f_fxon, 1); }
        }
    }

    // the edit knobs are a window on the selected slice
    void editSync()
    {
        const int sel = getInt(p_sel);
        const bool fresh = refresh_ || sel != lastSel_;
        refresh_ = false;
        lastSel_ = sel;
        for (int k = 0; k < kFields; ++k) {
            const int e = p_edit + k, s = sliceParam(sel, k);
            const float ev = getNormalised(e), sv = getNormalised(s);
            if (!fresh && ev != lastEdit_[k]) { if (ev != sv) { setNormalised(s, ev); mark(s); } lastEdit_[k] = ev; }
            else if (fresh || sv != lastEdit_[k]) { if (ev != sv) { setNormalised(e, sv); mark(e); } lastEdit_[k] = sv; }
        }
    }

    void controls()
    {
        Ctl& c = eng_->c;
        c.output = get(p_volume);
        c.start = get(p_start) * 0.01f; c.end = get(p_end) * 0.01f;
        c.slices = getInt(p_slices); c.slicing = getInt(p_slicing); c.keymode = getInt(p_keymode); c.select = getInt(p_select);
        c.playback = getInt(p_playback);
        c.attack = get(p_attack); c.release = get(p_release); c.sustain = get(p_sustain) * 0.01f; c.transpose = getInt(p_transpose);
        c.sync = getBool(p_sync); c.sampleBpm = get(p_sample_bpm);
        c.arp = getBool(p_arp); c.arpRate = getInt(p_arp_rate); c.arpDir = getInt(p_arp_dir);
        c.pulseDepth = get(p_pulse_depth) * 0.01f; c.pulseRate = getInt(p_pulse_rate); c.pulseFeel = getInt(p_pulse_feel);
        c.pulseSwing = get(p_pulse_swing) * 0.01f;
        c.echoTime = getInt(p_echo_time); c.echoFb = get(p_echo_fb) * 0.01f; c.echoTone = get(p_echo_tone) * 0.01f;
        c.echoLevel = get(p_echo_level) * 0.01f;
        c.verbSize = get(p_verb_size) * 0.01f; c.verbDamp = get(p_verb_damp) * 0.01f; c.verbLevel = get(p_verb_level) * 0.01f;
        for (int i = 0; i < kSlices; ++i) {
            SliceCtl& s = c.s[i];
            auto v = [&](int f) { return get(sliceParam(i, f)); };
            s.vol = v(f_vol); s.pan = v(f_pan); s.apan = v(f_apan); s.crush = v(f_crush); s.echo = v(f_echo); s.verb = v(f_verb);
            s.eqlo = v(f_eqlo); s.eqmid = v(f_eqmid); s.eqhi = v(f_eqhi); s.nstart = v(f_nstart); s.nend = v(f_nend);
            s.pitch = (int)std::lround(v(f_pitch)); s.cents = (int)std::lround(v(f_cents)); s.filt = (int)std::lround(v(f_filt));
            s.rev = v(f_rev) > 0.5f; s.fxon = v(f_fxon) > 0.5f; s.mute = v(f_mute) > 0.5f; s.solo = v(f_solo) > 0.5f;
        }
    }

    void capture(const float* L, const float* R, int n)
    {
        const bool on = get(p_capture) > 0.5f;
        if (captureRefused_.exchange(false)) { put(p_capture, 0); capOn_ = false; return; }
        int state = capState_.load();
        if (on && !capOn_) {
            if (state == kIdle) { capFrames_ = 0; capState_.store(kAsked); state = kAsked; }
            else { put(p_capture, 0); return; }
        }
        capOn_ = on;
        const bool end = captureEnd_.exchange(false);
        if (state == kRecording) {
            const uint32_t head = head_.load(std::memory_order_relaxed), tail = tail_.load(std::memory_order_acquire);
            const int limit = (int)(sr_ * kCaptureSeconds);
            const int take = std::min(std::min(n, limit - capFrames_), kRing - (int)(head - tail));
            for (int i = 0; i < take; ++i) {
                const size_t at = (size_t)((head + (uint32_t)i) & (kRing - 1)) * 2;
                ring_[at] = L[i]; ring_[at + 1] = R[i];
            }
            head_.store(head + (uint32_t)std::max(0, take), std::memory_order_release);
            capFrames_ += std::max(0, take);
            if (capFrames_ >= limit || !on || end) { capState_.store(kStopping); put(p_capture, 0); capOn_ = false; }
        } else if (state == kAsked && (!on || end)) { capState_.store(kStopping); put(p_capture, 0); capOn_ = false; }
    }

    // which of a slice's effects are on: the four dots over it
    int dots(int i)
    {
        if (!getBool(sliceParam(i, f_fxon))) return 0;
        auto on = [&](int f) { return get(sliceParam(i, f)) > 0.5f; };
        return (on(f_crush) ? 1 : 0) | (on(f_echo) ? 2 : 0) | (on(f_verb) ? 4 : 0) |
               (on(f_apan) || std::fabs(get(sliceParam(i, f_pan))) > 0.5f ? 8 : 0);
    }

    // the waveform (64 columns: height + 16 * what it belongs to), then the reports
    void screen(int n)
    {
        if ((tick_ -= n) <= 0) {
            tick_ = (int)(sr_ / 20);
            eng_->updateBounds();
            const Sample* s = eng_->sample();
            const float head = eng_->playPos();
            const int sel = getInt(p_sel), headCol = head < 0 ? -1 : std::min(kCols - 1, (int)(head * kCols));
            int prev = -1, mark = 0;                        // the slice of the column before; a mark covers two columns
            for (int k = 0; k < kCols; ++k) {
                int v = 0;
                if (!(k & 1)) mark = 0;
                if (s) {
                    float peak = 0;
                    for (int i = k * (kPeaks / kCols); i < (k + 1) * (kPeaks / kCols); ++i) peak = std::max(peak, s->peaks[i]);
                    const double at = (k + 0.5) / kCols * s->frames;
                    int state = 0;
                    for (int i = 0; i < eng_->count(); ++i)
                        if (at >= eng_->edgeA(i) && at < eng_->edgeZ(i)) {
                            state = getBool(sliceParam(i, f_mute)) ? 0 : i == sel ? 3 : 1 + (i & 1);
                            if (i != prev) mark = 1 + i * 16 + dots(i);
                            prev = i;
                            break;
                        }
                    if (k == headCol) state = 4;
                    v = state * 16 + std::min(15, (int)(peak * 15.0f + 0.5f));
                }
                put(p_w00 + k, (float)v);
                if (k & 1) put(p_m00 + k / 2, (float)mark);
            }
        }
        if (nowMs() < quietUntil_.load(std::memory_order_relaxed)) return;    // wall clock, as the preset report does
        int sent = 0;
        for (int i = 0; dirtyCount_.load() > 0 && sent < 8 && i < kNumParams; ++i) {
            const int j = reportNext_;
            reportNext_ = (reportNext_ + 1) % kNumParams;
            if (!dirty_[j].exchange(false)) continue;
            dirtyCount_.fetch_sub(1);
            notifyHostParameterChanged(j);
            ++sent;
        }
    }

    // ============================================= worker thread =====================================================
    std::string factoryPath(int k) const { return pluginDir_ + "/Content/Samples/" + kFactoryNames[k] + " 120bpm.wav"; }

    void workerLoop()
    {
#if defined(__linux__)
        setpriority(PRIO_PROCESS, (id_t)syscall(SYS_gettid), 10);
#endif
        workerRound();
        std::unique_lock<std::mutex> lk(wakeMutex_);
        while (!stop_.load()) {
            wake_.wait_for(lk, std::chrono::milliseconds(25), [this] { return stop_.load(); });
            if (stop_.load()) break;
            lk.unlock();
            workerRound();
            lk.lock();
        }
        if (file_) { capState_.store(kStopping); captureTick(); }
    }
    void workerRound()
    {
        delete retired_.exchange(nullptr);
        if (restored_.load()) {
            for (int j = 0; j < 9; ++j) keyLast_[j] = get(p_brup + j);
            std::string path;
            { std::lock_guard<std::mutex> lk(txt_); path = userPath_; }
            loadUser(path);
            bankPath_ = "?";                                 // (the Bank knob's number again, from the path)
            restored_.store(false);
        }
        browserTick();
        banksTick();
        describe();
        captureTick();
        loaded_.store(true);
    }

    void say(int j, std::string& slot, const std::string& s)      // the page re-reads a text when its parameter changes
    {
        { std::lock_guard<std::mutex> lk(txt_); if (slot == s) return; slot = s; }
        set(j, get(j) > 0.5f ? 0.0f : 1.0f);
        mark(j);
    }
    void sayStatus(const std::string& s) { say(p_t_status, status_, s); }

    void publish(Sample* s)
    {
        delete pending_.exchange(s);         // one the audio thread never took
    }
    // read the player's file; an empty Sample stands for "no sound"
    bool loadUser(const std::string& path)
    {
        userInfo_.clear();
        userName_.clear();
        if (path.empty()) { publish(new Sample()); return false; }
        userName_ = stem(path);
        std::string found = relocate(path, pluginDir_);
        if (found.empty()) { shelf_.look(pluginDir_); found = shelf_.path(shelf_.find(path)); }   // the plugin was moved
        Audio a;
        if (found.empty()) userInfo_ = "Missing: " + fitText(baseName(path), 30);
        else if (!loadWav(found, 0.0f, kMaxSeconds, a)) userInfo_ = "Refused: " + fitText(baseName(path), 30);
        else {
            Sample* s = makeSample(std::move(a));
            char b[96];
            std::snprintf(b, sizeof b, "%.1f s, %.0f bpm, %s%s", s->frames / s->rate, s->bpm, s->stereo ? "stereo" : "mono",
                          s->fileSeconds > kMaxSeconds + 0.05 ? ", first 30 s" : "");
            userInfo_ = b;
            userFile_ = found;
            publish(s);
            sayStatus("Loaded " + fitText(userName_, 28));
            return true;
        }
        publish(new Sample());
        sayStatus(userInfo_);
        return false;
    }
    void describe()
    {
        const int src = pick(get(p_sample), kFactory + 1);
        std::string name, info;
        if (src > 0) {
            name = kFactoryNames[src - 1];
            info = factory_[src - 1] ? "Built in, 4.0 s, 120 bpm" : "Missing: " + name + " 120bpm.wav";
        } else {
            name = userName_.empty() ? "No file yet" : fitText(userName_, 28);
            info = userName_.empty() ? "Pick a WAV on the FILE page" : userInfo_;
        }
        say(p_t_sname, sname_, name);
        say(p_t_sinfo, sinfo_, info);
        if (src != lastSrc_) { if (lastSrc_ >= 0) captureEnd_.store(true); lastSrc_ = src; }
    }

    // ----- browser: five lines around the cursor, any of them can be touched -----------------------------------------
    bool pressed(int j)
    {
        const float v = get(j);
        if (std::fabs(v - keyLast_[j - p_brup]) <= 0.25f) return false;
        keyLast_[j - p_brup] = v;
        return nowMs() >= quietUntil_.load();
    }
    std::vector<BrowseEntry> places()
    {
        std::vector<BrowseEntry> out = listPlaces(pluginDir_);
        return out;
    }
    void openFolder(const std::string& dir, const std::string& select)
    {
        brDir_ = dir;
        int other = 0;
        list_ = dir.empty() ? places() : listFolder(dir, false, &other);
        if (other > 0) sayStatus(std::to_string(other) + " AIFF/MP3/FLAC here: WAV only");
        cursor_ = 0;
        for (size_t i = 0; i < list_.size(); ++i) if (list_[i].path == select) cursor_ = (int)i;
        browserText();
    }
    void browserText()
    {
        const int n = (int)list_.size();
        for (int k = 0; k < kLines; ++k) {
            const int i = cursor_ + k - kLines / 2;
            std::string s;
            if (i >= 0 && i < n) s = list_[(size_t)i].dir ? "[" + fitText(list_[(size_t)i].name, 30) + "]" : fitText(list_[(size_t)i].name, 32);
            if (n == 0 && k == kLines / 2) s = brDir_.empty() ? "(no drives found)" : "(no folders or WAV files)";
            say(p_t_line1 + k, lines_[k], s);
        }
        say(p_t_path, path_, (brDir_.empty() ? std::string("Drives and places") : fitText(brDir_, 36)) + "   " +
                                 std::to_string(n > 0 ? cursor_ + 1 : 0) + "/" + std::to_string(n));
    }
    void loadCursor()
    {
        if (cursor_ < 0 || cursor_ >= (int)list_.size()) return;
        const BrowseEntry e = list_[(size_t)cursor_];
        if (e.dir) { openFolder(e.path, ""); return; }
        for (int k = 0; k < kFactory; ++k)
            if (e.path == factoryPath(k)) { captureEnd_.store(true); set(p_sample, (float)(k + 1)); mark(p_sample); sayStatus(std::string("Loaded ") + kFactoryNames[k]); return; }
        loadFile(e.path);
    }
    void loadFile(const std::string& path)                  // a file of yours becomes "My File"
    {
        captureEnd_.store(true);
        std::string before;
        { std::lock_guard<std::mutex> lk(txt_); before = userPath_; }
        // a file that cannot be read leaves the sound that was there
        Audio probe;
        if (!loadWav(path, 0.0f, 0.1f, probe)) { sayStatus("Refused: " + fitText(baseName(path), 30)); return; }
        { std::lock_guard<std::mutex> lk(txt_); userPath_ = path; }
        if (loadUser(path)) { set(p_sample, 0); mark(p_sample); }
        else { std::lock_guard<std::mutex> lk(txt_); userPath_ = before; }
    }
    void browserTick()
    {
        const int n = (int)list_.size();
        if (pressed(p_brup) && cursor_ > 0) { --cursor_; browserText(); }
        if (pressed(p_brdown) && cursor_ < n - 1) { ++cursor_; browserText(); }
        if (pressed(p_brback) && !brDir_.empty()) {
            const std::string from = brDir_;
            bool place = false;
            for (const BrowseEntry& pl : places()) place = place || pl.path == from;
            const size_t k = from.find_last_of('/');
            openFolder(place || k == std::string::npos || k == 0 ? std::string() : from.substr(0, k), from);
        }
        for (int k = 0; k < kLines; ++k)
            if (pressed(p_pick1 + k)) {
                const int i = cursor_ + k - kLines / 2;
                if (i < 0 || i >= (int)list_.size()) continue;
                if (i != cursor_) { cursor_ = i; browserText(); }
                else if (list_[(size_t)i].dir) openFolder(list_[(size_t)i].path, "");
                break;
            }
        if (pressed(p_brload) && get(p_brload) > 0.5f) loadCursor();
        if (get(p_brload) > 0.5f) { set(p_brload, 0); keyLast_[p_brload - p_brup] = 0; mark(p_brload); }
        if (get(p_clearfile) > 0.5f) {
            set(p_clearfile, 0); mark(p_clearfile);
            if (nowMs() >= quietUntil_.load()) {
                captureEnd_.store(true);
                { std::lock_guard<std::mutex> lk(txt_); userPath_.clear(); }
                loadUser("");
                set(p_sample, 1); mark(p_sample);
                sayStatus("File cleared");
            }
        }
    }

    // ----- the Bank knob: a file of the plugin's Banks folder; it follows what is loaded in another way ----------------
    void banksTick()
    {
        const int n = bankKnob_.turned(pick(get(p_bank), 100), nowMs() < quietUntil_.load());
        if (n == 0 && shelf_.look(pluginDir_)) mark(p_bank);        // back at None: look for new files
        if (n > 0 && !shelf_.path(n).empty()) loadFile(shelf_.path(n));
        if (!bankKnob_.idle()) return;
        std::string used;
        if (pick(get(p_sample), kFactory + 1) == 0) { std::lock_guard<std::mutex> lk(txt_); used = userPath_; }
        if (used == bankPath_) return;
        bankPath_ = used;
        const int place = shelf_.find(used);
        if (pick(get(p_bank), 100) != place) set(p_bank, (float)place);
        bankKnob_.set(place);
        mark(p_bank);
    }

    // ----- capture ---------------------------------------------------------------------------------------------------
    void captureTick()
    {
        const int state = capState_.load();
        if (state == kAsked) {
            const int src = pick(get(p_sample), kFactory + 1);
            const std::string drive = driveOfFile(src == 0 ? userFile_ : std::string(), pluginDir_);
            tail_.store(head_.load());
            written_ = 0;
            failed_ = false;
            file_ = drive.empty() ? nullptr : openNewCapture(drive + "/Shardz Captures", capPath_);
            capRate_ = (uint32_t)(wanted_.load() + 0.5f);
            if (file_ && !wavHeader(file_, capRate_, 0)) { std::fclose(file_); std::remove(capPath_.c_str()); file_ = nullptr; }
            if (!file_) {
                sayStatus("Cannot write on this drive: not recording");
                captureRefused_.store(true);
                capState_.store(kIdle);
                return;
            }
            sayStatus("Recording (60 s at most)");
            int expected = kAsked;
            capState_.compare_exchange_strong(expected, kRecording);   // it may have been stopped meanwhile
            return;
        }
        if (state == kIdle) return;
        if (file_) {
            const uint32_t head = head_.load(std::memory_order_acquire);
            uint32_t tail = tail_.load(std::memory_order_relaxed);
            int16_t buf[1024];
            while (tail != head && !failed_) {
                const uint32_t n = std::min<uint32_t>(512, head - tail);
                for (uint32_t i = 0; i < n; ++i) {
                    const size_t at = (size_t)((tail + i) & (kRing - 1)) * 2;
                    for (int c = 0; c < 2; ++c) buf[2 * i + c] = (int16_t)std::lrintf(std::max(-1.0f, std::min(1.0f, ring_[at + c])) * 32767.0f);
                }
                if (std::fwrite(buf, 4, n, file_) != n) failed_ = true;
                else written_ += n;
                tail += n;
                tail_.store(tail, std::memory_order_release);
            }
        }
        if (failed_ && state == kRecording) captureEnd_.store(true);
        if (state == kStopping) {
            if (file_) {
                const bool ok = wavHeader(file_, capRate_, written_) && !failed_;
                const bool closed = std::fclose(file_) == 0;
                file_ = nullptr;
                if (written_ == 0) { std::remove(capPath_.c_str()); sayStatus("Nothing recorded"); }
                else if (ok && closed) sayStatus("Saved " + baseName(capPath_) + " in " + fitText(dirOf(capPath_), 30));
                else sayStatus("Drive full or gone: capture cut short");
            }
            capState_.store(kIdle);
        }
    }

    // ----------------------------------------------------------------------------------------------------------------
    std::unique_ptr<Engine> eng_;
    std::string pluginDir_;
    std::unique_ptr<Sample> factory_[kFactory];
    Sample* user_ = nullptr;          // audio thread
    Sample* old_ = nullptr;           // audio thread: waiting for its last voice
    std::atomic<Sample*> pending_{nullptr}, retired_{nullptr};
    std::atomic<bool> hard_{true}, soft_{true}, stop_{false}, loaded_{false}, restored_{false}, captureEnd_{false}, captureRefused_{false};
    std::atomic<float> wanted_{44100}, fileBpm_{120};
    std::atomic<int64_t> quietUntil_{0};
    std::atomic<int> dirtyCount_{0}, capState_{kIdle};
    std::atomic<uint32_t> head_{0}, tail_{0};
    std::atomic<bool> dirty_[kNumParams] = {};
    std::vector<float> ring_;
    float sr_ = 0, lastEdit_[kFields] = {}, kept_[6] = {}, keyLast_[9] = {};
    int lastSel_ = 0, tick_ = 0, reportNext_ = 0, capFrames_ = 0;
    bool refresh_ = true, origWanted_ = false, capOn_ = false;
    uint32_t rng_ = 0x9E3779B9u;
    // worker
    std::thread worker_;
    std::mutex wakeMutex_, txt_;
    std::condition_variable wake_;
    std::vector<BrowseEntry> list_;
    std::string brDir_, userName_, userInfo_, userFile_, capPath_;
    gcbanks::Shelf shelf_{ gcbanks::wav };
    gcbanks::Knob bankKnob_;
    std::string bankPath_;
    std::FILE* file_ = nullptr;
    uint32_t written_ = 0, capRate_ = 44100;
    bool failed_ = false;
    int cursor_ = 0, lastSrc_ = -1;
    // texts, under txt_
    std::string userPath_, sname_, sinfo_, status_, path_, lines_[kLines];
};

namespace {
[[maybe_unused]] VstIntPtr shardzDispatcher(AEffect* e, VstInt32 opcode, VstInt32 index, VstIntPtr value, void* ptr, float opt)
{
    Shardz* p = e != nullptr && e->object != nullptr ? static_cast<Shardz*>(static_cast<mpc::Plugin*>(e->object)) : nullptr;
    if (p != nullptr && opcode == effClose) p->stopWorker();
    const bool program = p != nullptr && opcode == effSetProgram;
    if (program) p->beforePick();
    const VstIntPtr r = gc::PresetReporting<Shardz>::dispatcher(e, opcode, index, value, ptr, opt);
    if (program) p->afterPick();
    return r;
}
}  // namespace

extern "C" MPC_EXPORT AEffect* VSTPluginMain(audioMasterCallback host)
{
    AEffect* e = gc::PresetReporting<Shardz>::create(host);
    if (e == nullptr) return nullptr;
    e->dispatcher = &shardzDispatcher;
    if (e->object != nullptr) static_cast<Shardz*>(static_cast<mpc::Plugin*>(e->object))->startWorker();
    return e;
}
#if defined(__APPLE__)
extern "C" MPC_EXPORT AEffect* main_macho(audioMasterCallback host) { return VSTPluginMain(host); }
#endif
