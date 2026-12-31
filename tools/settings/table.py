"""What the settings dictionary holds: one group for each route of the server that keeps settings, one line for each setting.

A line is `key ; kind ; label ; tags`.
  key    the path of the value in what GET answers (after `base`), with dots
  kind   b (true or false) | i LO HI (whole number) | f LO HI (number) | e A,B,C (one of) | t MAX (text) | l (list) | j (object); `*` for an open end
  label  a key of serve/web/i18n.js (its name and its help, in English and Italian), or `=English name|Italian name|what it does`
  tags   words to find it by, besides the group's own
The defaults, the file that keeps the value and the key in it are measured on a real server by tools/settings/measure.py."""
from __future__ import annotations

GROUPS: list = []


def group(id, title, read, post, body, where, applies, lines, base="", who="agent", tags="", only=""):
    """who: agent (changed at the person's word) | ask (the person confirms each time) | person (only the person, in the page).
    body: the JSON sent, with "$K" the key, "$V" the value, "$NEST" the value under its whole path, "$DOC" the whole document read again with the value in it."""
    GROUPS.append({"id": id, "title": title, "read": read, "post": post, "body": body, "where": where, "applies": applies, "base": base, "who": who,
                   "tags": tags.split(), "lines": [ln.strip() for ln in lines.strip().splitlines() if ln.strip()]})


NOW, NEW, NEXT_VOICE, RESTART, LOAD = ("at once", "from the next conversation", "from the next voice session or call", "when the server is started again",
                                       "when the model is loaded again with that profile")

group("chat", "Inference settings of the conversations", "PRESET", "PRESET", "PRESET", "Settings > Assistant > Starting values of the conversations; the settings panel of the Chat",
      "in new conversations and in the open ones that follow that preset; with target `conversation` only in this one, from its next message", """
system ; t 200000 ; cs.system ; prompt instructions istruzioni
effort ; e none,low,medium,high ; cs.effort ; thinking reasoning ragionamento pensiero
temperature ; f 0 2 ; cs.temperature ; sampling creativity creatività
top_p ; f 0.01 1 ; =Top-p|Top-p|Only the most likely tokens that together reach this probability are candidates. Lower is safer and more repetitive. ; sampling
top_k ; i 1 64 ; cs.top_k ; sampling
min_p ; f 0 1 ; =Min-p|Min-p|Leaves out the tokens less likely than this share of the most likely one. 0 is off. ; sampling
repetition_penalty ; f 0.01 3 ; cs.repetition_penalty ; sampling repetition ripetizioni
presence_penalty ; f 0 2 ; =Presence penalty|Penalità di presenza|Makes a word that already appeared less likely, once, however often it appeared. 0 is off. ; sampling repetition
frequency_penalty ; f 0 2 ; =Frequency penalty|Penalità di frequenza|Makes a word less likely each time it appears again. 0 is off. ; sampling repetition
penalty_last_n ; i 1 8192 ; cs.penalty_last_n ; sampling repetition
seed ; i 1 2147483647 ; cs.seed ; sampling random
end_turn_bias ; f -20 0 ; cs.end_turn_bias ; sampling
reasoning_budget_tokens ; i -1 * ; cs.budget ; thinking limit
max_tokens ; i -1 * ; cs.max_tokens ; limit length lunghezza
max_answer_tokens ; i -1 * ; cs.max_answer_tokens ; limit length lunghezza short corto
auto_continue ; i 0 20 ; cs.auto_continue ; limit continue
max_turns ; i -1 * ; cs.max_turns ; agent limit steps passi
words_per_token ; i 10 200 ; cs.words_per_token ; language length
stop ; l ; cs.stop ; sampling
policy ; e stop,rolling,compact ; =When the context is full|Quando il contesto è pieno|stop: a message that does not fit is refused. rolling: the oldest turns are left out. compact: the model summarizes the middle turns. ; context compaction compattazione
threshold ; i 30 100 ; =Compact at (% of context)|Compatta al (% del contesto)|The share of the context at which old tool results are masked and older turns are folded into a summary. ; context compaction
format ; e text,json_object,json_schema ; =Structured output|Uscita strutturata|The form the answer is held to. json_schema needs `chat.schema`. ; json
schema ; t 200000 ; =JSON Schema|Schema JSON|The schema an answer in json_schema form follows; its root is an object schema. ; json
schema_name ; t 64 ; =Schema name|Nome dello schema|The name sent with the schema. ; json
retries ; i 0 5 ; cs.retries ; json
cold_tools ; b ; cold.on+cold.help ; tools strumenti
frequent_tools ; b ; frequent.on+frequent.help ; tools strumenti
code_mode ; b ; codemode.on+codemode.help ; tools script
abstract_on ; b ; abs.on+abs.help ; context record
abstract_keep ; i 1 20 ; abs.keep+abs.help ; context record
code_keep ; i 3 5 ; abs.codekeep+abs.codehelp ; context code
show_reasoning ; e full,compact,absent ; cs.show_reasoning ; display vista
show_tooling ; e full,compact,absent ; cs.show_tooling ; display vista
images ; e very_low,low,normal,high,very_high,highest ; =Pictures in the answers|Immagini nelle risposte|How readily the assistant puts pictures in its answers. ; display visual
charts ; e very_low,low,normal,high,very_high,highest ; =Charts in the answers|Grafici nelle risposte|How readily the assistant puts charts and diagrams in its answers. ; display visual
context_patterns ; j ; =Context patterns|Schemi del contesto|How the context is kept useful: injection, rewriting, pruning, summarizing and the others, each with its strategy. GET /api/context/patterns lists them with what each does. ; context memory
""", tags="inference inferenza conversation chat")

group("chat_access", "What a new conversation may reach", "PRESET", "PRESET", "PRESET", "The settings panel of the Chat", "in new conversations and in the open ones that follow that preset; with target `conversation` only in this one, from its next message", """
autonomy ; e plan,read_only,default,auto ; =Permission level of the preset|Livello di permesso del preset|The level a conversation made with this preset starts with. plan: only plans. read_only: asks before anything that changes something. default: asks before what cannot be undone. auto: never asks. ; permission permesso autonomy autonomia security
reader_override ; e none,firecrawl,playwright,openwebsearch ; =Page reader of the preset|Lettore di pagine del preset|Another page reader than web_search.reader, for these conversations; its id, or null for the general one. ; web reader lettore
browser_override ; e agent-browser,tadamoo ; =Browser of the preset|Browser del preset|Another browser program for these conversations; its id, or null for the general one. ; web browser
darkweb ; b ; =Dark web in the preset|Dark web nel preset|Whether these conversations may use the dark web tools (the general switch is darkweb.darkweb). ; darkweb tor onion
darkweb_search ; b ; =Dark web search in the preset|Ricerca dark web nel preset|Searching onion sites, for these conversations. ; darkweb tor onion
darkweb_read ; b ; =Dark web reading in the preset|Lettura dark web nel preset|Reading onion pages, for these conversations. ; darkweb tor onion
darkweb_watches ; b ; =Dark web watches in the preset|Sorveglianze dark web nel preset|Watching onion pages for changes, for these conversations. ; darkweb tor onion
darkweb_leaks ; b ; =Leak archives in the preset|Archivi di fughe di dati nel preset|Looking in the archives of leaked data, for these conversations. ; darkweb tor onion
darkweb_navigation ; e default,own,agent-browser ; =Dark web browser of the preset|Browser dark web del preset|Which browser opens onion pages, for these conversations. ; darkweb tor onion
""", who="ask", tags="inference conversation chat preset")

