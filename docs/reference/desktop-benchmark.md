# Desktop benchmark

The desktop benchmark measures what the [desktop app](../guides/desktop-app.md) costs while you use it: memory, processor time, and how long it takes to open.
The code is in `benchmarks/desktop`, and it runs on macOS.

## What it measures

It starts a release build of the app with an empty home folder and a fake model, goes through a day with the app, and measures each stage at rest:

| Stage | What happened before it |
|:--|:--|
| Idle | The web UI opened. |
| Every page visited | Each page of the sidebar was opened once. |
| 30, 100, and 300 turns | That many replies were streamed in one conversation. |
| Idle after the turns | The conversation was left open. |
| Window closed | Only the app and the gateway go on. |
| Window opened again | The web UI loaded anew. |
| Window hidden | Another window covers it, or it is minimized. |

The soak repeats conversations and then rests, and reports how fast each process grows, in MB per 100 turns and in MB per hour.
For comparison, the same web UI also runs in a tab of Chrome.

## How it counts memory

- The number is the physical footprint, which Activity Monitor shows as "Memory".
  Adding up the resident size (RSS) counts pages that processes share more than once.
- WebKit draws a page, and loads it, in processes that aren't children of the app.
  The system records which app is responsible for them, and the benchmark counts those too.
  Without them, the app looks about three times lighter than it is.
- The gateway is listed apart, because `hachi serve` costs the same without the app.
- A window that is covered gives its drawing memory back.
  So the benchmark asks the page whether it is visible, and leaves out samples where that isn't what the stage needs.

## Running it

Windows open and close for as long as it runs, so start it when you don't need the computer.
A click or a key in the window spoils a trial.

```bash
npm run build --prefix frontend
uv run python -m benchmarks.desktop                                     # everything
uv run python -m benchmarks.desktop --parts app --most-turns 30         # a short run
uv run python -m benchmarks.desktop --check                             # fail when over budget
uv run python -m benchmarks.desktop --output benchmarks/DESKTOP_BASELINE.json
```

## Budgets

`benchmarks/desktop/budgets.py` holds the most that a figure may be, as the median of the trials.
A limit is the highest of at least three trials plus 10%.
Only the idle stage has limits so far.

## Results so far

There is no complete run yet, and so no saved baseline.
These are the figures at idle from 2026-12-29, on an Apple M5 Pro with macOS 27.4 that was busy with other work.
They are medians with the range of the trials, in MB.

| At idle | 3 trials, start page with an address of its own | 4 trials, start page written into the first page |
|:--|--:|--:|
| Page | 78.8 (77.4 to 79.1) | 58.2 (57.3 to 58.5) |
| App with all of WebKit | 167.8 (167.1 to 174.9) | 144.8 (142.7 to 159.3) |

The app has used the second way since then.
The second column is from before BB-1481 was fixed: the start page didn't load yet, so the app may need more than this now.
One start after the fix still had a single page process, which is where the saving comes from.
The budgets for idle come from the same trials.
