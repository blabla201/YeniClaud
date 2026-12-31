import collections
import time

import nasdaq_swing_bot as b


def mod():
    t = time.time()
    h = b.haberleri_tara()
    c = {s: b.haber_sinifi(l) for s, l in h.items()}
    print("DENE sure", round(time.time() - t, 1), dict(collections.Counter(x[0] for x in c.values())))
    for sinif in ("ozel-iyi", "ozel-kotu", "ozel-diger", "liste"):
        for s in [s for s in sorted(c) if c[s][0] == sinif][:7]:
            print("DENE", sinif, s, "|", c[s][1][:110])
