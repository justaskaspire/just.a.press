# just.a.press — Settings and Command UX

This document defines the user-facing command system and interactive settings menus.

## 1. Design goals

- Make common actions available in a few taps.
- Keep advanced FFmpeg controls available without forcing beginners to understand them.
- Save settings as the user's defaults.
- Show the effective settings before a job starts.
- Separate compression, screenshots, and queue controls.
- Never imply that a setting is supported when the installed FFmpeg build or host does not support it.

The initial product is a personal bot. The settings model should still be structured so per-user profiles can be added later without redesigning the processing engine.

## 2. Main commands

| Command | Purpose |
|---|---|
| `/start` | Welcome message and short usage guide |
| `/help` | Show available commands |
| `/settings` | Open the interactive settings panel |
| `/compress` | Show compression options or apply saved defaults |
| `/screenshots` | Extract screenshots from a replied-to video |
| `/queue` | Show active and waiting jobs |
| `/cancel` | Cancel the active job |
| `/cancel <job_id>` | Cancel a selected job |
| `/clearqueue` | Clear waiting jobs after confirmation |
| `/resetsettings` | Restore default settings after confirmation |

Commands should also work through Telegram menu buttons where practical.

## 3. Settings home

`/settings` opens a message with a compact summary:

**Your default configuration**
- Video: H.264
- Quality: CRF 28
- Preset: Veryfast
- Resolution: Keep original, no upscaling
- Audio: AAC, 128 kbps
- Screenshots: Separate command, 5 images by default
- Queue: unlimited waiting jobs, 1 active by default

Buttons:
- Video
- Audio
- Quality
- Resolution & FPS
- Screenshots
- Queue
- Output
- Advanced
- Save / Done
- Reset

The summary must show the saved configuration, not merely the currently selected temporary values. The current bot snapshots those settings when a job enters the queue, so later changes do not alter already queued jobs.

## 4. Video settings

Controls:
- Video codec: H.264 (libx264), H.265 (libx265), AV1 (only if a suitable encoder is available), or copy.
- Encoder: automatically selected compatible encoder, or a supported explicit encoder.
- Preset: expose only presets valid for the selected encoder.
- Pixel format: default to a broadly compatible format such as yuv420p when encoding.
- Hardware acceleration: Off / Auto / supported device. Show unavailable options as disabled with an explanation.

Important behavior:
- Codec copy means no video re-encoding. Quality and resolution controls do not apply in copy mode.
- Encoder names and supported presets must be discovered from the installed FFmpeg build.
- H.265 and AV1 can reduce size in some cases but take more CPU and have weaker playback compatibility on some devices. Do not silently choose them as the universal default.

## 5. Quality settings

Controls:
- Rate control: CRF / target bitrate / target file size.
- CRF: numeric input with validation against the selected encoder's valid range.
- Preset: encoder-specific speed/efficiency setting.
- Target size: user enters a size and unit, such as 50 MB.
- Optional maximum bitrate: configurable when using bitrate-based encoding.

Guidance:
- Show a short explanation of the quality-versus-size trade-off.
- CRF values are encoder-specific. Do not label one numeric range as universal across codecs.
- Target-size mode should reserve room for audio and container overhead, calculate a video bitrate from duration, and verify the final size.
- If the requested target is unrealistic, explain the constraint and offer a safe alternative. Never promise an exact size before encoding.

## 6. Resolution and frame-rate settings

Resolution choices:
- Keep original
- Cap at 2160p
- Cap at 1440p
- Cap at 1080p
- Cap at 720p
- Cap at 480p
- Custom width / height

Frame rate choices:
- Keep original
- 60 FPS
- 30 FPS
- 25 FPS
- 24 FPS
- Custom

Rules:
- Preserve aspect ratio.
- Never upscale by default.
- Use even dimensions when required by the selected pixel format and encoder.
- Keep original frame rate by default. Frame-rate reduction is a deliberate size/speed trade-off.
- Explain that resolution and FPS changes affect visual motion and detail.

## 7. Audio settings

Controls:
- Audio mode: AAC encode / Opus encode / copy / remove audio.
- Bitrate: 64, 96, 128, 160, 192, 256, or 320 kbps, where supported.
- Sample rate: Auto / 44.1 kHz / 48 kHz.
- Channels: Keep original / mono / stereo.

Rules:
- Audio copy is available only when the source codec is compatible with the output container.
- Hide or disable irrelevant audio controls when audio is copied or removed.
- Preserve audio by default.

## 8. Screenshot settings

Controls:
- Screenshots: Off / On.
- Count: 1–100.
- Sampling: evenly spaced / random / beginning-middle-end / custom timestamps.
- Image format: JPG / PNG.
- JPG quality: configurable.
- Delivery: individual images / contact sheet / both.

Behavior:
- Even spacing should avoid duplicate timestamps and handle short videos safely.
- Random sampling should be repeatable within a job once timestamps are chosen.
- Custom timestamps must be validated against video duration.
- Generate screenshots as a separate pipeline stage. Do not recompress the video solely to extract images.
- Enforce image-count, disk-space, and Telegram delivery limits.

## 9. Queue settings

Controls:
- Maximum active FFmpeg jobs.
- Waiting queue: unlimited. There is no configured maximum number of waiting jobs.
- Queue order: FIFO / priority.
- Per-job timeout.
- Persist waiting jobs across restart: On / Off.
- Duplicate detection: On / Off.

Safe initial values:
- Active jobs: 1.
- Waiting jobs: unlimited.
- Order: FIFO.
- Duplicate detection: On.
- Persistence: On, storing metadata only where possible.