group("chat_billion", "Billion Context in a preset", "PRESET", "PRESET", "PRESET", "The settings panel of the Chat > Billion Context", "in new conversations and in the open ones that follow that preset; with target `conversation` only in this one, from its next message", """
billion_on ; b ; bc.on ; long lungo
billion_compress ; b ; bc.compress ; compress comprimere
billion_port ; i 1024 65535 ; bc.port ; port porta
""", tags="inference context contesto preset billion")

group("function", "How long each small job thinks", "PRESET", "PRESET", "PRESET", "Settings > Assistant > Starting values of the conversations > Functions", "in new conversations and in the open ones that follow that preset; with target `conversation` only in this one, from its next message", "@functions",
      tags="inference thinking functions funzioni reasoning")

group("load", "How a model is loaded (load profiles of the local engine)", "PROFILE", "PROFILE", "PROFILE", "Models > the engine's tab (the Loader)", LOAD, "@loader", tags="load caricamento model modello engine motore profile preset")

group("strata", "How a model is loaded by Strata (RTX 20, 30, 40, AMD, Intel, Apple)", "STRATA", "STRATA", "STRATA", "Models > Strata", LOAD, """
max_context ; i 1 * ; eng.c.max_context ; context contesto
kv ; e fp16,int8,q4_0,k8v4 ; eng.c.kv ; cache kv
spec ; i 0 * ; eng.c.spec ; speed velocità
mtp ; i 0 * ; eng.c.mtp ; speed velocità
expert_cache ; i 0 * ; eng.c.expert_cache ; vram experts esperti
vram_reserve ; i 0 * ; eng.c.vram_reserve ; vram
vram_elastic ; e on,off ; eng.c.vram_elastic ; vram elastic elastica
side_context ; i 0 * ; eng.c.side_context ; technical tecnica
parallel ; i 0 * ; eng.c.parallel ; slots
""", tags="load caricamento model modello engine motore profile strata")

group("load_profile", "The load profiles and the inference presets themselves", "/api/profiles", "/api/profiles", '"$V"', "Models > the engine's tab, Load profile; the settings panel of the Chat, Preset", NOW, """
default ; j ; =Default load profile|Profilo di caricamento predefinito|The profile used at start: {"action": "default", "name": NAME}. ; default predefinito
rename ; j ; =Rename a profile or a preset|Rinomina un profilo o un preset|{"action": "rename", "kind": "load" or "inference", "name": OLD, "new_name": NEW}. ; rename
delete ; j ; =Delete a profile or a preset|Elimina un profilo o un preset|{"action": "delete", "kind": "load" or "inference", "name": NAME}. Cannot be undone. ; delete elimina
""", who="ask", tags="load inference profile preset profilo")

group("engine_switch", "Changing the model that is loaded", "", "", "", "Models", NOW, "", tags="load model modello switch cambia")

group("voice.brain", "Who answers when the person speaks", "/api/voice/brain", "/api/voice/brain", '{"$K": "$V"}', "Voice > Who answers", NEXT_VOICE, """
mode ; e direct,harness,auto ; =Brain|Cervello|direct: a fast chat with the loaded model, no tools. harness: the TaDaMoo agent, with permissions and tools. auto: a small decision model sends each request to one of the two. ; agent agente
persona ; t 61 ; =Personality of the voice|Personalità della voce|The personality the voice speaks as: its slug (GET /api/personas), or empty for none. ; personality personalità
workspace ; t 500 ; =Folder the voice's agent works in|Cartella in cui lavora l'agente della voce|The folder of the agent when the voice uses it; empty is the Chat's own folder. ; folder cartella !ask
hotkeys ; b ; vt.hotkeys ; keyboard tasti
archives ; l ; =Knowledge archives of the voice|Archivi di conoscenza della voce|Ids of the archives the voice may search, at most 20. ; knowledge rag
effort ; e ,none,minimal,low,medium,high,xhigh,max ; vt.effort ; thinking reasoning
turn_pause_s ; f 0.8 5 ; vt.pause ; duplex pause pausa
tts_first_s ; f 1 10 ; vt.first ; tts speed
tts_piece_max_s ; f 5 60 ; vt.piecemax ; tts
""", tags="voice voce")

group("voice.model", "Which model each voice function uses", "/api/voice/functions", "/api/voice/select", '{"service": "$K", "model": "$V"}', "Models > Voice services", "when the function is loaded again", """
stt ; @stt ; =Speech recognition model|Modello di riconoscimento vocale|The id of the model that turns speech into text; GET /api/voice/models lists the ids and which are installed. ; stt recognition riconoscimento
tts ; @tts ; =Speech synthesis model|Modello di sintesi vocale|The id of the model that speaks; GET /api/voice/models lists the ids and which are installed. ; tts synthesis sintesi kokoro qwen xtts
avatar ; @avatar ; =Avatar model|Modello dell'avatar|The id of the model that draws the talking face. ; avatar
""", base="functions[id].model", tags="voice voce model modello load")

group("voice.folder", "Where the voice models are", "/api/voice/models", "/api/voice/models-dir", '{"path": "$V"}', "Models > Voice services", "when the voice functions are loaded again", """
models_dir ; t 500 ; vo.dir.label ; folder cartella disk disco
""", who="ask", tags="voice voce model modelli")

group("voice.enabled", "Which voice functions are wanted in memory", "/api/voice/functions", "/api/voice/enabled", '{"service": "$K", "enabled": "$V"}', "Models > Voice services", "with the next load", """
stt ; b ; =Speech recognition on|Riconoscimento vocale attivo|Load the speech recognition with the model. ; stt
tts ; b ; =Speech synthesis on|Sintesi vocale attiva|Load the speech synthesis with the model. ; tts
avatar ; b ; =Avatar on|Avatar attivo|Load the avatar with the model, or when it is asked for (voice.load_mode.avatar). ; avatar
""", base="functions[id].on", tags="voice voce load caricamento")

group("voice.load_mode", "When a voice function is loaded", "/api/voice/functions", "/api/voice/load-mode", '{"service": "$K", "mode": "$V"}', "Models > Voice services", "with the next load", """
avatar ; e at_load,on_request ; =When the avatar is loaded|Quando si carica l'avatar|at_load: with the model. on_request: when it is first needed, and unloaded after voice.avatar.idle_unload_s. ; avatar vram
""", base="functions[id].load", tags="voice voce load caricamento")

