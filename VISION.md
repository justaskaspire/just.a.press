# just.a.press — Product Vision

## 1. What it is

just.a.press is a fast, reliable Telegram video-compression bot.

You send it a video. It inspects the file, chooses sensible compression settings, compresses it with FFmpeg, and sends the result back in Telegram.

The experience should feel simple: send a video, choose a compression option when needed, and receive a smaller video without having to understand codecs or FFmpeg.

The project is focused on compression. It is not a general-purpose video editor.

## 2. The problem

Video files are often too large to upload, share, store, or send over slow connections.

Manual compression creates friction:
- People need to install desktop software or use unreliable websites.
- Compression settings are confusing.
- Some tools reduce quality more than necessary.
- Large files can overwhelm small servers.
- Failed jobs often leave users without a clear explanation.

just.a.press should make this process straightforward inside Telegram.

## 3. Product promise

**Smaller videos. Practical quality. Clear progress. Reliable delivery.**

The bot should:
- Reduce file size while keeping acceptable visual and audio quality.
- Preserve the original aspect ratio.
- Choose settings based on the input video and the user's goal.
- Show useful progress while processing.
- Let users cancel a running job.
- Clean up temporary files after success, failure, or cancellation.
- Explain errors in plain language.

## 4. Core user experience

1. The user sends a supported video to the bot.
2. The bot checks the file's size, duration, resolution, frame rate, codecs, and streams.
3. The bot presents a sensible default or a small set of clear compression choices.
4. The bot estimates the result when practical. It must not promise an exact size when using quality-based encoding.
5. The user starts compression.
6. The bot reports download, analysis, compression, and upload progress where those stages apply.
7. The bot sends the compressed video as a Telegram video when the format and platform limits allow it.
8. The bot removes temporary files and releases job resources.

The default path should require as few taps as possible.

## 5. Compression principles

### Quality before arbitrary resolution

Do not force every input into one fixed resolution. Inspect the source and preserve its aspect ratio.

The bot should avoid upscaling. It should reduce dimensions only when the selected profile or target size calls for it.

### Choose settings for the job

Use FFprobe to inspect media before encoding. Select a profile based on:
- The user's requested size or quality.
- Source resolution and frame rate.
- Duration and estimated bitrate.
- Available CPU, memory, and disk space.
- Telegram delivery constraints.

Use H.264 video and AAC audio in an MP4 container as the broad-compatibility default, unless a different output is explicitly needed and supported.

### Be honest about size

Quality-based CRF encoding does not guarantee an exact output size. When a user requests a target size, calculate a suitable bitrate from duration and the target budget, then validate the output. Explain when an exact target is not achievable.

### Optimize for real speed

Fast presets trade compression efficiency for encoding speed. Choose settings that fit the available CPU rather than chasing the smallest possible file at any cost.

Prefer one-pass encoding for the normal fast path. Use more expensive encoding strategies only when the requested result justifies them.

## 6. Performance and resource discipline

The bot must be designed to run on modest hosting.

- Keep media on disk or stream it through bounded buffers. Never load whole videos into RAM.
- Limit concurrent FFmpeg jobs. Default to one active job on small hosts.
- Apply file-size, duration, disk-space, and processing-time safeguards.
- Check free disk space before downloading and encoding.
- Use FFmpeg progress output for reliable progress reporting.
- Terminate the FFmpeg process when a job is cancelled.
- Remove partial outputs and temporary inputs in every exit path.
- Avoid unnecessary background services and heavy dependencies.
- Measure CPU, RAM, disk use, and processing speed during tests.

Low memory use matters, but CPU speed and disk I/O also determine how quickly a video finishes.

## 7. Telegram-first behavior

Telegram is the interface, not an afterthought.

The bot should:
- Accept supported video messages and document uploads.
- Handle missing metadata and unusual but valid media files safely.
- Respect the limits of the chosen Telegram API and hosting setup.
- Show concise status updates without editing messages excessively.
- Provide clear errors for unsupported files, oversized files, timeouts, and delivery failures.
- Preserve useful filenames where possible.
- Avoid claiming that a file was delivered until Telegram confirms success.

The exact Bot API or MTProto approach is an architecture decision. Choose it after verifying current Telegram limits and the project's hosting requirements.

## 8. Controls and feedback

The initial interface should stay small and understandable.

Expected controls:
- Compress using the recommended settings.
- Choose a smaller-file or higher-quality profile.
- Request a target file size when supported.
- Cancel the active job.
- View basic information about the source and result.

Progress messages should be short and meaningful. Do not expose raw FFmpeg logs to normal users.

## 9. Reliability and safety

Every job must have a clear lifecycle: queued, downloading, inspecting, encoding, uploading, completed, failed, or cancelled.

The implementation must:
- Prevent duplicate processing of the same active job.
- Handle process crashes and Telegram/network errors.
- Enforce per-job resource limits.
- Never execute user-supplied text as a shell command.
- Use safe subprocess argument lists rather than shell command strings.
- Keep bot tokens and credentials out of source control and logs.
- Clean up files even when an operation fails halfway through.

