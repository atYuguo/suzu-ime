#include "sync/remote/probe.h"

#include "sync/remote/transfer.h"

namespace suzu::input::sync::remote {

Probe probe(Store & store, const std::string &, const std::function<bool()> & cancelled) {
    Probe p;
    std::vector<Entry> entries;
    if (cancelled && cancelled()) p.failure = {Error::Cancelled, "cancelled", 0};
    else {
        p.failure = store.list(&entries);
        if (cancelled && cancelled()) p.failure = {Error::Cancelled, "cancelled", 0};
        if (p.ok()) p.spaces = spaces_in(entries);
    }
    return p;
}

}  // namespace suzu::input::sync::remote
