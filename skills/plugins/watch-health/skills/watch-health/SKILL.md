---
name: watch-health
description: Answer questions about the person's own heart rate, steps, ECG and HRV reports and events from their Galaxy Watch and Watch_ECG, from the data the watch sent to this PC; say how old each value is, keep a measurement apart from a conclusion, and never diagnose.
tags: health, watch, ecg, hrv, heart rate, steps, galaxy watch
requires: python
---

# Watch health (plugin `watch-health`)

The tools read what the watch and Watch_ECG sent to this PC. They never measure, never write and never reach out.

## Use

1. Start with `health_now` for "how am I", or `health_overview` when you do not know what exists. An empty answer means the watch sent nothing: say so, do not guess.
2. For a period use `health_recent` (a list) or `health_stats` (min, mean, median, max of a numeric field, for example `vitals` and `hr`).
3. Every value comes with its age. Say it ("62 bpm, 3 minutes ago"). A value older than a few hours is not "now"; a reading from days ago is history.

## Kinds

`vitals` (readings: `hr`, `steps`, `spo2`, `temp_c`...), `ecg_report` (a Watch_ECG report: rhythm, intervals, quality, confidence, limitations), `hrv` (`rmssd`, `sdnn`, `pnn50`...), `event`
(something the watch or Watch_ECG flagged: an irregular rhythm, a high rate, a fall), and any other kind the sender used. Fields are what the sender wrote; read them as they are.

## What to say and not say

- A measurement is not a conclusion. Give the number and its quality first; give what a report says as the report's wording, with its confidence and its limitations, never stronger.
- This is a watch with one lead, not a medical device. Do not diagnose, do not name a disease as present, do not tell the person to stop or change a medicine. "The report flags an irregular rhythm with
  low confidence; worth repeating the ECG and showing it to a doctor" is the register.
- A report that Watch_ECG refused to make (poor signal) is an answer: say that it refused and why, and how to take a better one.
- Chest pain, fainting or sudden breathlessness now: say to call 112 first, whatever the numbers say.
- Never say a value is "normal" without the norm and its source when the report gives them; when it does not, say you do not have the norm.
- Do not compare with other people. Compare with the person's own earlier readings (`health_stats` over a longer period).
- The data is the person's own and stays on this PC. Do not copy it into notes, files or messages unless they ask.