group("voice.device", "Where each voice function runs", "/api/voice/functions", "/api/voice/placement", '{"service": "$K", "device": "$V", "memory": "$=functions[id=$K].memory"}', "Models > Voice services", "when the function is loaded again", """
stt ; t 8 ; =Device of the speech recognition|Dispositivo del riconoscimento vocale|auto, cpu or cuda:N (the graphics card number N). For cpu, first set voice.memory of the same function to ram. ; stt gpu cpu
tts ; t 8 ; =Device of the speech synthesis|Dispositivo della sintesi vocale|auto, cpu or cuda:N (the graphics card number N). For cpu, first set voice.memory of the same function to ram. ; tts gpu cpu
avatar ; t 8 ; =Device of the avatar|Dispositivo dell'avatar|auto, cpu or cuda:N (the graphics card number N). For cpu, first set voice.memory of the same function to ram. ; avatar gpu
""", base="functions[id].device", tags="voice voce device dispositivo vram")

group("voice.memory", "Which memory keeps each voice function", "/api/voice/functions", "/api/voice/placement", '{"service": "$K", "device": "$=functions[id=$K].device", "memory": "$V"}', "Models > Voice services", "when the function is loaded again", """
stt ; e vram,ram ; =Memory of the speech recognition|Memoria del riconoscimento vocale|vram: always ready on the card. ram: kept in RAM and moved to the card when used. ; stt
tts ; e vram,ram ; =Memory of the speech synthesis|Memoria della sintesi vocale|vram: always ready on the card. ram: kept in RAM and moved to the card when used. ; tts
avatar ; e vram,ram ; =Memory of the avatar|Memoria dell'avatar|vram: always ready on the card. ram: kept in RAM and moved to the card when used. ; avatar
""", base="functions[id].memory", tags="voice voce memory memoria vram ram")

group("voice.reading", "How each speech engine reads", "/api/voice/speech-params", "/api/voice/speech-params", '{"engine": "$ENGINE", "values": "$VALUES"}', "Voice > Reading voices", "from the next sentence, or when the engine is loaded again", "@speech", tags="voice voce tts synthesis sintesi")

group("voice.zonos3", "ZONOS3-Mini: pace", "/api/voice/zonos3", "/api/voice/zonos3", '{"$K": "$V"}', "Voice > Reading voices", "from the next sentence", """
rate ; f 0.7 1.6 ; =Speaking rate of ZONOS3|Ritmo di ZONOS3|How fast the voice is generated; 1 is the voice's own pace. ; speed velocità
speed ; f 0.7 1.5 ; =Playback speed of ZONOS3|Velocità di riproduzione di ZONOS3|How fast the sound made is played. ; speed velocità
""", tags="voice voce tts zonos")

group("voice.clone", "Cloning a voice", "/api/voice/clone-engine", "/api/voice/clone-engine", '{"$K": "$V"}', "Settings > Voice > Cloning voices", NOW, """
engine ; e xtts,qwen3tts,zonos3,zonos3full ; =Engine that clones a voice|Motore che clona una voce|The speech engine a new cloned voice is made with. ; clone clonare
""", tags="voice voce tts")

group("voice.language", "Language the voice speaks", "/api/voice/language", "/api/voice/language", '{"$K": "$V"}', "Voice > Spoken language", NEXT_VOICE, """
follow ; b ; vlg.follow ; automatic automatico
enabled ; l ; =Languages the voice may use|Lingue che la voce può usare|A list of codes among it, en, fr, de, es, pt, ja, zh, hi, hu, ru, nl, pl, tr, ko, ar, cs; at least one, at most 16. ; languages lingue
threshold ; f 0.5 0.99 ; =Confidence needed to change language|Sicurezza necessaria per cambiare lingua|How sure the recognizer must be before the voice changes language (0.8 is 80%). ; confidence
short_s ; f 0.5 5 ; vlg.short ; seconds
voices ; j ; =Voice of each language|Voce di ogni lingua|{"fr": NAME, ...}: the voice of the selected speech engine used when the assistant speaks that language. The whole object is replaced. ; voices voci
""", tags="voice voce language lingua")

group("voice.interruptions", "Speaking over the avatar", "/api/voice/interruptions", "/api/voice/interruptions", '{"$K": "$V"}', "Voice > Speaking over the avatar", NEXT_VOICE, """
enabled ; b ; vi.enabled ; interrupt interrompere
judge_timeout_ms ; i 200 5000 ; vi.timeout ; time
duck_level ; f 0 0.9 ; =Voice while the person speaks|Voce mentre la persona parla|The share of its normal volume the avatar's voice is lowered to while the person speaks (0.3 is 30%). ; volume
resume_offer ; b ; vi.offer ; resume riprendere
duck_min_voice_s ; f 0.05 2 ; vi.duck_min_voice_s ; seconds
interrupt_min_voice_s ; f 0 3 ; vi.interrupt_min_voice_s ; seconds
duck_release_s ; f 0.5 10 ; vi.duck_release_s ; seconds
smart_turn ; b ; vi.smart_turn ; turn
""", tags="voice voce interruption interruzione")

group("voice.dictation", "Dictation", "/api/voice/dictation", "/api/voice/dictation", '{"$K": "$V"}', "Voice > Dictation", NOW, """
enabled ; b ; vd.enabled ; dictation dettatura
hotkey ; t 40 ; vd.hotkey ; keyboard tasto
""", tags="voice voce stt dictation dettatura")

group("voice.stt_client", "Speech recognition of the page and of the phones", "/api/voice/stt-clients", "/api/voice/stt-clients", '{"$K": "$V"}', "Voice > Speech recognition", "when the page or the app is opened again", """
web ; e cohere ; =Recognition of the web page|Riconoscimento della pagina web|The engine the web page recognizes speech with. ; browser
android ; e cohere,system ; =Recognition of the Android app|Riconoscimento dell'app Android|cohere: TaDaMoo's own model on the phone. system: the phone's recognizer. ; android phone telefono
ios ; e cohere,system ; =Recognition of the iPhone app|Riconoscimento dell'app iPhone|cohere: TaDaMoo's own model on the phone. system: the phone's recognizer. ; iphone phone telefono
""", tags="voice voce stt recognition riconoscimento")

group("voice.custom_words", "Words the recognition should know", "/api/voice/custom-words", "/api/voice/custom-words", '{"$K": "$V"}', "Voice > Dictation", NOW, """
words ; l ; =Custom words|Parole personali|Names and words the recognition gets wrong, as a list of single words without spaces, each up to 50 characters. The whole list is replaced. ; vocabulary vocabolario names nomi
""", tags="voice voce stt")

group("voice.wake", "Wake phrase", "/api/voice/wake", "/api/voice/wake", '{"$K": "$V"}', "Voice > Wake phrase", NOW, """
action ; e off,voice,avatar ; vw.action ; wake sveglia
phrase ; t 40 ; vw.phrase ; wake
owner_only ; b ; vw.owner ; security sicurezza
generic ; b ; vw.generic ; training
sensitivity ; f 0.05 0.95 ; vw.sens ; wake
idle_s ; i 5 600 ; vw.idle ; silence silenzio
duplex ; e full,half ; vw.duplex ; duplex
""", tags="voice voce wake phrase frase")

