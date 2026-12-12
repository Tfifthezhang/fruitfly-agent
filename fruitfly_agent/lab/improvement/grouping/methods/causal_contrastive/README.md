# Group failures across domains

[Up: Grouping](../../README.md) · [Example](../../../../../../examples/experiments/grouping/grouping.example.yaml)

`causal_contrastive` is the default. The [installed settings](defaults.yaml)
use offline profiling. [Features](features.py) combine execution diagnostics
with eligible observations. The reward threshold distinguishes near misses
from lower-scoring failures. The [profiler](profiler.py) can also classify one
execution at a time through the grouping model, with possible network costs.

[Selection](algorithm.py) groups failures with related signals while penalizing
similar task descriptions. It prefers passing anchors. When passes are scarce,
a higher-scoring near miss can serve as a reference. Its outcome remains a
failure. The [shared controls](../../README.md#stage-execution-and-context-handoff)
apply to both kinds of reference.

Grant `parameters.settings.similarity_weight` to vary the similarity penalty.
Run `tests.lab.test_causal_contrastive_grouping` and `tests.lab.test_grouping_integrity`
offline.