## 10. Scope

### First release

- Receive videos through Telegram.
- Inspect media with FFprobe.
- Compress with FFmpeg.
- Preserve aspect ratio and avoid unnecessary quality loss.
- Offer a recommended default profile and a small number of useful choices.
- Show progress.
- Support cancellation.
- Return the compressed file.
- Enforce resource limits and clean up temporary data.
- Include tests for command construction, job state, cancellation, and cleanup.

### Later improvements

- Better target-size estimation and retry logic.
- More output profiles and codec choices.
- Thumbnail and media-information display.
- Smarter decisions based on measured performance.
- Optional batch processing with strict concurrency limits.
- Performance benchmarks across different hosting environments.

### Out of scope

- Full timeline editing.
- Effects, transitions, filters, and music mixing.
- AI-generated edits.
- A public multi-user media platform.
- Paid APIs or required paid services.

## 11. Operating principles

- **Free-first:** The software must not depend on paid APIs or paid processing services. Hosting is a separate operational constraint and must be evaluated honestly.
- **Simple by default:** Keep the normal user flow short.
- **Quality-aware:** Do not damage a video just to reach an arbitrary compression ratio.
- **Resource-aware:** Protect small servers from overload.
- **Transparent:** Show progress and explain failures.
- **Maintainable:** Keep Telegram handling, media inspection, encoding, and job management separated.
- **Tested:** Verify behavior with real media samples and automated tests.
- **No false promises:** Report measured results, not assumptions.

## 12. Success criteria

The project is successful when:
- A user can send a supported video and receive a smaller, playable result.
- Output dimensions and aspect ratio are sensible for the selected profile.
- Compression does not consume unbounded memory.
- A cancellation stops the active FFmpeg process and cleans up temporary files.
- Failures produce useful messages and do not leave stale jobs or files.
- Progress reflects actual processing stages.
- The bot remains responsive while a job runs.
- Tests cover the critical job lifecycle and media-processing behavior.

Performance targets should be set after benchmarking on the actual free hosting environment. Do not invent speed or compression-ratio guarantees before those measurements exist.

## 13. Project direction

Build the smallest reliable compressor first. Measure it. Then improve compression choices and speed using real test results.

The priority order is:

1. Correct output and Telegram delivery.
2. Reliability, cancellation, and cleanup.
3. Low memory and disk usage.
4. Fast processing on modest CPUs.
5. Better size and quality controls.
6. Convenience features.

just.a.press should make video compression feel like one simple action, while doing the difficult technical work safely in the background.


## 14. Queue and job management

Compression is resource-intensive. The bot needs an unlimited waiting queue and separately controlled processing concurrency so submissions do not overload the server.

The `/settings` panel should include a Queue section.

### Queue controls

- Maximum simultaneous jobs: choose how many FFmpeg jobs run at once, within the host's safe capacity.
- Waiting queue capacity: unlimited. There is no maximum waiting-job count.
- Queue order: first-in, first-out by default.
- Priority: optional priority for the user's own jobs, without allowing queue starvation.
- Queue capacity: never reject a job because of its position or the number of waiting jobs. Accept it into the unlimited waiting queue.
- Duplicate handling: warn when the same user submits the same file while an identical job is active or waiting.
- Queue persistence: preserve queued job metadata across a bot restart when safe. Recheck file availability and resource limits before resuming.
- Storage discipline: keep waiting jobs as lightweight metadata. Do not download or reserve the full media file until a job is ready to run. Clean up abandoned temporary files, but do not expire jobs merely to enforce a queue-count limit.

### User-facing queue commands

- `/queue`: show the user's active and waiting jobs, queue position, and estimated status when available.
- `/cancel`: cancel the current job.
- `/cancel <job_id>`: cancel a specific job when multiple jobs are supported.
- `/clearqueue`: remove the user's waiting jobs after confirmation.

The bot should report when a job starts, finishes, fails, or is cancelled. Queue position is factual; completion-time estimates must be clearly marked as estimates.

### Safe defaults

Start with one active FFmpeg job and an unlimited waiting queue. Do not increase concurrency simply because RAM is available. Measure CPU, memory, disk I/O, and network throughput first.

Queue management must be fair and predictable. A queued job must not reserve large amounts of RAM, disk space, or hold an open media download unnecessarily. Unlimited queue capacity refers to waiting job records, not unlimited simultaneous downloads or active FFmpeg processes.

## 15. Screenshot extraction

Screenshot extraction is a separate task from video compression.

Users should be able to configure:
- Whether to extract screenshots.
- Number of screenshots, from 1 to 100.
- Selection method: evenly spaced, random, beginning/middle/end, or custom timestamps.
- Image format and quality.
- Whether to return individual images or a contact sheet.

The bot should avoid loading all extracted images into memory at once. It should enforce output limits and clean up temporary images after delivery.

A user should be able to request screenshots without recompressing the video.