group("voice.avatar", "Avatar", "/api/voice/avatar", "/api/voice/avatar", "$NEST", "Voice > Avatar", "when the avatar is loaded again", """
virtual_camera ; b ; va.cam.label ; camera videocamera
idle_unload_s ; i 30 86400 ; =Unload the avatar after (seconds idle)|Scarica l'avatar dopo (secondi inattivo)|For an avatar loaded on request: how long it stays in memory with nobody using it. ; vram memory
fps_hint ; i 5 60 ; =Frames a second of the avatar|Fotogrammi al secondo dell'avatar|How many frames a second the avatar is made for. ; fps
engines.pc ; e visemes,wav2lip_gan96,wav2lip_v288,ultralight,feathertalk,musetalk_15,sadtalker,er_nerf ; =Avatar engine on the PC|Motore dell'avatar sul PC|What draws the avatar shown on this PC (musetalk_15 by default). ; engine
engines.web ; e visemes,wav2lip_gan96,wav2lip_v288,ultralight,feathertalk,musetalk_15 ; =Avatar engine of the page|Motore dell'avatar nella pagina|What draws the avatar in the browser (visemes by default). ; engine browser
engines.android ; e visemes,wav2lip_gan96,ultralight,feathertalk ; =Avatar engine on Android|Motore dell'avatar su Android|What draws the avatar on the phone (wav2lip_gan96 by default). ; engine phone
resolution.pc ; e 96,144,160,192,240,256,288,384,480,512,720 ; =Avatar size on the PC|Dimensione dell'avatar sul PC|Height in pixels. Each engine draws only at its own sizes: musetalk_15 at 256, 384, 480, 720; visemes at 96, 144, 192, 240, 288, 384, 480; wav2lip_gan96 at 96, 144, 192, 288, 384, 480. ; size
resolution.web ; e 96,144,160,192,240,256,288,384,480,512,720 ; =Avatar size in the page|Dimensione dell'avatar nella pagina|Height in pixels. Each engine draws only at its own sizes: musetalk_15 at 256, 384, 480, 720; visemes at 96, 144, 192, 240, 288, 384, 480; wav2lip_gan96 at 96, 144, 192, 288, 384, 480. ; size
resolution.android ; e 96,144,160,192,240,256,288,384,480,512,720 ; =Avatar size on Android|Dimensione dell'avatar su Android|Height in pixels. Each engine draws only at its own sizes: musetalk_15 at 256, 384, 480, 720; visemes at 96, 144, 192, 240, 288, 384, 480; wav2lip_gan96 at 96, 144, 192, 288, 384, 480. ; size
enhance.upscale ; e none,basic,rtx_video ; ae.up.title ; quality upscale
enhance.scale ; e 1.5,2,3,4 ; ae.scale ; quality upscale
enhance.interpolate ; e none,basic ; ae.in.title ; fps
enhance.factor ; i 2 3 ; ae.factor ; fps
enhance.worker_fps_cap ; i 0 60 ; ae.fpscap ; fps limit
enhance.worker_height_cap ; i 0 2160 ; ae.hcap ; size limit
enhance.rtx_video_path ; t 400 ; ae.sdk ; file !ask
""", tags="voice voce avatar")

group("phone", "Phone calls", "/api/voice/telephony", "/api/voice/telephony", '{"$K": "$V"}', "Voice and avatar > Phone calls", "from the next call; a change of the line when the voice service starts again", """
transport ; e off,auto,gsm,android ; vo.tel.transport ; line linea modem bluetooth
outgoing_approval ; e manual,auto ; vo.tel.approval ; approval permission permesso
auto_contacts_only ; b ; vo.tel.contacts.only ; approval contacts contatti
call_intro ; e ai,ai_behalf,name,none ; vo.tel.opening ; greeting saluto
ai_name ; t 80 ; =Name the assistant gives itself on a call|Nome con cui l'assistente si presenta al telefono|Empty: the name of the personality. ; name nome
on_behalf_of ; t 80 ; vo.tel.behalf ; name nome
incoming_auto_answer ; b ; vo.tel.answer ; incoming entrata answer rispondere
answer_after_rings ; i 1 10 ; vo.tel.rings ; incoming squilli
phone_calls ; b ; vo.tel.phone ; phone app
premium_prefixes ; l ; vo.tel.premium ; cost costo numbers numeri
android_control ; e auto,adb,app ; vo.tel.control ; android
adb_address ; t 80 ; vo.tel.adb ; android
bluetooth_radio ; t 20 ; vo.tel.bt ; bluetooth
bluetooth_phone ; t 17 ; vo.tel.btphone ; bluetooth
archives ; l ; va.calls.label ; knowledge rag
""", who="ask", tags="phone telefono calls chiamate telephony telefonia")

group("calls", "How calls are answered", "/api/voice/calls", "/api/voice/calls", "$NEST", "Voice and avatar > How calls are answered", "from the next call", """
persona ; t 61 ; vc.persona ; personality personalità
default_persona.name ; t 40 ; vc.default.name ; name nome
speak_first ; e agent,callee ; vc.first ; greeting saluto
brain.mode ; e ,direct,harness ; vc.brain ; agent agente
brain.effort ; e ,none,minimal,low,medium,high,xhigh,max ; vc.effort ; thinking
brain.tools ; l ; vc.tools ; calendar calendario
voice.engine ; t 40 ; vc.voice.engine ; tts
voice.name ; t 80 ; =Voice for calls|Voce delle chiamate|The name of a voice of the engine; empty is the Voice's own. ; tts
duplex ; e ,full,half ; =Duplex of calls|Duplex delle chiamate|full: the other side can speak over the assistant. half: one at a time. Empty: as the Voice. ; duplex
closing_seconds ; i 3 60 ; vc.closing ; goodbye saluto
listen ; e ,local,cloud ; =Speech recognition for calls|Riconoscimento vocale delle chiamate|local: on this PC. cloud: the audio of the other side goes to the provider chosen. Empty: as the Voice. ; stt cloud privacy !ask
cloud.tts ; t 80 ; =Cloud provider that speaks|Provider cloud che parla|The provider of Models > Providers that speaks on calls. ; cloud tts !ask
cloud.stt ; t 80 ; =Cloud provider that listens|Provider cloud che ascolta|The provider of Models > Providers that recognizes speech on calls. ; cloud stt !ask
interruptions.same ; b ; vc.over.same ; interruption
language.same ; b ; vc.lang.same ; language lingua
""", tags="phone telefono calls chiamate voice voce")

group("meetings", "Meetings and the copilot", "/api/voice/meetings", "/api/voice/meetings", '{"$K": "$V"}', "Voice and avatar > Meetings and video calls", "from the next meeting", """
speak ; b ; vm.set.speak ; speak parlare
proactive ; b ; vm.set.proactive ; speak parlare
camera ; b ; vm.set.camera ; avatar camera
consent_mode ; e window,explicit ; vm.mode ; consent consenso privacy
consent_window_s ; i 20 300 ; vm.window ; consent consenso
on_behalf_of ; t 80 ; vm.set.behalf ; name nome
display_name ; t 40 ; vm.set.name ; name nome
wake_phrase ; t 40 ; vm.set.wake ; name nome
virtual_mic ; t 80 ; vm.set.mic ; audio
private_output ; t 80 ; vm.set.private ; audio
autojoin ; b ; vm.set.autojoin ; calendar calendario
allow_programs_join ; b ; =Programs may bring the assistant in|I programmi possono far entrare l'assistente|Lets a program with the server's key start a meeting without the person's question. ; security sicurezza
copilot_replies ; i 1 6 ; vm.set.replies ; copilot suggestions suggerimenti
copilot_audio_reply ; b ; vm.set.audio ; copilot
copilot_hide_from_capture ; b ; vm.set.hide ; copilot privacy
copilot_hear_me ; b ; vm.set.hearme ; copilot
copilot_context ; t 20000 ; vm.set.context ; copilot
archives ; l ; va.meet.label ; knowledge rag
copilot_archives ; l ; va.cop.label ; copilot knowledge rag
""", who="ask", tags="meetings riunioni meet teams zoom")

