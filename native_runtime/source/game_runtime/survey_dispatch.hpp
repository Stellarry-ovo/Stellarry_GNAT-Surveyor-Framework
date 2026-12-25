#pragma once

// One owner, one frame at a time. Never parallelise native generation.
class SurveyDispatch {
    bool deferred_lookup = false;
    bool active = false;

public:
    template<class Release, class Loading, class Reload, class Surface,
             class Generate, class Lookup, class Clock>
    void frame(Release release, Loading loading, Reload reload, Surface surface,
               Generate generate, Lookup lookup, Clock now) {
        if (active) return;
        active = true;
        struct Reset {
            bool& flag;
            ~Reset() { flag = false; }
        } reset{active};
        if (release() || loading() || reload() || surface()) {
            deferred_lookup = false;
            return;
        }
        // After a slow frame, service one waiting lookup before allowing
        // another expensive job. No accumulating credit or catch-up burst.
        const bool checked = deferred_lookup;
        if (checked) {
            deferred_lookup = false;
            if (lookup()) return;
        }
        const auto start = now();
        if (generate() && now() - start >= 8.0) {
            deferred_lookup = true;
            return;
        }
        if (!checked) lookup();
    }
};
