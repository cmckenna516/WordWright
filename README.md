# Wordwright

Local dictation for Windows. Hold `Ctrl+Alt` while you speak and release to
transcribe, or press `Ctrl+Shift+Space` once to start and again to stop. The
text is typed where your cursor is, and speech recognition runs entirely on
your PC.

<!-- TODO: add docs/media/demo.gif here: one 10-second dictation into a text box. -->

- **Private.** Audio stays in memory and is discarded. Transcripts are never
  logged or sent anywhere. Optional **Memory** saves them only to folders you
  choose on your own PC and is off by default.
- **Learns your words.** Add names, products, and jargon on the **Speech** page
  so they're spelled your way.
- **Fits your PC.** Wordwright picks a speech model for your hardware: the most
  accurate one on PCs with an NVIDIA GPU, a lighter one on laptops and ARM PCs.
- **Stays out of the way.** A small scroll at the top of the screen shows when
  it's listening; it never takes focus from the app you're typing in.
- **Uses the microphone you choose.** Keep following the Windows default, or
  give Wordwright its own preferred headset, AirPods, or other input device.
- **Remembers only when asked.** Turn on Memory to append each completed
  transcription to a plain daily Markdown journal you can browse, search, and reuse.

## Quickstart

1. Download `Wordwright-Setup-x.y.z.exe` from the
   [latest Wordwright release](../../releases/latest) and run it. Do not use
   GitHub's **Source code** ZIP files; those are for development. The installer isn't code-signed, so
   Windows shows an "Unknown publisher" warning.
2. Wait for **Ready to write**. The first launch downloads the speech model and
   needs an internet connection; after that it works offline.
3. Click into any text box, hold `Ctrl+Alt` while you speak, then release.
   For hands-free dictation, press `Ctrl+Shift+Space`, speak, then press it again.

Press `Esc` while recording to cancel without typing anything.

## Using it

| You want to | Do this |
| --- | --- |
| Hold to dictate | Hold `Ctrl+Alt`, speak, then release to transcribe |
| Toggle hands-free dictation | Press `Ctrl+Shift+Space` once to start and again to stop |
| Change either shortcut | **Settings** page → **Shortcuts** → pick keys → **Apply** |
| Choose a microphone | **Settings** page → **Audio input** → choose Windows default or a specific device |
| Save transcriptions locally | **Memory** page → **Add folder**; choose **Memory off** when you do not want files written |
| Switch Memory folders | **Memory** page or tray menu → **Memory** → choose a remembered folder |
| See time saved versus typing | **Memory** page → **Calibrate typing…** → type for one minute |
| Find or copy an earlier transcription | **Memory** page → search or filter by date → select the file → **Copy** |
| Start Wordwright with Windows | **Settings** page → **Windows** → enable **Start Wordwright when I sign in** |
| Cancel a recording | `Esc` (Wordwright only listens for Esc while recording) |
| Teach it your words | **Speech** page → one word or phrase per line → **Save words** |
| Change the speech model | **Speech** page → **Model** (Automatic is the default) |
| Move or hide the overlay | **Settings** page, or the tray icon menu |
| Quit completely | **Quit Wordwright** in the app or tray menu (closing the window only hides it) |

If no text field has focus when transcription finishes, the text is copied to
the clipboard instead so the dictation isn't lost. Wordwright never presses
Enter, so it can't submit a form or send a message for you.

When sign-in startup is enabled, the installed app launches with only the
compact scroll visible. Opening Wordwright from its shortcut still opens the
full window, even when it is already running.

Wordwright remembers a specifically selected microphone independently from the
Windows default. If that device is disconnected, Wordwright reports that it is
unavailable instead of silently listening through a different microphone. Use
**Refresh** on the Settings page after connecting a new wired or Bluetooth input.

### Optional Memory

Memory is off until you select a folder. While it is on, Wordwright saves each
completed transcription before attempting to type it. Each dictation is
appended immediately to the selected folder's daily file, such as
`2026-12-03.md`, under its own timestamped heading. The files are ordinary
Markdown with small metadata markers for capture time, speaking duration, and
word count, so they work in Obsidian, Explorer, and text editors without
Wordwright.

The Memory page is read-only: it searches, filters, previews, and copies your
files but never edits or deletes them. It reports dictation count, word count,
minutes spoken, and speaking rate only when the Memory page is opened.

**Time saved.** Choose **Calibrate typing…** on the Memory page and type your
own thoughts for one minute. Wordwright keeps only the resulting speed (the
average of your last five tests) in its local settings, never the text. Time
saved is the time typing the same words would have taken, minus the time you
spent speaking and waiting for the transcription. It can be negative, and the
page says so. Entries saved before 0.6.0 have no recorded wait, so their time
saved reads slightly high. It reads
transcript bodies only for preview, copy, or an explicit search and initially
lists at most the latest 200 entries. There is no database, background index,
file watcher, or network processing. User-created subfolders are picked up on
refresh. Optional Auto Archive moves complete old daily files into an `Archive`
folder; it is off by default and never deletes or compresses files.

You can remember several destinations and switch among them from the Memory
page or tray menu. Choosing **Memory off** stops all transcript writes. If text
cannot be inserted while Memory is off, Wordwright keeps the current clipboard
fallback so you can paste it yourself.

### Speech models

| Your PC | Model chosen automatically |
| --- | --- |
| NVIDIA GPU with CUDA 12 cuBLAS and cuDNN 9 installed | `large-v3-turbo` on the GPU |
| 8+ CPU threads and 12 GB+ RAM | `small.en` on the CPU |
| ARM64 (Snapdragon), standard installer | `base.en` on the CPU, under x64 emulation |
| ARM64 (Snapdragon), `-arm64` installer | Parakeet on the CPU, running natively |
| Lighter CPU | `base.en` on the CPU |

**Parakeet** (NVIDIA Parakeet TDT 0.6B, English) is an optional engine that
is fast on a CPU and is the only engine in the native ARM64 build, because
Whisper's engine has no ARM64 Windows version. Choose it on the Speech page
in either installer. Its first use downloads about 480 MB and unpacks it, which
takes a few minutes; after that it works offline like the Whisper models.
Parakeet doesn't use the Speech page's word list.

On ARM64 PCs, install `Wordwright-Setup-x.y.z-arm64.exe` for the native build.

## Limitations

- English only, Windows only.
- Windows blocks typing into apps running as administrator unless Wordwright
  also runs as administrator; the text goes to the clipboard instead.
- Keep the destination field focused until the text appears.

## About this project

Wordwright is a personal project. I built it because the built-in Windows
dictation kept misspelling names and technical terms, and I wanted something
free, unlimited, and private that I control. I'm not a professional software
engineer: it was built with OpenAI Codex and reviewed with Claude, and it's
been tested on my own Windows machines. You're welcome to install it, fork it,
or use it as inspiration for your own tools.

- **Provided as is**, under the [MIT License](LICENSE), without warranty.
- **No support.** Issues and pull requests may not get a response.
- **Not affiliated** with any other dictation product, Microsoft, or OpenAI.
- **Work devices.** Wordwright listens for a global hotkey, reads the
  microphone, and types into other apps. Don't install it on an employer- or
  school-managed computer without approval from that organization's IT team.

## More

- [Running from source, tests, and troubleshooting](docs/development.md)
- [Windows packaging](docs/windows-packaging.md)
- [Design and roadmap](docs/design-and-roadmap.md)
- [Dictation accuracy test script](docs/test-script.md)
- [Third-party notices](THIRD_PARTY_NOTICES.md)