group("permission", "What the agent may do without asking, by channel", "/api/permission-level", "/api/permission-level", '{"channel": "$K", "level": "$V"}', "The level's menu in the Chat, in Voice and in Telegram", "from the next turn of that channel", """
chat ; e plan,read_only,default,auto ; =Permission level of the Chat|Livello di permesso della Chat|plan: only plans. read_only: asks before anything that changes something. default: asks before what cannot be undone. auto: never asks. ; chat
voice ; e plan,read_only,default,auto ; =Permission level of the voice|Livello di permesso della voce|The same levels, for what is said by voice and on calls. ; voice voce
telegram ; e plan,read_only,default,auto ; =Permission level of Telegram|Livello di permesso di Telegram|The same levels, for what is written to the Telegram bot. ; telegram
""", base="levels", who="ask", tags="permission permesso permessi security sicurezza autonomy autonomia")

group("assistant", "Questions, suggestions and the watch for loops", "/api/intake", "/api/intake", '{"$K": "$V"}', "Settings > Assistant", NEW, """
intake ; e off,rules,full ; =Look at a request before the work starts|Sguardo alla richiesta prima del lavoro|off: never. rules: fixed rules only. full: a small model call also checks whether something is missing and asks. ; questions domande
suggestions ; b ; iq.sugg.on+iq.sugg.help ; suggestions suggerimenti
optimize_prompt ; b ; =Optimize prompt|Ottimizza il messaggio|Each message is first rewritten in a clearer form by the technical session. ; prompt rewrite
empty_retry ; b ; iq.retry.on+iq.retry.help ; thinking
loop_watch ; b ; iq.loop.on+iq.loop.help ; loop repetition ripetizione
loop_first ; i 500 200000 ; iq.loop_first ; loop
loop_step ; i 100 50000 ; iq.loop_step ; loop
loop_unit ; i 10 2000 ; iq.loop_unit ; loop
loop_repeats ; i 2 10 ; iq.loop_repeats ; loop
side_call_tokens ; i 500 200000 ; iq.size ; technical limit
""", tags="assistant assistente")

group("switches", "Technical session, work until done, next steps", "/api/$K", "/api/$K", '{"on": "$V"}', "The header of the Chat; Settings > Assistant", "from the next message", """
technical-session ; b ; =Technical session|Sessione tecnica|A small session of the local model beside the chat that does the program's quick jobs: summaries, titles, checks, memory. ; technical tecnica
persistence ; b ; =Work until done|Lavora finché non è fatto|When the agent says it has finished, the request is checked and it goes on if something is missing. ; agent agente
next-steps ; b ; =Next steps|Passi successivi|After an answer the agent proposes what could be done next. ; suggestions suggerimenti
""", base="on", tags="assistant assistente switch interruttore")

group("technical_job", "The jobs of the technical session, one by one", "/api/side-uses", "/api/side-uses", '{"use": "$K", "on": "$V"}', "Settings > Assistant > Technical session", "at the next call of that job", "@side", tags="technical tecnica jobs lavori")

group("checks", "Checks before an answer ends", "/api/gate", "/api/gate", '{"$K": "$V"}', "Settings > General", NEW, """
verify_commands ; l ; gt.commands ; tests commands comandi !ask
verify_gate ; e off,unattended,always ; =When the project's checks run|Quando girano i controlli del progetto|off: never. unattended: only when nobody is watching. always: in every conversation. ; tests
verify_rounds ; i 1 3 ; gt.rounds ; tests
budget_grace ; b ; gt.grace ; limit budget
error_classifier ; b ; gt.class ; errors errori
chat_notes ; j ; =Checks shown in the chat|Controlli mostrati nella chat|{"completion_check": bool, "course": bool, "todo_open": bool}: which notes of the harness appear in the conversation. ; display vista
""", tags="agent agente checks controlli")

group("memory", "Personal memories", "/api/memories", "/api/memories/settings", '{"$K": "$V"}', "Settings > Memories", "from the next message", """
learn_long ; b ; =Learn lasting facts|Impara i fatti duraturi|Keeps notes about who the person is, their people, tastes and work, from what they write. ; learn imparare
learn_short ; b ; =Learn what happened lately|Impara ciò che è successo di recente|Keeps notes on recent facts, searches, topics and projects. ; learn imparare
use_long ; b ; =Use the long-term notes in the answers|Usa le note a lungo termine nelle risposte|Puts the notes that match in a request. ; use usare
use_short ; b ; =Use the short-term notes in the answers|Usa le note a breve termine nelle risposte|Puts the notes that match in a request. ; use usare
long_days ; i 0 36500 ; me.days.long+me.days.help.long ; days giorni
short_days ; i 1 36500 ; me.days.short+me.days.help.short ; days giorni
weights ; j ; me.w.title+me.w.help ; weight peso
""", base="settings", tags="memory memoria memorie")

group("diary", "The diary", "/api/diary", "/api/diary/settings", '{"$K": "$V"}', "Settings > Memories > Diary", "from the next message", """
write ; b ; di.write+di.write.help ; diary diario
use ; b ; di.use+di.use.help ; diary diario
""", base="settings", tags="diary diario memory memoria")

group("memory_cloud", "Personal memories outside this PC", "/api/memories", "/api/memories/settings", '{"$K": "$V"}', "Settings > Memories > Models that are not on this PC", "from the next message", """
cloud_ok ; b ; =Send the memories to models outside this PC|Manda le memorie a modelli fuori da questo PC|The notes about the person leave this PC with a request served by an outside provider. ; cloud privacy
""", base="settings", who="person", tags="memory memoria privacy cloud")

group("notes", "Project notes and wiki", "/api/knowledge", "/api/knowledge", '{"$K": "$V"}', "Settings > Memories > Project notes", NEW, """
memory_min_score ; f 0 5 ; kn.score ; notes note
memory_notes ; i 0 20 ; kn.count ; notes note
memory_budget_tokens ; i 50 4000 ; kn.budget ; notes note limit
wiki_enabled ; b ; =Offer the wiki to the Chat and the Agent|Offri la wiki alla Chat e all'Agente|Lets the assistant read the knowledge wiki (wikibridge). ; wiki
wiki_url ; t 300 ; kn.wiki.url ; wiki !ask
wiki_project ; t 100 ; kn.wiki.project ; wiki
""", tags="knowledge conoscenza project progetto")

