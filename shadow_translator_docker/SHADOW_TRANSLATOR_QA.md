# Shadow Translator verification

17 December 2026 · macOS Apple Silicon · Working tree based on 9779d54

**113 automated checks passed. Full Docker verification is blocked.**

| Check | Result |
| --- | --- |
| Desktop pytest | 89 passed using Qt offscreen |
| Worker pytest | 24 passed on the host |
| Compose validation | Base, GPU and selected worker configurations passed |
| Full input | 621.106 seconds of video and audio |
| Fresh desktop run | Whisper base with Chinese selected, then offline NLLB to Khmer. All 111 cues contained Khmer script, with no overlaps. Chinese, Khmer and bilingual SRT files each parsed back to 111 entries. |
| Worker transcription rerun | The worker code on macOS produced the same 111 Chinese texts and end times after the timing fix. |
| Existing Docker review | The desktop editor loaded and returned all 115 cues unchanged after the speaker fix. Worker code exported all 115 to each of three SRT variants and generated 115 ASS dialogue lines. |
| Previous MP4 from 16 December | Decoded 15,525 H.264 frames and 14,558 AAC audio frames. Timestamps were monotonic, audio was non-silent and no frames were marked corrupt. This check does not establish lip sync or translation quality. |

## Fixes verified

The desktop now accepts the worker's optional speaker field. Text edits and retranslation retain the speaker assignment. Legacy files without the field remain readable.

For fresh Whisper segments, the pipeline ignores a trailing zero-duration token when it extends the caption at least three seconds past the last timed word. The previous export's first cue ran from 116.110 to 236.870 seconds. Replaying its word timestamps gave a corrected end of 117.890 seconds. Existing reviews and videos were left unchanged.

## Remaining checks

The new NLLB translation triggered the length warning for 21 cues. Review cues 6, 13, 16, 17, 21, 34, 39, 41, 43, 47, 51, 64, 66, 78, 83, 85, 86, 89, 90, 106 and 110. Length alone does not establish a translation error.

Docker socket access and Buildx activity-file writes were denied in the test session. A new container build, Qwen inference, Khmer voice synthesis, font rendering and a new MP4 export through the live desktop remain unverified. The earlier host font test failed. Existing video and review files were read only. Fresh test exports went to a temporary directory.
