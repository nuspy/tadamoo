# Voice stack: security review

Scope: the voice stack on `feature/voice-implementation` compared with `master`, read from the committed HEAD (a clean export).
Nothing was run. Line numbers refer to that HEAD (34fcd135); each finding's Status line says what changed since. "Default config" means no
`--api-key` and no `--control-secret`, which are both off by default (`serve/config.py:484-490`).

## Top 5

1. **V-01 (Critical)**: in the default config, `/api/*` writes check only that the client is on loopback. A page of any website open in the
   person's browser can send simple cross-site POSTs to `127.0.0.1:7232`. The voice branch puts several high-impact actions behind that one
   check: the engines' Python path, the Telegram bot token, its allow-list and its permission level, meeting joins, and the models folder.
2. **V-02 (High)**: two HTTP routes store an arbitrary executable path as "the engines' Python", and another route runs it. Combined with V-01,
   this lets a website run a program on the PC.
3. **V-03 (High)**: the gateway WebSocket relay has no `Origin` check. For a loopback client with no key set, it adds the service token on the
   way through, so any website can open a fully authenticated gateway session and talk to the brain (harness tools at the configured level, and
   the personality's recalled notes).
4. **V-04 (High)**: through V-01, Telegram can be taken over: a website can set its own bot token, its own user id in the allow-list, and
   `mode: auto`. That gives a remote agent with tools.
5. **V-05 (Medium)**: Hugging Face voice sources are not pinned (`revision: "main"`, whole repositories). The SHA-256 is whatever HF reports at
   plan time, and some files are pickle checkpoints loaded with `torch.load` (once with `weights_only=False`).

## Findings

### V-01 Critical: cross-site requests reach the voice and Telegram writes in the default config
- Where: `serve/handler.py:342-361` (`_authorized` returns True when no API key is set), `:799` (`_write_secret` is skipped when
  `control_token` is empty), `:2437` `_voice_post`, `:2476` `_telegram_post`, `_personas_post` and `_rag_route`. The only gate is
  `settings.is_loopback`. There is no `Origin`, `Sec-Fetch-Site`, `Host` or `Content-Type` check; the body goes through `json.loads`
  whatever its type. `serve/tests/test_security.py` asserts on purpose that any `Host` is answered.
- Abuse: the person's browser is on loopback, so a web page they visit can send a `text/plain` POST, which needs no preflight. It cannot read
  the answer, but the change is made. The routes it reaches include `/api/voice/service/call` (the whole `voice_proxy` list: meeting join,
  calendar autojoin, engines' Python, training), `/api/voice/models-dir`, `/api/voice/meetings` (the autojoin master switch),
  `/api/telegram/*` and `/api/personas/*`. DNS rebinding also works, because `Host` is not checked: it gives same-origin access, so the page
  can read answers as well (for example pending call approvals and then approve them). Chromium's Local Network Access prompt reduces this in
  recent Chrome and Edge, but other browsers and older builds do not have it.
- Note: the trade-off is documented (`docs/windows-scripts.md`, the `--control-secret` paragraph), but the branch adds routes where it leads to code execution.
- Fix: for every `/api/*` write (and every `/api/voice/*` request), refuse a request whose `Origin` is present and not the server's own, or
  whose `Sec-Fetch-Site` is `cross-site`. Refuse a `Host` that is not a loopback name unless a key was presented. That is the check already in
  `serve/voice_compat.py:142-148`; move it into the handler. Alternatively, make `--control-secret` the default.
- Test: none for `/api/voice/*` or `/api/telegram/*` with a foreign `Origin` or `Host`.
- Status: fixed in 4ad18c2f. One origin guard (`serve/origin_guard.py`, [server security](../server-security.md)) runs before every route:
  a foreign `Origin`, or `Sec-Fetch-Site: cross-site` on a write, is refused, and without an API key so is a DNS name that is not an IP
  address, `localhost`, the PC's own name or a name in `server.allowed-hosts`. `/v1/*`, programs without these headers and a secret sent in
  a header are unchanged. `--control-secret` stays off by default. Tests: `serve/tests/test_origin_guard.py`, `test_security.py`.

### V-02 High: an HTTP-settable executable path, then run by a probe or check route
- Where: `serve/voice_proxy.py:101-105` `_train_python` and `:122-126` `_python_path` (they accept any string without control characters, up
  to 1000 or 520 characters), routed at `:199,203`. Service side: `voice/avatar_engines/setup_routes.py:74-84` and `pack.py:71-80`;
  `voice/avatar_training.py:280` and `avatar_engines/personalised.py:183-193`. The only check is "absolute path and the file exists".
  `personalised.py:215` runs it (`[python, "-c", PROBE_CODE, ...]`) from `POST /avatar/train/setup {probe:true}`, which needs no model. The
  check route (`setup_routes.py:46-72`) and training run it too.
- Abuse: with V-01 or DNS rebinding, a website stores a path to a program it controls (on Windows, a UNC path passes `is_file`) and then
  triggers the probe. The result is code execution as the user.
- Fix: do not take an executable path over HTTP at all; use the environment variable or a native file picker in the desktop app. If the
  route must stay, accept only a local drive (no UNC or `\\?\`), require the file name `python.exe` or `python`, keep the path only after the
  person confirms it in the UI, and gate the route behind V-01's fix.
- Test: `serve/tests/test_voice_avatar_proxy.py` checks the shape of the body only. No test refuses a UNC path or a non-Python file.
- Status: fixed in 885e8e19 (with V-01's guard). `voice/avatar_engines/python_path.py` keeps a path only when it names `python*` or `py`
  (`.exe`) on a local disk, exists after resolving links (a loop is refused) and, on POSIX, is not in a folder anyone may write in; a kept
  path that no longer passes is not used. The server refuses a network path or another name first. The probe runs only the kept path with
  fixed arguments. Still open: the path is set over HTTP without a confirmation shown on the PC.

### V-03 High: cross-site WebSocket hijacking of the voice gateway
- Where: `serve/handler.py:661-667`. A loopback client passes `_authorized` (no key) and `_local_or_device`, and `still_allowed=None`.
  `serve/voice_gateway_relay.py:62-86` then adds `Authorization: Bearer <service token>` upstream. No `Origin` header is checked or forwarded.
  `voice/callbridge/voice_gateway.py:245` treats the handshake as proof (`self.authed`).
- Abuse: browsers do not apply CORS to WebSockets. Any website can open `ws://127.0.0.1:7232/api/voice/gateway/ws`, send `auth` and then `text`
  turns, switch `brain` to `harness` and choose any `persona` slug. A harness turn runs at `brain_permission`, which can be `auto`
  (`voice/callbridge/brains.py:189-191`). A direct turn returns the personality's recalled notes and archive passages. The turns also feed
  persona learning, which can poison the profile (`tadamoo/persona_learning.py`). Four open sockets (`MAX_CLIENTS`) also lock real phones out.
- Fix: refuse the upgrade unless `Origin` is absent or same-origin (or the client came through the phone listener with a key), and require a
  key or the control secret for the loopback case too. Add an idle timeout.
- Test: `serve/tests/test_voice_gateway_relay.py` has no `Origin` case.
- Status: fixed in 4ad18c2f and ac5d5250. A browser always sends `Origin` on a WebSocket, so a foreign page is refused at the upgrade; the
  app (no `Origin`) and the server's own page connect. One client (a phone key, the master key or this PC) holds at most 2 of the 4
  places. Open: a program on this PC still connects without a key (it could already use every loopback route), and there is no idle
  timeout (the app keeps a quiet socket open on purpose). A harness turn of the voice runs at the server's level for the `voice` channel,
  which the voice cannot ask to raise ([permission levels](../permission-levels.md)).

### V-04 High: Telegram takeover through V-01
- Where: `serve/telegram_service.py:198-230`: `set_settings` takes `enabled`, `mode` (including `auto`) and `allowed` in one request, and
  `set_token` restarts the bot. Routes are at `serve/handler.py:2476-2497`.
- Abuse: cross-site POSTs set a bot token the attacker owns, their user id and `mode: auto`. The attacker's messages are then the person's own
  prompts (`tadamoo/telegram_bot.py:8`), at `auto`.
- Fix: V-01's fix. In addition, accept a token change, an allow-list addition or a raised level only with a confirmation shown on the PC
  (the pairing flow already exists).
- Test: `serve/tests/test_telegram_api.py:394` checks that the token is never shown, but nothing covers a cross-site write.
- Status: partly fixed in 4ad18c2f: a website can no longer make these writes. Telegram's level is the server's level of the `telegram`
  channel ([permission levels](../permission-levels.md)), and every Telegram message, also in a conversation moved there from the Chat, runs at
  most at it. Open: a confirmation on the PC for a new token, an allow-list addition or a raised level.

### V-05 Medium: unpinned Hugging Face sources and pickle loading
- Where: `serve/voice_catalog.py:102-104` (`revision: "main"`, `files=None` means the whole repository) and `serve/downloads.py`
  `_source_files`. The SHA-256 is HF's own value, read at plan time; `if f["sha256"]:` (`:670`) skips the check for non-LFS files.
  `voice/callbridge/engines/catalog.py:257` calls `torch.load(speakers_xtts.pth, weights_only=False)` when the voices are listed. Many
  `torch.load` calls without `weights_only` are in `voice/avatar/musetalk/**` and `voice/avatar_engines/vendor/**`, and `pickle.load` is used
  on cache files (`voice/avatar/avatar_worker.py:497-500`).
- Abuse: a change to, or compromise of, an upstream repository is downloaded and "verified" against its own hash, and then a pickle runs
  inside the voice service.
- Fix: pin each HF source to a commit with a fixed per-file SHA-256 table, as the engine packs already are (`_pack`). Use
  `weights_only=True` where a state dict is expected (the XTTS speakers file is a dict of tensors).
- Test: `serve/tests/test_voice_api.py:274` asserts that the commit is resolved; none asserts a pin.
- Status: partly fixed in fc8ad742. `speakers_xtts.pth` is loaded with `weights_only=True` (a file holding other objects is refused and
  only the cloned voices are listed). `serve/downloads.py` checks a file outside LFS against the git blob SHA-1 of the tree and does not
  plan a file with no hash. Pinning the catalog's sources to commits is handled in `serve/voice_catalog.py` separately. Not edited, as
  they are kept byte for byte: the `torch.load` calls without `weights_only` in `voice/avatar/musetalk/**` and
  `voice/avatar_engines/vendor/**` (they load the weights of the packs, which Ultralight and FeatherTalk check by SHA-256, MuseTalk not), and
  `pickle.load` of the avatar caches (`voice/avatar/avatar_worker.py:497-500`), which the app writes itself in the models folder.

### V-06 Medium: phone pairing token and the full environment passed to engine subprocesses
- Where: `voice/callbridge/models_store.py:178-185` `helper_env` copies all of `os.environ`, which includes `TADAMOO_PHONE_TOKEN`
  (`voice/service.py:36,139`) and any `HF_TOKEN`. `personalised.py:215` passes `{**os.environ}` to the user-chosen Python.
- Abuse: vendored third-party scripts, or the Python chosen in V-02, read the dialer's pairing token.
- Fix: build child environments from an allow-list (PATH, SYSTEMROOT, TEMP, CUDA_*, the offline variables, the models root).
- Test: none.
- Status: fixed in 955f2bae. `models_store.child_env` passes the system's, the toolkits' and the engines' own variables and drops every name
  holding TOKEN, SECRET, PASSW, CREDENTIAL, KEY or AUTH; `helper_env`, the engines Python's probe and espeak-ng use it. Other
  `subprocess` calls of the service that pass no `env` (ffmpeg and the like) still inherit the whole environment.

### V-07 Medium: meeting join and calendar autojoin depend on client booleans
- Where: `serve/voice_proxy.py:149-163` and `voice/meetings_service.py:132`. `rights_confirmed: true` is a field any caller sets. The
  autojoin master switch is written by `POST /api/voice/meetings`.
- Abuse: through V-01, the PC joins an attacker's Meet, Zoom or Teams meeting, with the person's display name and `on_behalf_of` and with
  STT listening. The platform allow-list (`adapter_for`) limits the targets.
- Fix: V-01's fix. Turning on the master switch should need a confirmation shown on the PC.
- Test: the shape of the body only.
- Status: partly fixed in 4ad18c2f (no cross-site join or switch). Open: a confirmation on the PC for the master switch and for
  `rights_confirmed`.

### V-08 Medium: Android device key in plain SharedPreferences and in cloud backup
- Where: `mobile/lib/src/settings.dart:15,55` (`_prefs.setString('key', ...)`).
  `mobile/android/app/src/main/res/xml/data_extraction_rules.xml` and `backup_rules.xml` explicitly include `FlutterSharedPreferences.xml` in
  cloud backup and device transfer; `allowBackup="true"`. This predates the branch, but the key now also opens the voice gateway.
- Abuse: anyone with access to the Google backup, or to a rooted device or an adb backup, gets a key that reaches the PC over Tailscale.
- Fix: store the key with `flutter_secure_storage` (Keystore) and leave it out of backups.
- Test: none.
- Status: fixed. 8bfe67ce set `allowBackup="false"` and excluded the preferences from cloud backup and device transfer. The key now lives in
  `flutter_secure_storage` 11.x (`mobile/lib/src/secret_store.dart`): AES-GCM with an RSA-OAEP key wrapped by the Android Keystore, minSdk 24
  (the plugin needs 23). The plugin's own `encryptedSharedPreferences` option is deprecated, so the default ciphers are used. A key an older
  version left in the preferences is written to the secure store, read back, then deleted from the preferences, once at start. When the secure
  store cannot be used the app keeps the key in the plain preferences, writes a log line and shows a warning under the key field on the
  Settings page; the next start with a working store moves it. Test: `mobile/test/secret_store_test.dart` (fake store).

### V-09 Low: the voice service compares its token in non-constant time
- Where: `voice/callbridge/control_server.py:101-104` (`==`). The gateway (`voice/gateway.py:113`) and `serve/voice_service.py`
  `accepts_token` use `hmac.compare_digest`. The service binds to loopback only (`voice/service.py:190-192`), and `/health` is open.
- Fix: use `hmac.compare_digest`. Test: none.
- Status: fixed in 029bd799 (`voice/tests/test_control_token.py`). The other token compares in `serve/` and `voice/` already used
  `compare_digest`; the remaining `==` compare plan tokens and stored hashes, not secrets a client sends.

### V-10 Low: `telegram_text_bridge` is an unauthenticated agent entry point
- Where: `voice/callbridge/telegram_text_bridge.py:60-70,119-124`. `POST /telegram/message` on `127.0.0.1:8790` has no token, and it uses
  `make_brain(cfg)`, which follows `brain_mode` and so may be the harness. It is started by hand only. Flask's `get_json` needs a JSON
  content type, so a simple cross-site POST does not parse; any local process can call it.
- Fix: delete it (the Telegram path is now `tadamoo/telegram_bot.py`), or require a token and force the direct brain.
- Status: closed in ab3693fd. Nothing started or imported it, so it is deleted together with its four config fields
  (`telegram_wrapper_*`, `telegram_bridge_*`); Telegram goes through `tadamoo/telegram_bot.py` only.

### V-11 Low: no block on premium-rate numbers, and a narrow emergency rule
- Where: `voice/callbridge/call_policy.py:61-75,288-333`. With `outgoing_approval: auto`, a `program` caller can dial any 6-15 digit number,
  including premium-rate prefixes. National forms outside the fixed set are not recognised as emergency numbers. Through the TaDaMoo port,
  `X-Call-Origin` is not forwarded (`serve/voice_compat.py:227-233`), so a program stays `program`. That part is correct.
- Fix: add a configurable deny-list of premium prefixes, and let `auto` apply only to numbers in the contacts.
- Test: `voice/tests/test_call_policy.py` covers emergency numbers; it has no premium case.
- Status: closed in 617865bd, with two switches the person owns. (1) `telephony.premium_prefixes`: a deny-list (IT 89x/144/166, US/CA 900/976,
  UK 09x/070/087x, FR 089x/0836 and the 118 directory services, DE 0900/0137/0190, satellite and international premium codes), editable
  in Settings > Voice; the agent and programs are refused with 403 `premium_number` in `manual` and `auto`; a call by hand is never limited;
  an empty list turns it off. It is a starting list, not every tariff in the world. (2) `telephony.auto_contacts_only` (off by default) with
  `telephony.contacts`: `auto` then approves only those numbers and any other asks. Left off, `auto` still lets programs dial any number
  outside the list at the person's own risk and cost, which docs/voice/telephony.md states. Emergency recognition now also covers a
  country code without `+` (`39112`), the two-digit French numbers after a code (`+33 17`), a switchboard prefix (`0112`, `9911`) and more
  helplines. `X-Call-Origin` stays dropped on TaDaMoo's port, so a program stays `program`; the person's phone gets its own channel
  (below). Tests: `voice/tests/test_call_policy.py`, `serve/tests/test_voice_telephony_settings.py`, `voice/tests/test_settings_bridge.py`.
- Phone origin, closed in eb064405: `POST /api/voice/phone/call` (`serve/voice_phone_call.py`) derives the origin from the channel. Only a
  request on the listener for phones with a key, and with the person's switch `telephony.phone_calls` on (off by default), reaches the
  service's call-by-hand route (origin `user`); a program on this PC, whatever key or `X-Call-Origin` it sends, is refused with
  403 `phone_only`. The header is neither read nor passed on. Risk left to the person: with the switch on, a stolen phone key can dial
  (premium numbers included, as for any call by hand) until the key is taken away in Settings > Network and access > Phones. Test:
  `serve/tests/test_voice_phone_call.py`. The Flutter app needs no change (no header); it has no call screen yet and only has to post
  that route with its key.

### V-12 Low: the service token is masked only in text answers
- Where: `serve/voice_compat.py:258-283` streams binary answers without masking. The service never puts the token in a binary answer
  today. Fix: none needed now; keep it in mind for new routes.
- Status: closed in 40e540fd. The streamed branch of `voice_compat._relay` goes through `_TokenGuard`, which holds back the last
  `len(token)-1` bytes of every chunk, so a token split between two chunks is caught too; an answer that carries the token is cut off (the
  connection closes short of its length) and logged, and a header value has the token replaced by `[hidden]`. A test serves the token in a
  binary body, across the 1 MiB chunk edge and in a header, tests the guard at every split point, and scans the module so that a new read
  path cannot stream around the guard (`serve/tests/test_voice_compat.py`).

### V-13 Info: provenance of the vendored code
- Ultralight and FeatherTalk: per-file SHA-256 is checked by `voice/tests/test_avatar_engine_vendor.py`. MuseTalk
  (`voice/avatar/musetalk/VENDORED.md`) names a commit but has no hash table or test, and is edited in place. Its scripts build shell
  commands with `os.system` (`scripts/inference.py:122-123`, `realtime_inference.py:297-303`); the app does not call them.
- `rtx_video_path` (`serve/voice_settings.py:378-380`) is an HTTP-settable DLL path that nothing loads yet; once it is loaded, it becomes V-02.
- Status: closed. MuseTalk has a per-file SHA-256 table in `VENDORED.md` and `voice/tests/test_avatar_musetalk_vendor.py` checks it (6c2fb1aa).
  The upstream blobs are not kept, since this copy is edited in place, so the table pins the committed state and a change is deliberate. The
  two scripts that call `os.system` carry a comment that the app never runs them, and the test fails if the app names them or if
  `os.system` appears in another file. Accepted: the scripts stay as upstream's command-line entry points.
- `rtx_video_path` (050f49b8): nothing loads it yet, so it is kept (the Settings page and the capability check use it) but held to a strict shape,
  on both sides of the settings: a drive or POSIX absolute path ending in `.dll` (no network, device or relative path, no control
  characters), a file that exists when it is set, and set only from this PC through `/api/voice/avatar` (a phone is refused, a website
  by the origin guard, which a test covers). When the SDK binding is written it must still go through V-02's rules.

## Claims in docs/voice checked
- "the token never leaves the server": holds for `voice_proxy`, `voice_compat` (textual answers) and the relay.
- "these routes answer this PC only / a page of another site may not use them" (`docs/voice/api.md:16`): at review time true for the
  `voice_compat` routes only. Since 4ad18c2f the origin guard covers `/api/voice/*`, `/api/telegram/*` and the gateway WebSocket too, and
  the page says where each refusal comes from.
- "a meeting's words never reach an agent": holds. `meetbot/speak.py:89-100`, `copilot.py` and `analysis.py:41` force the direct brain and
  fence the text.
- "a call to an emergency number is refused for every origin": no longer a rule; an emergency number is approved by itself for every origin, and the camera watch
  (`alarm`) also places the numbers of `call_alarm_numbers` by itself.
