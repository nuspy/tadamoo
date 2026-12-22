# Galaxy Watch (Wear OS)

The watch is a microphone and a speaker. The phone carries the voice between the watch and the PC and recognises, reads and decides nothing: the speech
recognition, the brain and the speech synthesis are the PC's (`gateway.md`), as for the Avatar tab. The phone's processor does no audio work: it copies
bytes.

```
watch  mic ──PCM16 16 kHz──▶ phone ──WebSocket──▶ PC voice gateway (STT, brain, TTS)
watch  speaker ◀──PCM16 24 kHz── phone ◀──WebSocket── PC
        Wearable channel  /tadamoo/voice         GET /api/voice/gateway/ws, the phone's key
```

## The parts

| What | Where |
|---|---|
| Frames of the channel, and what the phone does between the watch and the gateway | `mobile/wear_shared/` (compiled into both apps) |
| The watch app: microphone, speaker, one round button, a foreground service | `mobile/wear/` |
| The phone's service (foreground, `connectedDevice`), the key store and the channel to Flutter | `mobile/android/.../WatchRelayService.kt`, `WatchConfig.kt`, `WatchChannel.kt` |
| The switch and the state line in Settings | `mobile/lib/src/watch_link.dart` |

The watch app has the **same package** as the phone app (`app.basalt.basalt_mobile`) and is signed with the **same key**: the Wearable channel reaches
only the app of the same package and key on the other side. Both are signed with the debug key of the PC that builds them.

## Setting up

1. Phone: *Settings > Watch link* on. A notification stays while it is on (Android requires it for a service that runs with the screen off); *Turn off*
   in the notification does the same as the switch. The address and the key are the ones of the rest of the app; the key is kept encrypted with a key of
   the Android Keystore.
2. Watch: build and install `mobile/wear` (below), open **TaDaMoo**, allow the microphone.
3. The PC: the voice service is running and the voice loaded (Models > Voice services), phones turned on in Settings > Network and access, and
   Tailscale on the phone, as for the Avatar tab.

```
cd mobile/wear
gradlew.bat :app:assembleRelease      # app/build/outputs/apk/release/app-release.apk
adb connect <watch address:port>      # watch: Settings > Developer options > Wireless debugging
adb -s <watch> install -r app/build/outputs/apk/release/app-release.apk
```

`gradlew :app:testDebugUnitTest` runs the tests of the frames and of the phone's relay on the JVM.

## Using it

- **Tap** the button: the microphone is on; tap again to send. **Hold** it (half a second or more): you speak while you hold it, and letting go sends.
- While the PC thinks or speaks, a tap stops the reply (`interrupt`); the next tap starts a new turn.
- The button is blue (ready), red (listening), amber (thinking), green (speaking), orange (something is wrong, and the line under it says what).
- Under the button: what you said and the answer as it comes (400 characters at most). The Avatar tab's choices (the language, Direct or Harness, the
  personality) are the ones the phone's settings hold; the watch has none of its own.
- The watch leaves the link 15 seconds after the app leaves the screen when nothing is being said. The phone drops the gateway 30 seconds after the
  watch is gone.

## The channel

One Wearable channel, path `/tadamoo/voice`, opened by the watch. A frame is one type byte, a 3-byte big-endian length (at most 65536) and the payload.

| Type | Direction | Payload |
|---|---|---|
| `0x01` HELLO | watch → phone | `{"lang":"it"}`; the phone answers with STATE and opens the gateway |
| `0x02` TALK | watch → phone | `{"lang":"it"}`; a turn begins (`start`, mode hold, 16 kHz) |
| `0x03` MIC | watch → phone | PCM16 little-endian mono, 50 ms per frame; forwarded only during a turn |
| `0x04` STOP | watch → phone | the turn ends (`end`) |
| `0x05` INTERRUPT | watch → phone | stop the reply |
| `0x10` STATE | phone → watch | `{"link":"offline\|connecting\|ready","phase":"idle\|listening\|thinking\|speaking","voice":bool,"problem":""}` |
| `0x11` SPEECH_START | phone → watch | `{"rate":24000}` |
| `0x12` SPEECH | phone → watch | PCM16 at that rate, at most 16 KiB per frame |
| `0x13` SPEECH_END | phone → watch | |
| `0x14` FLUSH | phone → watch | drop what the speaker holds (interrupt, a new turn, a reply that was replaced) |
| `0x15` DUCK | phone → watch | `{"level":0.3}`: the PC asks for a lower voice |
| `0x16` TEXT | phone → watch | `{"who":"you\|reply","text":"...","delta":bool}` |

To the gateway the phone is `device: "watch"` with no `render_modes`, so the PC sends the voice and no avatar. The messages are those of
`gateway.md`; the states follow `mobile/lib/src/gateway_client.dart`. `problem` is `gateway_offline`, `voice_not_loaded`, `unauthorized`, `no_server`,
`no_phone`, `phone_silent` (the watch got no STATE in 5 seconds: the phone's switch is off), `mic_denied`, `mic_failed`, or the gateway's own error code.
An error about drawing the avatar is not the watch's business and is not shown.

## Limits

- Raw PCM: about 32 KB/s up and 48 KB/s down. A Bluetooth link between the watch and the phone is expected to carry it; how it behaves on a weak
  link (the speaker running dry) is not measured.
- Push to talk only. The microphone is not open while the PC speaks, so the watch does not hear the avatar: there is no speaking over it.
- One watch at a time (a second channel replaces the first). The phone's key allows two gateway connections: the watch and the Avatar tab.
- Not run on a watch yet: the frames and the relay are tested on the JVM, the Dart side with a fake channel, the apps compile.
