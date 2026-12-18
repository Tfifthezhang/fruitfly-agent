# Estimate text, images and audio

[Up: Measurement](../../README.md)

[estimator.py](estimator.py) implements `chars_div_4` and `heuristic_cjk`. It
estimates CJK text separately and charges a fixed image allowance for user and
tool-result images. Timed media carry `audio-estimate` or `video-estimate` uncertainty. It is not a tokenizer and does not decode images or opaque
continuation. The shared measurement service adds framing, schemas, calibration
and uncertainty margins.

Catalog installs this shared service automatically. It has no independent H
component or editable Improvement fields. An embedding can inject a different
meter through the Core contract. See the [measurement checks](../../README.md).

Structured audio uses 30 tokens per started second. Video reserves one image
per started second plus audio unless marked silent. These estimates describe
context occupancy only. Legacy WAV clips reserve 1800 tokens for up to 60
seconds. Select a bounded interval when a structured duration is unavailable.
