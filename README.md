# Scribe Bot

A private, self-hosted app that turns recorded conversations into searchable transcripts, tasks, decisions, and
notes about people. Speech-to-text runs on my own hardware, so the audio never leaves home. I built it with Claude
Code, and it runs on a home server.

### [▶ Try it now: scribe-bot.vercel.app](https://scribe-bot.vercel.app)

Made-up meetings, no sign-up. Nothing is recorded, sent to an AI or charged.

| Today (laptop) | A conversation (phone) |
| --- | --- |
| ![Today page: counts of what is waiting, your day in time order, late promises](docs/screenshots/today-desktop.png) | ![A made-up conversation with its summary and tasks](docs/screenshots/conversation-phone.png) |

Screenshots are from Demo mode: made-up meetings only. More in [`docs/screenshots/`](docs/screenshots/).

> This repo is the public version. It has the full app code and tests, plus made-up sample meetings so you can try it
> in Demo mode. My real recordings, transcripts, and setup notes stay in a separate private repo.

## The problem

I have a lot of conversations at work and at home, and promises and details get lost. Recording is easy. Turning a
45-minute recording into "who owes what by when" is the hard part, and most tools that do it send your audio to
someone else's cloud.

## What it does

- **Captures** recordings from my phone automatically (Google Recorder files sync to the home server), or one at a
  time with Share > Scribe Bot.
- **Transcribes locally** with Parakeet speech recognition (sherpa-onnx) on the server, separates speakers, and
  recognizes known voices from voiceprints, asking me to confirm unsure matches.
- **Extracts** a title, summary, tasks with owners and due dates ("you owe" and "they owe you"), decisions, and notes
  about people, using Claude on the transcript text only. Meetings marked **Transcript only** never go to any AI
  (AI notes can still be made later, on request).
- **Asks before it spends.** A new recording is transcribed on its own, which is free. AI notes are made only when I
  choose Summarize, with the estimated cost shown first. A recording that still needs a choice waits in the Inbox with
  its length, estimated time and cost: Summarize, Transcribe, Process at a set time, Remind me or Delete. Overnight,
  recordings still waiting get a transcript with no AI. Every outbound AI call is written to a Data Ledger, and spend has hard monthly caps.
- **Web app** (installable on phone and desktop): Today (only what needs you: counts on top, your day in time order,
  late promises), Talks (tap any line to play from there), People, Tasks (swipe to finish or snooze),
  Search, Costs, Status, Settings. Exports to Markdown or PDF. A short tour shows new visitors around, and it works
  with a keyboard and screen readers.
- **Stays up on its own:** every processing step saves its output, so jobs resume after a crash or power cut;
  nightly encrypted backups with a monthly restore test; one-command deploys that roll back if the health check fails.

## How it works

```mermaid
flowchart LR
    subgraph Phone["Phone (Pixel)"]
        R[Google Recorder]
        W1[Web app / PWA]
    end
    subgraph Server["Home server"]
        I[Inbox]
        S["Local speech<br/>Parakeet via sherpa-onnx<br/>+ VAD"]
        D["Speaker ID<br/>segmentation + voiceprints"]
        X{"AI notes<br/>chosen?"}
        DB[("SQLite + FTS5<br/>job queue")]
        WEB[FastAPI + HTMX web app]
        L[Data Ledger + cost caps]
    end
    C["Claude extraction<br/>(text only, optional, capped)"]
    DC[Discord alerts]

    R -- "Syncthing over Tailscale" --> I
    I --> S --> D --> X
    X -- "yes" --> L --> C --> DB
    X -- "no: Transcript only, never sent" --> DB
    DB --> WEB
    WEB -- "Tailscale" --> W1
    DB -. "titles and links only" .-> DC
```

- Audio and speech processing stay on the server. Only transcript text of meetings chosen for AI notes goes to the AI, and
  only after the cost estimate passes the caps.
- There are no open ports: phone and laptop reach the web app over Tailscale.
- Discord gets alerts (server health, backups, spend, a talk that is ready), never meeting content.

