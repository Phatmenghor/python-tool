# Shadow Translator · Full QA

17 December 2026 · Apple Silicon macOS · Phnom Penh local time

## Evening desktop verification

The previous QA run stopped mid-render. I moved 48 old project logs and video artifacts to [the archive](output/archive-1217-evening/). The original WebM, reviews, models, voice cache and Downloads exports were preserved.

### Real Mac interface

- Opened the desktop from Finder. The regular startup window displayed Qwen Auto and qwen3:8b. I used a separate review folder for each test.
- Clicked Preview MP4, Play, Pause and dragged the seek bar. Verified the revised Khmer caption over the source's existing Spanish subtitles at 05:29.728.
- Clicked Start Translation, Logs, View, Pause, Resume and Cancel File. The monitor held at 06:39 and resumed to 07:20. The full input produced 112 speech cues. I cancelled after 12 translations because the early Qwen translations changed meanings. The [checkpoint](output/review-2aj7304c/Mr-Dongguo-1955.webm.shadow.working.json) remains separate from the reviewed export. This fresh run failed the language quality check.
- Logs showed zero while the monitor displayed 2/112. The desktop now logs each distinct cue while throttling high-frequency media updates. The old image was still emitting fixed percentages. Compose now mounts this repository's worker code read-only. The inference timeout is configurable and defaults to 360 seconds in Compose. Fixing slow inference has not been established.
- After reopening the app, I clicked Export MP4 with the corrected 111-cue translation and cached offline Khmer narration. The monitor showed the cached steps separately. The new log recorded 1/111, 2/111, 3/111 and 4/111 individually. Stage progress was 3.6% at 4/111. Overall progress was estimated during rendering.
- I limited captions 12, 27, 30 and 102 to three seconds in the QA copy to avoid lingering over long speech gaps. These are editorial estimates. I restored the reference to the wolf in cue 19. Cue 77 still has an ambiguous source phrase. Native-speaker accuracy and exact lip sync are unverified.
- [Desktop tests](output/verified/desktop-tests.log) passed 92/92 and [worker tests](output/verified/worker-tests.log) passed 36/36. The [isolated narration check](output/review-0nuqubdl/audio.log) measured no silence across entire cue slots, no clipped samples and no speech outside the 111 slots. The export mixes the original audio under narration.

### Final desktop result

[Final MP4](output/review-0nuqubdl/Mr-Dongguo-1955.webm.hard-km.mp4) · [Worker log](output/review-0nuqubdl/shadow-translator.log) · [Full decode](output/review-0nuqubdl/verification.txt) · [Per-cue checks](output/review-0nuqubdl/Mr-Dongguo-1955.webm.hard-km.validation.json)

The reviewed export ran from 21:02:00 to 21:03:42 local time. The app validated and saved the MP4 before displaying 100%, one completed and zero failed. I opened Preview MP4 again and confirmed Play and Pause. I then closed the app and confirmed Python exited. Docker Desktop and Terminal were left running. The Docker Desktop status check timed out, so the Ollama shutdown state is unknown.

The complete 621.106-second file decoded at 720 × 576, 25 fps with H.264 video and AAC audio. All 15,525 video frames and 29,115 audio frames decoded without detected corruption or timestamp reversals. All 170 dark frames aligned with dark frames in the original. The 111 sampled caption windows all had visible pixel changes and audio. This checks presence, not translation accuracy. The source already contains Spanish text.

## Earlier run

**Interrupted.** Results below apply to the specified input and the local working tree. The initial working tree contained uncommitted desktop, pipeline, test and Docker changes. They were retained. QA artifacts are in [output/qa-1217](output/qa-1217/), outside the original input and export folders. No commit or push.

## Evidence and environment

