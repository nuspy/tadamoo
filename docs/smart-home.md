# Smart Home: the camera watch and the alarm

Settings > Smart Home holds the cameras of the house and what happens when one of them sees people inside. The page is `serve/web/smarthome.js`; the
program that does the work is `tadamoo/camera_watch/`, run as `python -m tadamoo.camera_watch` and kept running by the server when the watch is on.

## The files

| File | What |
|---|---|
| `smarthome.json` (user data folder) | the settings; written by the page, read again by the watch every second |
| `camera_watch_status.json` | what the watch is doing now: cameras, motion, people, the alarm's state and steps |
| `camera_watch/recordings/<camera>/` | finished clips (MP4), until they are sent and then for `keep_days` |
| `camera_watch/models/yolov8n.onnx` | the person detector, downloaded on first use |
| `alerts.json` | notices and questions left for the person (below) |

## What the watch does

- **Pictures.** One `ffmpeg` per camera decodes the stream, thins it to two pictures a second and scales it to 960 pixels wide (`frames.py`).
- **Motion.** The share of the picture that differs from a slowly updated background (`motion.py`). A change of the whole picture at once (the camera
  switching to night mode) is not motion. The camera's own motion detection is not used: it is not offered on the network (no ONVIF events, no alarm
  call on its web page); it only reaches the maker's cloud.
- **People.** A YOLOv8n detector run with onnxruntime on the CPU with two threads (`person.py`); it looks at a picture when something moved, and at every
  picture while the alarm is armed. The model file is not part of the repository and has its own licence (AGPL-3.0 for Ultralytics YOLO weights).
- **Recording.** A second `ffmpeg` copies the stream without decoding it; the last `pre_s` seconds are held in memory and written to a file only when something
  moves (`recorder.py`). Nothing is written while nothing happens. A clip is remuxed to MP4 (H.264 and AAC).
- **Sending.** A folder, or `user@host:/folder` with `scp` and the key of the PC; a clip that did not arrive is tried again (`upload.py`).

## The alarm

Armed, a person who stays in view for `person_seconds` starts `alarm.py`, in this order: the notice in the app; the call to the emergency service (after
the person's yes when `confirm.required` is on); then, when that call has ended, the siren with the spoken lines between its bursts, and the call to the owner
at the same time. One alarm at a time, and none for `cooldown_s` after one ended. Disarming stops the siren at once. The volume and the mute of the PC are put
back when the alarm ends.

- **Calls** go through the voice service (`/external/call`, `X-Call-Origin: alarm`); the policy lets this origin place a call to a number of `call_alarm_numbers`
  by itself, and an emergency number is approved by itself for every origin (`voice/callbridge/call_policy.py`). The greeting says that an AI is calling
  and for whom, then the alert text; each thing the other side says is answered with the address again (`effects.py`, `texts.py`).
- **Siren** and volume: Windows only (`siren.py`). **Lines**: spoken by the voice service on this PC.
- **Notice and question** go to `POST /api/alerts` and appear in Required actions (`serve/alerts.py`). On Android the list is looked at every 8 s with the app open
  and about every 15 minutes in the background, so the call to the owner is the quick alert.

## Staying up

The Windows task "TaDaMoo camera watch" (user logon, and every minute after) starts `python -m tadamoo.camera_watch`; every copy decides first (`decide` in
`__main__.py`): a healthy one running means the copy leaves at once; none running means it starts; one that exists but has not written its status for 120 s
is ended, with its `ffmpeg` children, and replaced. The program also ends itself when its own main loop is stuck for 120 s (`Watchdog` in `runner.py`), and what it
prints goes to `camera_watch.log` of the user data folder. The camera streams are started again by their workers when they end. The task does not start the
program before a user has logged on to Windows.

## Not built yet

- Starting the same call by shouting ("emergency", "there is a robbery"): the words are saved in the settings and nothing listens for them.
- The agent's own emergency call with the address of the house or the position of the phone.

## Tests

`tests/test_camera_watch_settings.py`, `tests/test_camera_watch_alarm.py` (fake effects, nothing is called), `serve/tests/test_api_smarthome.py`.