## Stack

| Layer | Choice |
|---|---|
| Language | Python 3.12, managed with `uv` |
| Web | FastAPI, server-rendered HTMX, hand-written CSS, installable PWA |
| Data | SQLite with FTS5 full-text search; SQLite-backed job queue and scheduler |
| Speech | sherpa-onnx: Parakeet TDT recognition, VAD, speaker segmentation and embeddings |
| AI | LiteLLM router (Anthropic, Google, OpenAI), Claude Sonnet by default, pinned version |
| Secrets | macOS Keychain (never in the database, logs, backups or git) |
| Sync and access | Syncthing (phone to server), Tailscale |
| Services | launchd |
| Backups | restic + rclone to Google Drive, monthly restore test |
| Notifications | Discord webhook (alerts only) |
| Quality | pytest, GitHub Actions on synthetic data, gitleaks pre-commit hook |

## Try it on the web

**[scribe-bot.vercel.app](https://scribe-bot.vercel.app)** is a clickable prototype with made-up meetings. Click around
on a phone or a computer to see how it looks and works: talks, people, tasks, search, the Inbox, swipes and Undo.

Summarize, transcribe and uploads are for show there. Each one ends in a short "Demo: ..." note, and nothing is
recorded, sent to an AI or charged. Changes reset on their own. How it's set up: [`docs/VERCEL.md`](docs/VERCEL.md).

## Run it yourself

To transcribe and summarize for real, you run Scribe Bot on your own computer, with your own AI account. Your audio
stays on that computer; only transcript text goes to the AI, through your own key.

### Demo mode on your computer

Demo mode needs no phone, accounts, keys, speech models, or audio. It creates a separate `demo-data/` folder with
made-up meetings (invented people and text) and serves the web app on your machine.

```sh
# needs uv: https://docs.astral.sh/uv/
git clone https://github.com/branmuffn/scribe-bot-demo.git
cd scribe-bot-demo
scripts/demo.sh          # then open http://127.0.0.1:8000
```

Or step by step:

```sh
uv sync
uv run python -m scribe_bot.demo_data ./demo-data
SCRIBE_BOT_DATA=./demo-data uv run python -m scribe_bot.web
```

To start over, delete `demo-data/`.

### Real use

It's built for a Mac that stays on (keys live in the macOS Keychain):

1. Install everything, including the speech and AI libraries: `uv sync --group full`.
2. Download the speech models: `bash scripts/setup/m14_speech.sh`.
3. Store your Anthropic API key in the Keychain (a hidden prompt; it's never typed into the app):
   `bash scripts/setup/set_api_key.sh anthropic`.
4. Start the worker and the web app as background services: `bash scripts/setup/m14_services.sh`.
5. Optional: sync your phone's recordings with `scripts/setup/m14_syncthing.sh`, and set backups with
   `scripts/setup/m14_backup.sh`.

The scripts are written for my own server, so read each one before you run it.

## Tests

```sh
uv run pytest
```

The suite runs on synthetic data only and fakes the Keychain and macOS system commands, so it runs on Linux CI too.
GitHub Actions runs the tests and a gitleaks secret scan on every push.

## Responsible use

Recording people has legal and ethical rules, and they differ by place.

- **Consent.** Some states, including Massachusetts, require the consent of everyone in a conversation before it is
  recorded. Tell people you are recording and get their OK, or don't record.
- **Consent-first design.** Audio stays on your own devices. Meetings marked Transcript only never reach a cloud AI. Every
  item shows where it was processed, every outbound AI call is in the Data Ledger, and anything can be deleted.
  Nothing is ever sent or posted on your behalf.
- **Your accounts, your policies.** If you use it for work, check your employer's rules on recording and on AI tools.
- This is not legal advice.

## How it was built

I built Scribe Bot by directing Claude Code, one small, tested step at a time, with
a written spec and a decision log. The highlights are in [`docs/HOW_IT_WAS_BUILT.md`](docs/HOW_IT_WAS_BUILT.md).

## License

MIT. See [LICENSE](LICENSE).