- PASS · Read SHADOW_TRANSLATOR_QA.md before inspecting the applications. Opened Docker Desktop, connected to the engine and confirmed the existing healthy Ollama service. The one-shot worker and initializer services are separate from the always-on server.
- PASS · Compared the complete workspace WebM with the URL-encoded 1955 WebM selected in Downloads. SHA-1 for both was `92d0d42bf45d00ac745de19bf9c772cfe63997d1`. The original Downloads translation was already running on 115 cues. It was left running. Its logs are evidence of the old behavior only.
- PASS · Source probe measured 621.106 seconds, VP9 video at 720 × 576, 25 fps, SAR 1:1, DAR 5:4, with audio.
- FAIL · Local Docker Ollama listed qwen3:8b, but the separate translation probe exhausted its three 120-second attempts. [Probe log](output/archive-1217-evening/qwen.log). The existing runner used about 5.6 GiB of Docker's 7.65 GiB and at times more than 900% CPU. Host RAM is 16 GiB. Observed host swap use reached 7,576 MiB while running the concurrent tests. This is a resource-constrained run, not a throughput benchmark.
- PASS · For local GPU inference, copied the installed Qwen manifest and its six content-addressed files to the QA directory and checked SHA-256 digests. Started the standalone Ollama binary with cloud disabled on 127.0.0.1:11439, with 37/37 layers offloaded to Metal. Verified Docker-to-host model visibility. No paid API.
- PASS · Worker Whisper base Chinese on the native CPU decoded the entire source. All 111 texts matched the existing 111-line reviewed source, with no overlaps. Agreement does not imply accurate transcription. [Transcript](output/qa-1217/asr.json).
- FAIL · Four unusually long captions at 12, 27, 30 and 102 span 12.32, 16.03, 16.65 and 12.83 seconds. The word timings contain long gaps between positive-duration tokens. The earlier zero-duration-tail repair does not cover these. They require alignment review. The app now flags long cues without silently changing source timestamps.
- FAIL · Qwen output has substantive meaning errors even when Khmer script checks pass. Cue 3 introduces age 100 for 老先生. Cue 4 loses the wolf's claim that he does not eat humans. Cue 36 mixes Latin text with Khmer. Cue 68 misses the old ox. Reviewed text and raw machine output must be distinguished. No independent native-speaker sign-off.
- PASS · Reproduced a VITS import failure in the initial image. Transformers 4.57.6 uses torch.jit.script, which was absent in the installed torch 2.16.0 CPU wheel. Pinned the worker CPU wheel to 2.8.0. The separate Docker speech diagnostic generated three real local WAVs before I stopped that redundant diagnostic to reduce memory pressure. The full voice run uses the host environment with torch 2.15 and cached MMS Khmer weights. The single offline voice does not implement character-specific timbres.

## Progress diagnosis and changes

The existing worker's first two UI events for the Downloads file were processing the file and metadata, followed by `Synthesizing Voice 72`. There was no extraction, ASR or translation in this path. The desktop supplied already translated cues. The old renderer credited all the skipped work, then added 12 percentage points for the entire narration pass. At 4/115 it rounded to 72. A separate 180 ms animation interpolated the bar. Docker JSON and Qt signals forwarded the incorrect value. FFmpeg output timestamps were unrelated to that jump. The retry path also used 72 as a proxy for having a saved review.

The revised pipelines use per-operation counts and elapsed-time rates, saved in the output directory. Stages without measured rates can keep overall progress in calculation mode on a cold run. Progress is capped at 99 until the worker returns successfully. Stage progress is separate. The monitor uses job-owned history, and batch weighting uses media duration where known and file size otherwise. Voice clips are staged before placing them on the PCM timeline. The monitor and logs expose saved work, missing audio, model diagnostics and FFmpeg speed. The worker probes temporary outputs before replacement. The native and Docker implementations have different validation depth.

## Automated checks

- PASS · [Desktop](output/archive-1217-evening/ui6.log) 91 passed offscreen, including 2 new checks. The mocked FFmpeg test now emits nonempty placeholder media and expects the added stages. The Docker bridge test now expects zero on startup.
- PASS · [Worker on host](output/archive-1217-evening/check4.log) 31 passed, including 7 new checks. The FFmpeg test now calls the timestamp-based API without the obsolete weight arguments. The initial baseline was separately run.
- PASS · Initial Docker smoke test found libx264, FFprobe, subtitle filters, Noto Khmer and CJK, and passed the HarfBuzz and libass test. [Initial container build](output/archive-1217-evening/build.log).
