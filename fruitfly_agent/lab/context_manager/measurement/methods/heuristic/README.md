# Estimate text and images

[Up: Measurement](../../README.md)

[estimator.py](estimator.py) implements `chars_div_4` and `heuristic_cjk`. It
estimates CJK text separately and charges a fixed image allowance for user and
tool-result images. It is not a tokenizer and does not decode images or opaque
continuation. The shared measurement service adds framing, schemas, calibration
and uncertainty margins.

Catalog installs this shared service automatically. It has no independent H
component or editable Improvement fields. An embedding can inject a different
meter through the Core contract. See the [measurement checks](../../README.md).
