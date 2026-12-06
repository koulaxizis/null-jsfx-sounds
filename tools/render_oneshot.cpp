// Renders one MIDI note of a NULL JSFX instrument with ysfx and writes the stereo output as raw
// little-endian float64 frames to stdout. Used by curate.py for sets made with our own plugins.
//   render_oneshot <plugin.jsfx> <note> <velocity> <seconds> [slider=value ...]
// Sliders are numbered from 1, as in the JSFX. The sample rate is 44100 Hz.
#include "ysfx.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>

int main(int argc, char **argv)
{
    if (argc < 5) { fprintf(stderr, "usage: render_oneshot plugin note velocity seconds [n=v ...]\n"); return 2; }
    const double sr = 44100;
    ysfx_config_t *cfg = ysfx_config_new();
    ysfx_guess_file_roots(cfg, argv[1]);
    ysfx_register_builtin_audio_formats(cfg);
    ysfx_t *fx = ysfx_new(cfg);
    ysfx_config_free(cfg);
    if (!ysfx_load_file(fx, argv[1], 0) || !ysfx_compile(fx, ysfx_compile_no_gfx)) { fprintf(stderr, "cannot compile %s\n", argv[1]); return 1; }
    ysfx_set_sample_rate(fx, sr);
    ysfx_set_block_size(fx, 256);
    ysfx_init(fx);
    for (int i = 5; i < argc; ++i) {
        int n = atoi(argv[i]);
        const char *eq = strchr(argv[i], '=');
        if (!eq || n < 1) { fprintf(stderr, "bad slider %s\n", argv[i]); return 2; }
        ysfx_slider_set_value(fx, (uint32_t)(n - 1), atof(eq + 1));
    }
    const int note = atoi(argv[2]), vel = atoi(argv[3]);
    const long total = (long)(atof(argv[4]) * sr);
    std::vector<double> l(256), r(256), z(256, 0.0);
    const double *ins[2] = {z.data(), z.data()};
    double *outs[2] = {l.data(), r.data()};
    std::vector<double> out;
    for (long pos = 0; pos < total; pos += 256) {
        if (pos == 0) {
            uint8_t on[3] = {0x99, (uint8_t)note, (uint8_t)vel};
            ysfx_midi_event_t ev{0, 0, 3, on};
            ysfx_send_midi(fx, &ev);
        }
        ysfx_process_double(fx, ins, outs, 2, 2, 256);
        for (int i = 0; i < 256 && pos + i < total; ++i) { out.push_back(l[i]); out.push_back(r[i]); }
    }
    fwrite(out.data(), sizeof(double), out.size(), stdout);
    ysfx_free(fx);
    return 0;
}
