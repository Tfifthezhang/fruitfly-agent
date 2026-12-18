# Inspect files and retained originals

[Up: Tools](../README.md) · [Network acquisition](../web/README.md#acquire-source-images) · [Storage](../../../run/storage/README.md#read-retained-media-through-scoped-references)

Use the same read tool for a local or SSH path and a session-scoped media path.
Paths in the following examples are placeholders. The optional media extra
provides Pillow for image regions and PyAV for timed media.
Install it with `python -m pip install 'fruitfly-agent[media]'` in an installed
environment, or `.venv/bin/python -m pip install -e '.[media]'` in a checkout.
Installation can access the network. Ordinary text, original file retention,
standard PCM WAV selection and existing small-image reads need no extra package.

| Tool call | Result |
|---|---|
| `read(path="record.bin", view="metadata")` | Size and MIME hint from up to 4096 prefix bytes. No import or decoding. |
| `read(path="record.bin", view="resource")` | Retain the full original in host Session storage. Returns resource_id and read_path. |
| `write(path="copy.bin", resource_id=returned_id)` | Save the original unchanged. The destination suffix never converts it. |
| `read(path="image.png", region=[10,20,200,150])` | Preview an in-bounds rectangle in orientation-corrected pixels, given x, y, width and height. |
| Binary documents | Use `view=metadata` or `view=resource`. Page extraction is unsupported. |
| `read(path="demo.mp4", start=1.6, end=2.4, fps=5)` | Four requested positions. Text reports actual frame times, coalesced targets and missing samples. Vision models also receive images. |
| `read(path="commentary.wav", start=1, end=2)` | Return the selected WAV clip for audio-capable Chat models, otherwise report sample counts. |

For transcription, provide the path in chat and ask for successive timed reads.
For example, `read(path="interview.m4a", start=0, end=60)` selects the first
minute. Continue at 60 seconds if the recording is longer. A path-only read can send an entire MP4 recording to a
compatible Chat endpoint. The Session retains the original under a scoped
reference. WAV-only endpoints receive a bounded audio clip. Use
`view="native"` for native content or `view="preview"` to request samples. Audio-only compressed streams require PyAV and yield mono
16-bit WAV at the source rate. Standard PCM WAV retains its original format.
The decoded clip must fit 32 MiB. A video-capable Chat endpoint can receive a bounded MP4 interval with
timestamped pictures and a mono AAC soundtrack when present. Explicit
`fps` requests frame previews. Image and audio endpoints can receive frames
and a matched WAV preview. Inspect the observation for omissions.
See [Chat audio capabilities](../../../providers/PROVIDER_GUIDE.md#send-audio-from-file-reads).

Small PCM clips can remain inline. Run stores timed tool attachments over 1 MiB by reference. A model request can send it to the configured
service, including on replay. Use `view="metadata"` to inspect a file without
sending a clip. The tool does no speech recognition itself.

Choose one selector group per read. Keep line and character pagination separate.
Timed windows use seconds in [start, end) and span at most 60 seconds. Set fps
only for visual tracks. The ceiling is eight requested frames per call.
A request without fps uses the configured sample count. Multiple requests can
map to one frame. Frame time is relative to the container start. A timestamp is
evidence of sampling only. Verify continuous motion or an audible event separately.

[Detection](detection.py) identifies common containers by prefix. It cannot
establish format validity, source or meaning. [Previews](previews.py) use the
selected file object, fixed decoder formats and bounded JPEG output. Supported
timed containers include MP4, Matroska, GIF, WAV, FLAC, Ogg and MP3 where the
decoder supports their streams. Arbitrary binary can be retained without a
decoder. An implicit unknown binary read fails. A missing optional dependency
leaves metadata and original transfer available.

[Source access](sources.py) respects execution environment permissions.
Retaining an SSH file transfers it to the host and requests confirmation under
the standard policy. A Skill or other read-only mount does not grant original
export. A stream-capable host supplies grants and verifies content on export and
recovery. Use explicit retention for reproducible observations of mutable files.
A prefix lookup cannot attest integrity. Preview decoding and filesystem calls
are synchronous. Decoder limits bound samples and output, without hard OS
isolation. Use an isolated runtime for untrusted sources. Never rely on a file
extension or a successful process exit as proof of content or project acceptance.

Run the following offline checks from the checkout.

```bash
.venv/bin/python -m unittest tests.workflows.test_resource_streams tests.lab.test_web_media tests.lab.test_parameter_candidates
```

With the optional decoders installed, also run
`.venv/bin/python -m unittest tests.integration.media_readers`.