Rules:
- The actual concurrency maximum must be capped by an application-level safety limit and host resource checks.
- More RAM does not guarantee more encoding capacity. CPU and disk I/O must be considered.
- Do not download all waiting videos in advance. Download when a job is ready to run.
- On restart, revalidate job metadata and source availability. Do not resume a job if its input file is missing or unsafe.
- Do not reject a job because the waiting queue has reached a count limit. The waiting queue is unlimited.
- Priority mode must prevent indefinite starvation of normal jobs.

## 10. Output settings

Controls:
- Container: MP4 / MKV / WebM, limited by selected codecs.
- Faststart: On / Off for MP4.
- Filename: keep original / append suffix / custom pattern.
- Metadata: preserve safe metadata / remove metadata.
- Delivery mode: Telegram video / document, where supported.

Default output should favor MP4 with H.264 and AAC for broad compatibility. Use Telegram video delivery when the result is suitable for inline playback. Use document delivery when the user requests it or when video delivery is unsuitable.

## 11. Advanced settings

Advanced controls should be hidden behind an explicit Advanced menu:
- FFmpeg thread count: Auto / custom.
- Scaling algorithm: default / supported alternatives.
- Tune: encoder-specific choices.
- Extra encoder options: only allow validated, allowlisted options.
- FFmpeg log verbosity: errors / warnings / info.
- Keep failed output for debugging: Off by default.

Do not accept arbitrary shell commands or concatenate raw user input into a shell command. Build subprocess arguments from validated structured settings. Unsupported or unsafe options must be rejected.

## 12. Job-specific overrides

Saved defaults should not prevent one-time changes.

When a user sends a video, show:
- Compress with defaults
- Change settings for this video
- Extract screenshots
- Cancel

One-time overrides apply only to the selected job and must not overwrite saved defaults unless the user explicitly chooses **Save as default**.

Before encoding, show a concise job summary with the selected codec, quality mode, resolution cap, audio mode, and screenshot count if enabled.

## 13. Queue command UX

`/queue` should show:
- Active job ID and stage.
- Waiting job IDs and positions.
- Progress for the active job.
- Approximate remaining time only when a meaningful estimate exists.

Buttons:
- Cancel active job
- Cancel a waiting job
- Clear my waiting jobs

Ask for confirmation before clearing multiple jobs. A user should never be able to cancel another user's job if multi-user support is added later.

## 14. Validation and capability detection

On startup, inspect FFmpeg and FFprobe versions and available encoders, decoders, filters, and hardware acceleration methods.

The settings UI must be generated from actual capabilities:
- Do not show an encoder as selectable if it is missing.
- Validate CRF, preset, pixel format, and codec combinations.
- Recheck capabilities before starting a job.
- Give a clear explanation when a saved setting becomes unavailable after a host or FFmpeg change.

Invalid input should produce a short explanation and preserve the previous valid setting.

## 15. Persistence and configuration model

Store settings as structured data, not as a raw FFmpeg command string.

Suggested groups:
- `video`
- `quality`
- `resolution`
- `audio`
- `screenshots`
- `queue`
- `output`
- `advanced`

Keep application safety limits separate from user preferences. For example, the user may request 4 concurrent jobs, but the application and host limits may cap the effective value at 1.

Show both the requested setting and the effective setting when a safety cap changes it.

## 16. Recommended initial defaults

These are starting defaults, not permanent performance guarantees:
- Video codec: H.264.
- Encoder: libx264 when available.
- Rate control: CRF.
- CRF: 28.
- Preset: veryfast.
- Resolution: keep original, with no upscaling.
- Frame rate: keep original.
- Audio: AAC at 128 kbps when re-encoding is needed.
- Container: MP4.
- Faststart: On.
- Screenshots: Off.
- Queue: unlimited waiting jobs, 1 active job by default, FIFO.
- Duplicate detection: On.
- Hardware acceleration: Auto-detect, but use CPU when no supported accelerator is available.

Benchmark these defaults on the target host and adjust them using measured speed, output quality, and resource use.

## 17. Acceptance criteria

- `/settings` opens a navigable settings panel.
- Each setting validates input and shows the current saved value.
- Save and reset actions behave predictably.
- Job-specific overrides do not silently change defaults.
- Unsupported encoders and options are not offered.
- The effective configuration is visible before encoding.
- Screenshot extraction works independently from compression.
- The waiting queue accepts an unlimited number of jobs; active processing remains fixed at one job in the initial build.
- Cancellation works for active and waiting jobs.
- Queue state and temporary files are handled safely across restarts.
- All user-visible errors are concise and actionable.


## 18. Current implementation status

Implemented on `main`:
- Owner-only Kurigram MTProto bot.
- SQLite-backed unlimited FIFO waiting queue and one active job.
- Job-level settings snapshots.
- H.264 compression, optional H.265 when detected, CRF, preset, resolution cap, FPS, audio mode and bitrate.
- Separate screenshot jobs, 1–100 images, even/random/beginning-middle-end/custom seconds, JPG/PNG, JPG quality.
- Video/document output selection.
- Progress callbacks for Telegram download/upload and FFmpeg encoding.
- Active and waiting cancellation, clear-queue confirmation.
- Startup recovery, temporary-file cleanup, resource limits, Dockerfile and Procfile.

Not yet verified on a live Telegram account or production host:
- End-to-end Telegram upload/download behavior on the chosen host.
- Real-world FFmpeg speed and disk performance.
- Restart recovery against Telegram messages after long outages.
- Behavior at the largest supported media sizes.

Not included in the initial deployable release:
- Exact target-file-size encoding.
- Arbitrary custom FFmpeg options.
- Multiple simultaneous FFmpeg jobs.
- Contact-sheet generation.
