"""The camera watch: reads the cameras of Settings > Smart Home, notices motion and people, records and sends the video, and runs the alarm.

`settings.py` is the one file both the Settings page and the watch read (`smarthome.json` in the user data folder); `runner.py` is the
program that stays running (`python -m tadamoo.camera_watch`) and writes its state to `camera_watch_status.json` next to it.
"""