group("coding", "Agentic coding: the checks of a folder", "/api/coding", "/api/coding", '"$V"', "Agentic coding > the folder's checks", "at once, also in the conversations open in that folder", """
folder_checks ; j ; =Checks of a project folder|Controlli di una cartella di progetto|{"workspace": FOLDER, "accepted": [{"command": TEXT, "gate": true}], "own": [COMMAND...]}: the commands (tests, lint) that run before an answer in that folder ends. GET /api/coding?workspace=FOLDER shows the ones the folder suggests. ; tests commands comandi
""", who="ask", tags="code codice coding")

group("terminal", "Command line", "/api/terminal", "/api/terminal", '{"$K": "$V"}', "Settings > General > Command line", "in the next terminal", """
prefix ; t 3 ; tm.prefix ; powershell
color ; t 7 ; tm.color ; colour colore
server ; t 300 ; tm.server ; address indirizzo !ask
mode ; e ,plan,read_only,default,auto ; tm.mode ; permission permesso !ask
""", tags="terminal terminale shell")

group("app", "Language and memory of this PC", "/api/prefs", "/api/prefs", "$HEAD", "Settings > Start", "at once; the page is opened again for the language", """
lang ; e it,en ; =Language of TaDaMoo|Lingua di TaDaMoo|The language of the app, of the page and of the scripts (not of the answers: ask for that in chat.system). ; language lingua italiano inglese
free_share.value ; f 0.05 0.5 ; =RAM and commit left free for other programs|RAM e commit lasciati liberi agli altri programmi|A plan of the Loader never uses more than the rest (0.15 is 15%). ; memory memoria ram
commit_counts_page_file_max.value ; b ; st.pfmax ; memory memoria pagefile
""", tags="general generale")

group("web_search", "Search and page reader", "/api/websearch", "/api/websearch/select", '{"$K": "$V"}', "Settings > Web search", "at the next search", """
search ; t 40 ; =Search engine|Motore di ricerca|The id of the provider that searches the web; GET /api/websearch lists them, and which need a key or an installation. ; search ricerca duckduckgo searxng brave
reader ; t 40 ; =Page reader|Lettore di pagine|The id of the provider that reads a page a plain fetch cannot; none is TaDaMoo's own fetch. ; reader lettore
""", tags="web internet search ricerca")

group("darkweb", "Dark web", "/api/darkweb", "/api/darkweb", '{"$K": "$V"}', "The settings panel of the Chat > Dark web", NEW, """
darkweb ; b ; dw.on ; tor
search ; b ; =Allow searching onion sites|Permetti la ricerca nei siti onion|Lets the agent use the onion search engines. ; tor search
read ; b ; =Allow reading onion pages|Permetti la lettura delle pagine onion|Lets the agent read .onion pages. ; tor
leak_archives ; b ; dw.leaks ; tor leaks
watches ; b ; dw.watches ; tor
navigation ; e default,own,agent-browser ; dw.nav ; tor browser
""", base="settings", who="ask", tags="darkweb onion tor")

group("telegram", "Telegram", "/api/telegram", "/api/telegram/settings", '{"$K": "$V"}', "Settings > Telegram", NOW, """
enabled ; b ; tgm.enable ; bot
home ; i * * ; tgm.home ; channel canale
""", who="ask", tags="telegram")

group("telegram_people", "Who may write to the Telegram bot", "/api/telegram", "/api/telegram/$K", '"$V"', "Settings > Telegram > People who may talk to the agent", NOW, """
allow ; j ; tgm.allow ; people persone security
""", base="allowed", who="ask", tags="telegram")

group("contacts", "Contacts, groups and what each group may ask", "/api/contacts", "/api/contacts/$K", '"$V"', "Contacts", NOW, """
groups ; j ; =Groups of contacts and their permissions|Gruppi di contatti e loro permessi|{"action": "add", "name": NAME, "permissions": {TYPE ID: true or false}}, or "update" and "remove" with "id". A group's permissions say what its people may ask on a call; a caller who is not in the contacts has none. ; privileges privilegi group gruppo family famiglia permission permessi
types ; j ; =Kinds of permission|Tipi di permesso|{"action": "add", "label": TEXT, "category_id": ID}, or update, remove, reorder. ; permission permessi
categories ; j ; =Categories of permissions|Categorie di permessi|{"action": "add", "label": TEXT}, or rename and remove with "id". ; permission permessi
items ; j ; =A contact: group and own permissions|Un contatto: gruppo e permessi propri|{"action": "update", "id": ID, "group_id": GROUP ID, "overrides": {TYPE ID: true or false}}: puts a person in a group, and gives or takes a permission from that person alone (it wins over the group's). "sharing_notes" says in words what may be told to them; "is_self": true marks the owner, who may everything. Anyone can call and be called: the number says who it is, the voice confirms it. The name, the numbers and the addresses are changed with contacts_add and contacts_update. ; person persona number numero privileges privilegi caller chiamante
""", who="ask", tags="contacts contatti phone telefono")

group("personality", "Personalities", "/api/personas", "/api/personas$SUB", '"$V"', "Settings > Personalities", "from the next message of a conversation that uses it", """
create ; j ; =Make a personality|Crea una personalità|{"name": up to 40 characters, "personality": how it is and talks (8000), "system_prompt": what it must always do (8000), "language": "it", "profile": what it knows of the person (1500), "voice": {"engine": ID, "voice": NAME}, "learn": bool}. Only the name is needed. ; persona character carattere
update ; j ; =Change a personality|Modifica una personalità|The same fields, only those that change, with "slug": the id GET /api/personas gives. ; persona character carattere
""", tags="personality personalità persona")

group("council", "The council of advisers", "/api/llm", "/api/llm/council", "$DOC", "Models > Providers > Council", "at the next council", """
rounds ; i 1 6 ; =Rounds of the council|Giri del consiglio|At most how many times the advisers answer one another. ; debate
max_calls ; i 0 1000 ; =Most calls of one council|Chiamate massime di un consiglio|A ceiling on the model calls of one session; 0 is no ceiling. ; cost costo limit
council_auto ; e ask,auto,off ; =May the agent call a council by itself|L'agente può convocare un consiglio da solo|ask: it asks first. ; permission
""", base="council.settings", tags="council consiglio advisers")

group("provider", "Which model does what", "/api/llm", "/api/llm/assign", '{"function": "$K", "provider": "$V"}', "Models > Providers", "at the next call", "@llm", who="ask", tags="provider model modello cloud function funzione planning")

group("technical_provider", "The provider of the technical session", "/api/side-uses", "/api/llm/technical/force", '{"on": "$V"}', "Models > Providers; Settings > Assistant > Technical session", "at the next call", """
forced ; b ; tech.force+tech.force.help ; technical tecnica cloud
""", base="route", who="ask", tags="provider technical tecnica")

group("model", "The model that answers", "/api/llm", "/api/llm/primary", '{"$K": "$V"}', "Models > Providers", "at the next call", """
primary ; t 80 ; =Primary model|Modello primario|Who answers everything that has no choice of its own in `provider.*`: the id of a provider (GET /api/llm lists them), or empty for the model loaded here. A provider outside this PC receives what is written. ; provider cloud chat
""", who="ask", tags="provider model modello")

