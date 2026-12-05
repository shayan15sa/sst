# Live English hard subtitles for the webinar

Build a local Python CLI that captures the host and panelists, streams their speech to Deepgram, and updates a shared OBS Text source over OBS WebSocket. OBS composites that source into the outgoing picture and recording. The first working milestone is one spoken sentence appearing in a local OBS recording. The release milestone is a rehearsal on the actual attendee feed.
Use uv for python and python venvs

## 1. Define the entry points

Use Python with `sounddevice` for capture, the official Deepgram SDK for streaming, and an OBS WebSocket v5 client. Verify the streaming and request APIs against the versions selected, pin the tested dependencies, and document the Python version and audio driver prerequisites for the production machine.

| Planned command | Behavior |
| --- | --- |
| `python -m captioner devices` | List input IDs, names, input channels, and sample rates without credentials. |
| `python -m captioner check --device 3` | Validate the device, OBS authentication, source type, and direct-text mode. Show a private input-level meter so the operator can verify routing without sending audio to Deepgram. |
| `python -m captioner run --device 3 --keyterms-file terms.txt` | Start capture and transcription. Make the glossary optional. Log device, format, connection state, dropped audio, and actionable errors to the operator console. |

Use `DEEPGRAM_API_KEY` and `OBS_WEBSOCKET_PASSWORD` from the local environment. Keep credentials and transcript content out of normal logs, examples, and commits. Default to OBS at `127.0.0.1:4455` and an input named `Live Captions`. Allow overrides for port, source name, line width, and caption hold time.

## 2. Prove the full path with final text

1. **Prepare OBS.** Enable authenticated WebSocket control in OBS Studio 28 or later. Create one ordinary Text source named `Live Captions`, turn off **Read from file**, and add that existing source to each on-air scene. Configure its font, contrast, width, and position in OBS. [OBS remote control](https://obsproject.com/kb/remote-control-guide) · [OBS Text sources](https://obsproject.com/kb/text-sources)
2. **Capture the on-air speech mix.** Identify the device or loopback route that carries host and remote voices after their production mute controls. Document the route for the webinar machine. Avoid capturing the same speaker through two paths. OBS WebSocket supplies source control, so the helper needs its own audio input.
3. **Stream audio.** Capture mono signed 16-bit PCM using a supported sample rate, and declare the actual rate, channel count, and `linear16` encoding to Deepgram. Use short blocks, initially 20–40 ms. The capture callback copies blocks into a bounded, thread-safe queue. A sender drains it independently of the result reader and OBS writer. Bound the backlog to about half a second and drop the oldest audio on overflow. Surface a counter so production can diagnose overload.
4. **Recognize English.** Start with Nova-3, English (`en`), punctuation, interim results, and 300 ms endpointing. Parse text from the first alternative. For the first milestone, forward only nonempty finalized segments. Load one webinar term per line, trim blanks, deduplicate, and pass distinct Nova-3 keyterms using the pinned SDK. [Deepgram streaming results](https://developers.deepgram.com/docs/understand-endpointing-interim-results) · [Deepgram keyterms](https://developers.deepgram.com/docs/keyterm)
5. **Write to OBS.** Resolve the named input at startup. Send `SetInputSettings` with `inputName`, `inputSettings={"text": caption}`, and `overlay=true` to preserve the operator’s formatting. Check the response. Clear leftover text once on startup. Record a sentence locally and replay it before adding interim updates. [OBS WebSocket request specification](https://github.com/obsproject/obs-websocket/blob/master/docs/generated/protocol.md#setinputsettings)

## 3. Implement readable live updates

Keep caption state independent of networking and the system clock. Give it transcript events and elapsed time, and have it return the desired visible text. Store a bounded window of committed words, one provisional tail, the current stream session, and a display revision.

| Event | Required behavior |
| --- | --- |
| Interim result | Replace the provisional tail for the current segment. Keep prior committed words stable. |
| Final result | Replace that segment’s interim words with final text and commit it once. Use session and segment timing to recognize duplicate events. A speaker can legitimately repeat the same phrase. |
| End of speech | Process any final text on the event first, then arm the reading timer. Several final segments can belong to one utterance. |
| Inactivity | Start with a three-second hold and use an inactivity fallback if the endpoint never arrives. Clear the caption only if the timer still owns the latest revision. On expiry, release the old display buffer so it cannot reappear. |

Wrap at word boundaries and keep the newest two lines. Start around 42 characters per line and tune against the actual font at the output resolution. Handle a single overlong token without producing a third line. Let OBS provide white text on a dark backing or outline. Check placement over slides, faces, and lower thirds.

Use one serialized OBS writer with at most one request in flight and one pending latest display value. Coalesce interim revisions about every 250 ms. Give finals and clears the next send opportunity. Skip identical displays. A delayed interim or timer must never overwrite a newer final.

## 4. Handle interruptions and operator controls

- **Deepgram outage.** Retry transient failures with capped exponential backoff and jitter. Drop outage audio, reset the recognition session, expire the screen text, and ignore late callbacks from the old connection. If audio transmission intentionally pauses while the session remains open, use the SDK’s supported keepalive behavior. Report authentication failures immediately. [Deepgram keepalive](https://developers.deepgram.com/docs/audio-keep-alive)
- **OBS outage.** Keep recognition and display expiry running. Reconnect independently, revalidate the input, and publish only the current display, including an empty display if it expired. A disconnected helper cannot clear text already visible in OBS. Document the operator fallback of hiding the caption source until control returns.
- **Operator clear and shutdown.** Provide a console clear action that invalidates outstanding updates and clears the visible text. Document how to mute the speech feed for private discussion. On Ctrl+C, stop capture, invalidate pending results, attempt a bounded final clear, close connections, and exit.
- **Bad configuration.** Identify a missing device, ambiguous device name, unsupported format, bad password, missing source, or file-backed source by name in the console. Finish local preflight before opening a billable Deepgram stream.

## 5. Verify before the webinar

**Automated checks.** Use synthetic recognition events, a fake clock, and a fake OBS client. Cover revised interims, consecutive finals, repeated spoken phrases, duplicate events, blank endpoints, two-line overflow, silence, and a timer firing after new speech. Simulate an OBS stall and a Deepgram reconnect. Verify bounded queues, preserved OBS formatting, and the absence of stale captions after recovery. These tests should run without credentials or hardware.

**Production rehearsal.** Record ten minutes with the actual host and remote panelists. Include names, acronyms, numbers, slides, long answers, speaker handoffs, mute/unmute, scene changes, and a brief disconnect. Verify the attendee feed as well as the local recording, especially if the platform receives OBS Virtual Camera and audio separately.

| Proposed acceptance target | How to measure it |
| --- | --- |
| Timely captions | Compare audible phrase onset with first readable words in the attendee recording. Target two seconds or less for at least 95% of sampled phrases. |
| Accurate English across speakers | Compare final words with a human reference. Record word error rate per speaker and overall, aiming for 5% or less on clear single-speaker audio. Track names, numbers, and acronyms separately and retest recurring errors with the glossary. |
| Readable hard subtitles | Every on-air scene and the recording show legible captions on a phone-sized view. No clipped third line or obscured slide footer. |
| Correct routing and recovery | Each on-air voice appears once. Muted and backstage voices stay private. After a connection interruption, current speech resumes and expired text stays cleared. |

**Handoff.** Deliver the CLI, pinned dependencies, offline tests, credential placeholders, and a short operator guide with the verified audio route, OBS setup, start/clear/stop actions, and recovery steps. Record measured rehearsal results separately from the targets. Mark any target that still requires the production machine or panelists as unverified.
