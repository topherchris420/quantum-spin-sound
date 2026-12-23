# Wi-Fi sensor check

Test a Wi-Fi motion sensor in your browser. Open `index.html`, or [the live page](https://wifi-test.vers3dynamics.com), and add recordings from your sensor. You get a scorecard, a replay of every hit and miss, a list of what the results don't prove yet, and a report to keep.

**Nothing is uploaded.** The page's security policy blocks it from connecting to anything, and it works with the network off.

## Files

One CSV per recording:

```
time,truth,sensor
0,empty,0
0.5,walking,1
```

`truth` is `empty`, `still` or `walking`. `sensor` is 1 or 0, or a reading if you have a trigger. An optional `score` column lets you try other triggers. Rows can be evenly spaced or one per change.

For Windows signal strength, see the [RSSI experiment](../signal-room/RSSI.md). Import the converted CSV files here. Keep the coverage summary alongside the browser report because gaps can split a walk.

## What it guards against

- **A sensor that is always on.** Catching walking counts for nothing if it also says motion when nobody is there.
- **Short tests.** No false alarms in 18 minutes still allows about 10 an hour, and the page says so.
- **Moving the goalposts.** Change the trigger or the skipped seconds after seeing results, and the page and report say it is tuning, not a test. The check code changes too.
- **Unrepeatable claims.** The check code comes from the exact file contents and settings, so anyone with the files can get the same one.

It can't tell whether the truth column is right, or whether someone picked only their best recordings.

## Working on it

The parts live in `src/`. `npm ci && npm run build` puts them together as `index.html`, one file that works offline; don't edit that one by hand. `src/scene.js` draws three 3D scenes with three.js: the sensor that comes apart, the room that replays a recording, and the field of readings behind the trigger slider. `src/motion.js` ties them to scrolling, and `src/app.js` to the results. Without WebGL the page shows words and charts instead, and with reduced motion nothing moves by itself.

The bars on the processor board are a minute and a half of the sample recording “Home, walks 2”. In the field, each block is the strongest scored reading in its stretch of time, and its color comes from the scoring, not from the drawing.

`npm test` tests the scoring. `python check_page.py /path/to/chrome` tests the page and needs Playwright. `make_samples.py` rebuilds the sample, which the build puts in the page.

The sample is Signal Room's own detector on recordings by [Hari Prasad Sampatirao](https://zenodo.org/records/24669078) and [Warley Fernandes Xavier](https://zenodo.org/records/23960575), both CC BY 4.0.