group("plans", "Plans and incoming events", "/api/planner/settings", "/api/planner/settings", '{"$K": "$V"}', "Settings > Cloud and privacy", "at the next event", """
gate_mode ; e or,and ; pl.set.gate ; events eventi
event_pump ; b ; pl.set.pump ; events eventi
auto_apply ; b ; pl.set.auto ; automatic automatico
blocker_threshold ; f 0 1 ; pl.set.threshold ; events eventi
cloud_timeout ; f 1 60 ; pl.set.timeout ; cloud
max_events ; i 1 200 ; pl.set.chunk ; cloud events
pseudonymize ; b ; pl.set.pseudo ; privacy
cloud_triage ; b ; pl.set.cloud ; cloud privacy
card_fields ; l ; pl.set.fields ; cloud privacy
""", who="ask", tags="plans piani planner")

group("heavy", "Heavy jobs: pictures and video", "/api/heavy", "/api/heavy/settings", '{"$K": "$V"}', "Settings > General > Heavy jobs", "at the next job", """
mode ; e ask,allow,never ; =Local model asleep for a heavy job|Modello locale addormentato per un lavoro pesante|ask: a question each time. allow: pictures and video go ahead. never: the model never sleeps for a job. ; vram gpu
provider ; t 80 ; hv.provider ; cloud !ask
linger_s ; i 0 900 ; =Seconds before the model wakes|Secondi prima che il modello si risvegli|How long the model stays asleep after a job, in case another follows. ; vram
""", tags="heavy pesanti pictures immagini video")

group("media", "Making pictures and video", "/api/media", "/api/media", '{"$K": "$V"}', "Settings > General > Pictures and video", "at the next job", """
enabled ; b ; =Make pictures and video|Crea immagini e video|Offers the picture and video tools to the assistant. ; enable
ltx_dir ; t 500 ; =Folder of LTX Studio|Cartella di LTX Studio|Empty: looked for in the usual places. ; folder cartella !ask
image_python ; t 500 ; =Python of the picture maker|Python di chi crea le immagini|Empty: LTX Studio's own. ; file !ask
video_python ; t 500 ; =Python of the video maker|Python di chi crea i video|Empty: LTX Studio's own. ; file !ask
modify_python ; t 500 ; =Python of the video editor|Python di chi modifica i video|Empty: LTX Studio's own. ; file !ask
video_model ; t 500 ; =Video model|Modello video|The file name of the LTX model; empty is the one TaDaMoo knows. ; model
edit_model ; t 500 ; =Picture editing model|Modello per modificare le immagini|The file name; empty is the one TaDaMoo knows. ; model
avatar_precision ; e int8,fp8 ; =Precision of the talking head|Precisione della testa parlante|int8 runs everywhere; fp8 uses the card's own multiplication where it has one. ; quality
ltx_attention ; e sage2,cudnn,sage1,efficient,fa4,fa2,xformers ; =Attention of the video model|Attenzione del modello video|The program that computes the attention; sage2 is the default. ; speed
ltx_teacache ; f 0 0.2 ; =TeaCache of the video model|TeaCache del modello video|Skips steps that change little: higher is faster and less exact, 0 is off. ; speed
ltx_attention_env ; t 500 ; =Environment of the attention package|Ambiente del pacchetto di attenzione|Folder; empty is the usual place. ; folder !ask
ltx_wheels ; t 500 ; =Folder of the packages installed for it|Cartella dei pacchetti installati|Folder; empty is the usual place. ; folder !ask
resident ; b ; =Keep the picture model loaded|Tieni caricato il modello delle immagini|Between two jobs the model stays in memory, so the next is faster. ; vram speed
resident_reload_every ; i 0 500 ; =Reload it every (jobs)|Ricaricalo ogni (lavori)|0: never. ; memory
image_mib ; i 2000 60000 ; =VRAM for a picture (MiB)|VRAM per un'immagine (MiB)|What is asked for before a picture is made. ; vram
video_mib ; i 2000 60000 ; =VRAM for a video (MiB)|VRAM per un video (MiB)|What is asked for before a video is made. ; vram
avatar_mib ; i 2000 60000 ; =VRAM for a talking head (MiB)|VRAM per una testa parlante (MiB)|What is asked for before it is made. ; vram
upscale_mib ; i 2000 60000 ; =VRAM for enlarging (MiB)|VRAM per ingrandire (MiB)|What is asked for before a video is enlarged. ; vram
interpolate_mib ; i 2000 60000 ; =VRAM for more frames (MiB)|VRAM per più fotogrammi (MiB)|What is asked for before frames are added. ; vram
modify_mib ; i 2000 60000 ; =VRAM for editing a video (MiB)|VRAM per modificare un video (MiB)|What is asked for before a video is changed. ; vram
wait_s ; i 0 3600 ; =Wait for the VRAM (seconds)|Attesa della VRAM (secondi)|How long a job waits for room on the card. ; time
idle_s ; i 30 7200 ; =Unload after (seconds idle)|Scarica dopo (secondi inattivo)|How long a loaded model stays with nothing to do. ; vram time
time_factor_audio ; f 1 20 ; =Time limit of a job with audio|Limite di tempo di un lavoro con audio|As times what jobs of its kind really took. ; time
time_factor_video ; f 1 20 ; =Time limit of a video job|Limite di tempo di un lavoro video|As times what jobs of its kind really took. ; time
time_min_s ; i 0 3600 ; =Shortest time limit (seconds)|Limite di tempo minimo (secondi)|No job is stopped before this. ; time
""", base="settings", tags="media pictures immagini video")

group("vram", "Lending VRAM to voice and pictures", "/api/vram/settings", "/api/vram/settings", '{"$K": "$V"}', "Models > the engine's tab", NOW, """
enabled ; b ; =Lend VRAM while the model runs|Presta VRAM mentre il modello gira|The engine gives experts back to RAM when the voice or a picture needs the card. ; elastic elastica
hold_s ; i 5 3600 ; =Hold a loan for (seconds)|Tieni un prestito per (secondi)|How long lent VRAM stays with who asked if it does not say it is still using it. ; elastic elastica
""", tags="vram gpu memory memoria")

group("computer", "Computer control", "/api/computer", "/api/computer", '{"$K": "$V"}', "Settings > General > Computer control", NEW, """
enabled ; b ; =Control of the screen, mouse and keyboard|Controllo di schermo, mouse e tastiera|Offers the agent the tools that act on this PC's programs. ; desktop screen schermo
monitor ; i 0 16 ; =Monitor the agent works on|Schermo su cui lavora l'agente|0: every monitor. ; screen schermo
backend ; e auto,native,agent-desktop ; =What drives the desktop|Cosa comanda il desktop|native: TaDaMoo's own. agent-desktop: the outside program. auto: the better one that is there. ; desktop
""", who="ask", tags="computer desktop")

group("billion", "Billion Context", "/api/billion-context", "/api/billion-context", '{"$K": "$V"}', "Settings > Assistant > Billion Context", NOW, """
enabled ; b ; bc.on ; long lungo
port ; i 1024 65535 ; bc.port ; port porta
compress ; b ; bc.compress ; compress comprimere
""", tags="context contesto")

group("llamacpp", "llama-server (llama.cpp)", "/api/llamacpp", "/api/llamacpp/settings", '{"$K": "$V"}', "Models > llama.cpp", "when llama-server is started", """
port ; i 1024 65535 ; lc.port ; port porta
ctx ; i 256 1048576 ; lc.ctx ; context contesto
ngl ; i 0 999 ; lc.ngl ; gpu vram
parallel ; i 1 16 ; lc.parallel ; slots
alias ; t 200 ; lc.alias ; name nome
autostart ; b ; lc.autostart ; start avvio
""", base="settings", tags="llamacpp gguf model modello load")

group("learned", "Capabilities learned from work", "/api/learned", "/api/learned/settings", '{"$K": "$V"}', "Settings > Skills > Learned capabilities", "from the next task", """
enabled ; b ; lrn.on.title+lrn.on.help ; learn imparare
traces_needed ; i 2 5 ; lrn.opt.traces_needed ; learn
min_saved_turns ; i 1 10 ; lrn.opt.min_saved_turns ; learn
max_params ; i 0 12 ; lrn.opt.max_params ; learn
max_open_params ; i 0 6 ; lrn.opt.max_open_params ; learn
max_dispersion ; f 0 1 ; =How different the ways may be|Quanto possono differire i modi|A request done in ways more different than this is not made into a recipe. ; learn
""", base="settings", tags="skills capacità")

group("language_check", "Language check", "/api/language-check", "/api/language-check", '{"$K": "$V"}', "Settings > Assistant > Language check", "at the next answer", """
auto_offer ; b ; =Offer the language check|Offri il controllo della lingua|Offers to correct an answer in a language the model writes less well. ; grammar grammatica
""", tags="language lingua")

group("capabilities", "Capabilities and connectors", "/api/capabilities", "/api/capabilities/settings", '{"$K": "$V"}', "Connectors", NEW, """
visual ; t 80 ; cp.visual ; vision visione images
off ; l ; =Capabilities switched off|Capacità spente|The ids switched off; the whole list is replaced. For one connector use the tool connector_enable. ; disable spegnere
skill_dirs ; l ; =More folders with skills|Altre cartelle di skill|Folders looked in besides the usual ones. ; skills folder !ask
apps ; j ; =MCP apps in the chat|App MCP nella chat|{"on": [ids], "display": "panel" or "dialog", "tool_calls": "run" or "ask" or "refuse"}. ; mcp apps !ask
""", base="settings", tags="connectors connettori capabilities capacità")

group("netwatch", "Security monitor", "/api/netwatch", "/api/netwatch/settings", '{"$K": "$V"}', "Settings > Security", NOW, """
enabled ; b ; =Watch the connections of the engines|Sorveglia le connessioni dei motori|Records which addresses the inference engines talk to and what files they write. ; security sicurezza
interval_s ; f 0.5 60 ; sec.set.interval+sec.set.interval.hint ; time
watch_extra_names ; l ; sec.set.names+sec.set.names.hint ; programs programmi
expected_folders ; l ; sec.set.folders+sec.set.folders.hint ; folders cartelle
geo_db_path ; t 500 ; sec.set.geo+sec.set.geo.hint ; file
alert_on_system_wide ; b ; sec.set.system+sec.set.system.hint ; alerts avvisi
alert_popup ; b ; sec.set.popup+sec.set.popup.hint ; alerts avvisi
max_log_mb ; i 0 100000 ; sec.set.maxlog+sec.set.maxlog.hint ; log
""", base="settings", who="ask", tags="security sicurezza network rete")

group("home", "Cameras, recording and alarm", "/api/smarthome", "/api/smarthome", "$DOC", "Settings > Smart Home", NOW, """
watch.on ; b ; sm.watch.t+sm.watch.d ; cameras telecamere
watch.pre_s ; i 0 60 ; sm.rec.pre ; recording registrazione
watch.post_s ; i 1 300 ; sm.rec.post ; recording registrazione
watch.max_s ; i 10 3600 ; sm.rec.max ; recording registrazione
watch.motion_area ; f 0.0005 0.5 ; sm.rec.area ; motion movimento
watch.keep_days ; i 0 365 ; sm.rec.keep ; recording days giorni
watch.upload.enabled ; b ; =Send the clips to a server|Manda i video a un server|Each finished clip is copied to the target and kept here too. Stays off until watch.upload.target is set. ; upload
watch.upload.target ; t 400 ; sm.up.target ; upload
alarm.armed ; b ; sm.arm.t+sm.arm.d ; alarm allarme
alarm.person_seconds ; f 0 60 ; sm.al.secs ; alarm allarme
alarm.person_confidence ; f 0.2 0.95 ; sm.al.conf ; alarm allarme
alarm.notify_app ; b ; sm.al.notify ; alarm avviso
alarm.owner_call.enabled ; b ; =Call me when the alarm starts|Chiamami quando scatta l'allarme|Calls the person after the emergency service and says what the camera sees. Stays off until alarm.owner_call.number is set. ; alarm call chiamata
alarm.owner_call.number ; t 24 ; sm.ow.number ; alarm call number numero
alarm.owner_call.language ; e it,en,hu,de,fr,es ; sm.ow.lang ; alarm language lingua
alarm.siren.enabled ; b ; sm.si.on ; alarm siren sirena
alarm.siren.max_volume ; b ; sm.si.max ; alarm siren volume
alarm.messages.enabled ; b ; =Spoken lines during the alarm|Frasi dette durante l'allarme|Says the lines below aloud on this PC. ; alarm voice
alarm.messages.language ; e it,en,hu,de,fr,es ; =Language of the spoken lines|Lingua delle frasi|The language of the lines said aloud. ; alarm language
alarm.messages.pause_s ; i 0 60 ; =Pause between two lines (seconds)|Pausa tra due frasi (secondi)|The siren sounds in between. ; alarm
alarm.messages.texts ; l ; =Lines said aloud|Frasi dette ad alta voce|At most 12; empty uses TaDaMoo's own. ; alarm
alarm.emergency_call.enabled ; b ; =Call the emergency service|Chiama il numero di emergenza|The call says it is an automatic alarm and gives the address. Stays off until alarm.emergency_call.address is set. ; emergency emergenza 112
alarm.emergency_call.number ; t 24 ; sm.em.number ; emergency emergenza 112
alarm.emergency_call.language ; e it,en,hu,de,fr,es ; sm.em.lang ; emergency language
alarm.emergency_call.address ; t 400 ; sm.em.addr ; emergency address indirizzo
alarm.emergency_call.situation ; t 400 ; sm.em.sit ; emergency
alarm.emergency_call.confirm.required ; b ; sm.em.confirm ; emergency confirm conferma
alarm.emergency_call.confirm.timeout_s ; i 5 600 ; sm.em.timeout ; emergency
alarm.emergency_call.confirm.on_timeout ; e call,cancel ; sm.em.ontimeout ; emergency
alarm.emergency_call.shout.enabled ; b ; sm.em.shout ; emergency
alarm.emergency_call.shout.phrases ; l ; sm.em.phrases ; emergency
""", base="settings", who="ask", tags="home casa cameras telecamere alarm allarme")

group("person", "What only the person sets, in the page", "", "", "", "", "", "@person", who="person", tags="security sicurezza")
