import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'answer_view.dart';
import 'mod_tree.dart';
import 'api.dart';
import 'ask_card.dart';
import 'chat_model.dart';
import 'chat_options.dart';
import 'event_blocks.dart';
import 'files.dart';
import 'i18n.dart';
import 'inference_settings_screen.dart';
import 'long_answer_sheet.dart';
import 'md_save.dart';
import 'network_screen.dart';
import 'place.dart';
import 'server_prefs.dart';
import 'settings.dart';
import 'persona_menu.dart';
import 'voice.dart';

/// One conversation: the messages, what the agent is doing, its questions with their buttons, and the box to write in.
class ChatScreen extends StatefulWidget {
  const ChatScreen({super.key, required this.api, required this.settings, required this.voice, this.sessionId, this.workspace = '', this.options, this.agent = false});
  final Api api;
  final AppSettings settings;
  final Voice voice;
  final String? sessionId;
  final String workspace;
  final NewChat? options;

  /// Opened from the Agent tab (a folder), where the role of the agent can be chosen.
  final bool agent;

  @override
  State<ChatScreen> createState() => _ChatScreenState();
}

class _Attached {
  _Attached(this.id, this.name);
  final String id;
  final String name;
}

class _ChatScreenState extends State<ChatScreen> with WidgetsBindingObserver {
  late final ChatController ctl;
  late final ServerPrefs prefs = ServerPrefs(widget.api);
  late NewChat? pending = widget.options;
  final input = TextEditingController();
  final inputFocus = FocusNode();
  final _inputScroll = ScrollController();                 // the box of the message: it shows its end while words are being written
  final scroll = ScrollController();
  final List<_Attached> attached = [];
  String uploading = '';
  bool stickToEnd = true;
  bool _farFromEnd = false;                                // more than 20 lines of text lie below what is in view: the button to the end shows
  bool _dictKeep = false;                                  // the microphone was held on: it stays on after a message is sent
  String _dictBefore = '';                                 // what was in the box when the dictation began: the words are added after it
  Timer? _micHold;
  bool _micHeld = false;
  late bool openedAtLast = widget.sessionId != null;       // a conversation that is opened starts at its last answer, not at its end
  final lastAnswerKey = GlobalKey();
  List<PersonaChoice> personas = const [];

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    ctl = ChatController(widget.api, widget.settings)
      ..onAnswerDone = (a) {
        if (widget.settings.autoSpeak) widget.voice.speak(a.answerText);
      };
    ctl.addListener(_changed);
    widget.voice.addListener(_changed);
    scroll.addListener(() {
      if (scroll.hasClients) stickToEnd = scroll.position.maxScrollExtent - scroll.offset < 160;
      _checkFar();
    });
    if (widget.sessionId != null) ctl.open(widget.sessionId!);
    input.addListener(_warmPlace);
    _loadPersonas();
  }

  /// The names for the menu of personalities and colleagues; without them the menu is not shown.
  Future<void> _loadPersonas() async {
    try {
      final r = await widget.api.get('/api/persona-names');
      if (mounted) setState(() => personas = PersonaChoice.parse(r['personas']));
    } catch (_) {
      // an older PC has no such list: no menu
    }
  }

  String get _persona => ctl.ready ? (ctl.info?.persona ?? '') : (pending?.persona ?? '');

  /// Changes who answers: at once in a conversation that exists, else it goes with the request that creates it.
  Future<void> _setPersona(String slug) async {
    if (!ctl.ready) {
      setState(() => pending = (pending ?? NewChat(mode: widget.settings.mode)).copy(persona: slug));
      return;
    }
    try {
      await ctl.setPersona(slug);
    } on ApiError catch (e) {
      _say(e.message);
    }
  }

  /// A reading is taken while the person writes, so sending does not wait for it.
  void _warmPlace() {
    if (input.text.isNotEmpty) PlaceFinder.of(widget.settings).current();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) {
      ctl.resume();
    } else {
      ctl.pause();
    }
  }

  /// How tall a line of the chat is, as the text is drawn (the phone's text size counted).
  double _lineHeight() {
    final st = Theme.of(context).textTheme.bodyMedium;
    return (st?.fontSize ?? 14) * (st?.height ?? 1.4) * MediaQuery.textScalerOf(context).scale(1);
  }

  void _checkFar() {
    if (!scroll.hasClients || !mounted) return;
    final far = scroll.position.maxScrollExtent - scroll.position.pixels > 20 * _lineHeight();
    if (far != _farFromEnd) setState(() => _farFromEnd = far);
  }

  /// Takes the chat quickly to its end and goes on following it from there.
  Future<void> _toEnd() async {
    if (!scroll.hasClients) return;
    stickToEnd = true;
    await scroll.animateTo(scroll.position.maxScrollExtent, duration: const Duration(milliseconds: 260), curve: Curves.easeOutCubic);
    if (scroll.hasClients) scroll.jumpTo(scroll.position.maxScrollExtent);
  }

  void _changed() {
    if (!mounted) return;
    setState(() {});
    WidgetsBinding.instance.addPostFrameCallback((_) => _checkFar());
    final heard = widget.voice.speechProblem;
    if (heard != null) {
      widget.voice.speechProblem = null;
      _say(heard);
    }
    if (openedAtLast && ctl.items.isNotEmpty && !ctl.busy) {
      openedAtLast = false;
      stickToEnd = false;
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (!scroll.hasClients) return;
        scroll.jumpTo(scroll.position.maxScrollExtent);   // builds the last items so the last answer has a place to go to
        WidgetsBinding.instance.addPostFrameCallback((_) {
          final at = lastAnswerKey.currentContext;
          if (at != null) Scrollable.ensureVisible(at, alignment: 0);
        });
      });
      return;
    }
    if (stickToEnd) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (scroll.hasClients) scroll.jumpTo(scroll.position.maxScrollExtent);
      });
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    ctl.removeListener(_changed);
    widget.voice.removeListener(_changed);
    _micHold?.cancel();
    ctl.dispose();
    prefs.dispose();
    input.dispose();
    inputFocus.dispose();
    _inputScroll.dispose();
    scroll.dispose();
    super.dispose();
  }

  void _say(String text) {
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(text)));
  }

  /// The notice of a saved file: touching it (or its button) opens the file with the app the phone has for that kind of file.
  void _saySaved(String text, Uri where, String name) {
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(
      content: GestureDetector(behavior: HitTestBehavior.opaque, onTap: () => _openSaved(where, name), child: Text(text)),
      action: SnackBarAction(label: Texts.t('chat.open'), onPressed: () => _openSaved(where, name)),
    ));
  }

  Future<void> _openSaved(Uri where, String name) async {
    if (mounted) ScaffoldMessenger.of(context).hideCurrentSnackBar();
    if (!await Pickers.open(where, name)) _say(Texts.t('chat.noapp', [name]));
  }

  /// Asked for every new conversation: permanent (true is volatile, false permanent, null: not started).
  Future<bool?> _askKeep() {
    final big = ButtonStyle(minimumSize: WidgetStateProperty.all(const Size.fromHeight(48)));
    return showDialog<bool?>(
      context: context,
      builder: (c) => AlertDialog(
        title: Text(Texts.t('keep.title')),
        content: Text(Texts.t('keep.help')),
        actionsOverflowDirection: VerticalDirection.down,
        actions: [
          FilledButton(style: big, onPressed: () => Navigator.pop(c, false), child: Text(Texts.t('keep.permanent'))),
          OutlinedButton(style: big, onPressed: () => Navigator.pop(c, true), child: Text(Texts.t('keep.volatile'))),
          TextButton(style: big, onPressed: () => Navigator.pop(c, null), child: Text(Texts.t('keep.cancel'))),
        ],
      ),
    );
  }

  Future<bool> _ensure() async {
    if (ctl.ready) return true;
    final keep = await _askKeep();
    if (keep == null || !mounted) return false;
    try {
      await ctl.create(workspace: widget.workspace, options: (pending ?? NewChat(mode: widget.settings.mode)).copy(volatile: keep));
      return true;
    } on ApiError catch (e) {
      _say(e.message);
      return false;
    }
  }

  /// The buttons beside the message box are touch targets of at least 48 dp.
  static final ButtonStyle _bar = IconButton.styleFrom(minimumSize: const Size(48, 48));

  // ---- long answer ----
  /// '' (off), 'once' (the next message only) or 'on' (kept for the conversation, in `settings` once it exists).
  String _longArmed = '';

  bool get _longActive => _longArmed.isNotEmpty || (ctl.ready && widget.settings.longOn(ctl.sid));

  Future<void> _longAnswer() async {
    final how = await showLongAnswerSheet(context, widget.settings, armed: _longActive);
    if (how == null || !mounted) return;
    if (how == 'off') {
      _longArmed = '';
      await widget.settings.setLongOn(ctl.sid, false);
    } else {
      _longArmed = how;
      if (how == 'on' && ctl.ready) await widget.settings.setLongOn(ctl.sid, true);
      if (how == 'once' && ctl.ready) await widget.settings.setLongOn(ctl.sid, false);
    }
    if (mounted) setState(() {});
  }

  /// An action on a waiting request: the server's error, if any, is told in the snack bar.
  Future<void> _tell(Future<void> Function() action) async {
    try {
      await action();
    } on ApiError catch (e) {
      _say(e.message);
    }
  }

  /// Taking a request out of the queue is asked first: there is no undo.
  Future<void> _confirmDrop(ChatItem note) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (c) => AlertDialog(
        title: Text(Texts.t('chat.drop.title')),
        content: Text(Texts.t('chat.drop.help')),
        actions: [
          TextButton(onPressed: () => Navigator.pop(c, false), child: Text(Texts.t('chat.drop.cancel'))),
          FilledButton(onPressed: () => Navigator.pop(c, true), child: Text(Texts.t('chat.drop'))),
        ],
      ),
    );
    if (ok == true && mounted) await _tell(() => ctl.drop(note));
  }

  Future<void> _send() async {
    final text = input.text.trim();
    if (text.isEmpty && attached.isEmpty) return;
    if (!await _ensure()) return;
    final ids = attached.map((a) => a.id).toList();
    final long = _longActive;
    // The text is taken now: the box is empty for what is said next, and the dictation does not bring the sent words back.
    input.clear();
    await _dictationAfterSend();
    try {
      await ctl.send(long ? widget.settings.longAnswer.decorate(text) : text, attachments: ids, place: await PlaceFinder.of(widget.settings).current());
      if (long && _longArmed == 'on') await widget.settings.setLongOn(ctl.sid, true);
      setState(() {
        attached.clear();
        if (_longArmed == 'once') _longArmed = '';
      });
      stickToEnd = true;
    } on ApiError catch (e) {
      if (input.text.trim().isEmpty) input.text = text;       // the message did not go: it is back in the box
      _say(e.message);
    }
  }

  /// After a message is sent: a dictation that was started with a tap ends, one that was held on goes on with an empty text.
  Future<void> _dictationAfterSend() async {
    final voice = widget.voice;
    if (!voice.listening) return;
    if (_dictKeep) {
      voice.startOver();
      _dictBefore = '';
    } else {
      await voice.stopListening(discard: true);
    }
  }

  // ---- the + button ----
  Future<void> _plus() async {
    final choice = await showModalBottomSheet<String>(
      context: context,
      builder: (c) => SafeArea(
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          ListTile(leading: const Icon(Icons.image_outlined), title: Text(Texts.t('plus.image')), onTap: () => Navigator.pop(c, 'image')),
          ListTile(leading: const Icon(Icons.photo_camera_outlined), title: Text(Texts.t('plus.photo')), onTap: () => Navigator.pop(c, 'photo')),
          ListTile(leading: const Icon(Icons.folder_open), title: Text(Texts.t('plus.files')), trailing: const Icon(Icons.chevron_right), onTap: () => Navigator.pop(c, 'files')),
          ListTile(key: const ValueKey('long-answer'), leading: Icon(Icons.article_outlined, color: _longActive ? Theme.of(c).colorScheme.primary : null), title: Text(Texts.t(_longActive ? 'la.open.on' : 'la.open')), subtitle: Text(Texts.t('la.open.tip')), onTap: () => Navigator.pop(c, 'long')),
        ]),
      ),
    );
    if (choice == null || !mounted) return;
    if (choice == 'long') return _longAnswer();
    if (choice == 'image') return _attach(Pickers.images);
    if (choice == 'photo') return _attach(Pickers.photo);
    final where = await showModalBottomSheet<String>(
      context: context,
      builder: (c) => SafeArea(
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          ListTile(leading: const Icon(Icons.smartphone), title: Text(Texts.t('plus.local')), onTap: () => Navigator.pop(c, 'local')),
          ListTile(leading: const Icon(Icons.computer), title: Text(Texts.t('plus.server')), onTap: () => Navigator.pop(c, 'server')),
          ListTile(leading: const Icon(Icons.lan_outlined), title: Text(Texts.t('plus.network')), onTap: () => Navigator.pop(c, 'network')),
        ]),
      ),
    );
    if (where == null || !mounted) return;
    if (where == 'local') return _attach(Pickers.local);
    if (where == 'server') return _attach(Pickers.server);
    if (where == 'network') {
      final nav = Navigator.of(context);
      final got = await nav.push<List<Picked>>(MaterialPageRoute(builder: (_) => NetworkScreen(api: widget.api)));
      if (got != null && got.isNotEmpty) await _upload(got);
    }
  }

  Future<void> _attach(Future<List<Picked>> Function() pick) async {
    List<Picked> got;
    try {
      got = await pick();
    } catch (e) {
      _say('$e');
      return;
    }
    if (got.isNotEmpty) await _upload(got);
  }

  Future<void> _upload(List<Picked> files) async {
    if (!await _ensure()) return;
    for (final f in files) {
      setState(() => uploading = f.name);
      try {
        final meta = await widget.api.upload(ctl.sid, f.name, await f.bytes());
        if (!mounted) return;
        setState(() => attached.add(_Attached('${meta['id']}', '${meta['name'] ?? f.name}')));
      } on ApiError catch (e) {
        _say(Texts.t('plus.fail', [f.name, e.message]));
      } catch (e) {
        _say(Texts.t('plus.fail', [f.name, '$e']));
      }
    }
    if (mounted) setState(() => uploading = '');
  }

  // ---- the microphone ----
  // A tap listens until the message is sent (or the microphone is tapped again); a hold of a second and a half listens until it is stopped,
  // also through the messages that are sent.
  static const _holdTime = Duration(milliseconds: 1500);

  Future<void> _mic({bool keep = false}) async {
    final voice = widget.voice;
    if (voice.listening) {
      _dictKeep = false;
      await voice.stopListening();
      return;
    }
    _dictKeep = keep;
    _dictBefore = input.text.isEmpty ? '' : '${input.text.trimRight()} ';
    final ok = await voice.listen((words, done) {
      final shown = _dictBefore + words;
      input.value = TextEditingValue(text: shown, selection: TextSelection.collapsed(offset: shown.length));
      _inputToEnd();
    });
    if (!ok) {
      _dictKeep = false;
      _say(voice.problem ?? 'speech');
    }
  }

  /// The box shows the end of what is written, also when it has no focus (the words come from the microphone, not from the keyboard).
  void _inputToEnd() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (_inputScroll.hasClients) _inputScroll.jumpTo(_inputScroll.position.maxScrollExtent);
    });
  }

  void _micDown() {
    _micHeld = false;
    _micHold?.cancel();
    _micHold = Timer(_holdTime, () {
      _micHeld = true;
      HapticFeedback.heavyImpact();
      if (widget.voice.listening) {
        setState(() => _dictKeep = true);                   // listening by a tap: the hold makes it stay on
      } else {
        _mic(keep: true);
      }
    });
  }

  void _micUp() => _micHold?.cancel();

  void _micTap() {
    if (_micHeld) {
      _micHeld = false;                                     // the hold already did its work
      return;
    }
    _mic();
  }

  // ---- files named in an answer ----
  Future<void> _saveFile(String kind, String ref, String name) async {
    try {
      // A Markdown file: only it, only the converted one, or both in a zip.
      var choice = MdSaveChoice.md;
      if (isMarkdownName(name)) {
        final asked = await askMdSave(context, widget.api, widget.settings, name);
        if (asked == null) return;
        choice = asked;
      }
      final Download got;
      if (choice.mode == 'md') {
        got = kind == 'file'
            ? await widget.api.download('/api/outputs/${Uri.encodeComponent(ctl.sid)}/$ref')
            : await widget.api.download('/api/agent/sessions/${Uri.encodeComponent(ctl.sid)}/file', {'path': ref});
      } else {
        final (route, query) = mdConvertRequest(kind, ctl.sid, ref, choice.mode, choice.format, Texts.language);
        got = await widget.api.download(route, query);
      }
      final fileName = name.contains('.') || got.name == 'file' ? name : got.name;
      final saved = await Pickers.save(got.name.contains('.') ? got.name : fileName, got.bytes);
      if (saved != null) _saySaved(Texts.t('chat.saved', [got.name]), saved, got.name.contains('.') ? got.name : fileName);
    } on ApiError catch (e) {
      _say(Texts.t('chat.savefail', [name, e.message]));
    } catch (e) {
      _say(Texts.t('chat.savefail', [name, '$e']));
    }
  }

  Future<void> _copy(String text) async {
    try {
      await Clipboard.setData(ClipboardData(text: text));
    } catch (e) {
      _say(Texts.t('chat.copyfail', ['${text.length}', '$e']));          // the phone refused it (a very long text does not fit): said, not silent
      return;
    }
    _say(Texts.t('chat.copied'));
  }

  Future<void> _branch(ChatItem a) async {
    try {
      final id = await ctl.branchFrom(a);
      if (!mounted) return;
      _say(Texts.t('chat.branched'));
      await Navigator.of(context).pushReplacement(MaterialPageRoute(builder: (_) => ChatScreen(api: widget.api, settings: widget.settings, voice: widget.voice, sessionId: id, agent: widget.agent)));
    } on ApiError catch (e) {
      _say(e.message);
    }
  }

  // ---- the mode ----
  Future<void> _modeSheet() async {
    if (!ctl.ready) return;
    final now = ctl.info?.mode ?? 'default';
    final picked = await showModalBottomSheet<String>(
      context: context,
      builder: (c) => SafeArea(
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          for (final m in const ['plan', 'read_only', 'default', 'auto'])
            ListTile(
              leading: Icon(m == now ? Icons.radio_button_checked : Icons.radio_button_off),
              title: Text(Texts.t('mode.$m')),
              subtitle: Text(Texts.t('mode.$m.d')),
              onTap: () => Navigator.pop(c, m),
            ),
        ]),
      ),
    );
    if (picked == null || picked == now) return;
    try {
      await ctl.setMode(picked);
    } on ApiError catch (e) {
      _say(e.message);
    }
  }

  // ---- the options ----
  String get _role => ctl.ready ? (ctl.info?.role ?? defaultAgentRole) : (pending?.role.isNotEmpty == true ? pending!.role : (widget.settings.agentRole.isEmpty ? defaultAgentRole : widget.settings.agentRole));

  /// Changes the role: at once in a conversation that exists, else it goes with the request that creates it. Returns the complaint, if any.
  Future<String?> _setRole(String role) async {
    if (!ctl.ready) {
      pending = (pending ?? NewChat(mode: widget.settings.mode)).copy(role: role);
      return null;
    }
    try {
      await ctl.setRole(role);
      return null;
    } on ApiError catch (e) {
      return e.message;
    }
  }

  bool get _council => ctl.ready ? (ctl.info?.council ?? false) : (pending?.council ?? false);

  /// Turns the council box on or off: at once in a conversation that exists, else it goes with the request that creates it. Returns the complaint, if any.
  Future<String?> _setCouncil(bool on) async {
    if (!ctl.ready) {
      pending = (pending ?? NewChat(mode: widget.settings.mode)).copy(council: on);
      if (mounted) setState(() {});
      return null;
    }
    try {
      await ctl.setCouncil(on);
      return null;
    } on ApiError catch (e) {
      return e.message;
    }
  }

  /// The loudspeaker in the bar: reading answers aloud on or off, the same switch as in Settings; turning it off also stops what is being read.
  Future<void> _toggleReadAloud() async {
    final on = !widget.settings.autoSpeak;
    await widget.settings.setAutoSpeak(on);
    if (!on) await widget.voice.stopSpeaking();
    if (mounted) setState(() {});
  }

  String get _images => ctl.ready ? (ctl.info?.images ?? '') : (pending?.images ?? widget.settings.images);
  String get _charts => ctl.ready ? (ctl.info?.charts ?? '') : (pending?.charts ?? widget.settings.charts);

  /// Pictures and charts: before the conversation exists the choice waits in `pending`; after, the server keeps it with the conversation.
  Future<String?> _setVisuals(String images, String charts) async {
    widget.settings.setVisuals(images, charts);
    if (!ctl.ready) {
      pending = (pending ?? NewChat(mode: widget.settings.mode)).copy(images: images, charts: charts);
      if (mounted) setState(() {});
      return null;
    }
    try {
      await ctl.setVisuals(images, charts);
      return null;
    } on ApiError catch (e) {
      return e.message;
    }
  }

  Future<void> _options() => showChatOptions(context,
      prefs: prefs, role: widget.agent ? _role : null, onRole: widget.agent ? _setRole : null, council: _council, onCouncil: _setCouncil, images: _images, charts: _charts, onVisuals: _setVisuals);
  void _inferenceSettings() => Navigator.of(context).push(MaterialPageRoute(builder: (_) => InferenceSettingsScreen(settings: widget.settings, sessionId: ctl.sid)));

  // ---- drawing ----
  @override
  Widget build(BuildContext context) {
    final mode = ctl.info?.mode ?? widget.settings.mode;
    return Scaffold(
      appBar: AppBar(
        title: Text(ctl.info == null || ctl.info!.title.isEmpty ? Texts.t('conv.untitled') : ctl.info!.title, maxLines: 1, overflow: TextOverflow.ellipsis),
        actions: [
          if (_council) IconButton(key: const ValueKey('council-on'), tooltip: Texts.t('council.on.tip'), icon: const Icon(Icons.groups), onPressed: _options),
          PersonaMenu(choices: personas, current: _persona, onPick: _setPersona),
          IconButton(
            key: const ValueKey('read-aloud'),
            tooltip: Texts.t(widget.settings.autoSpeak ? 'chat.readoff' : 'chat.readon'),
            icon: Icon(widget.settings.autoSpeak ? Icons.volume_up : Icons.volume_off),
            onPressed: _toggleReadAloud,
          ),
          IconButton(tooltip: Texts.t('opts.title'), icon: const Icon(Icons.tune), onPressed: _options),
          IconButton(tooltip: Texts.t('infset.tip'), icon: const Icon(Icons.settings_suggest_outlined), onPressed: _inferenceSettings),
          Padding(
            padding: const EdgeInsets.only(right: 8),
            child: ActionChip(label: Text(Texts.t('mode.$mode')), onPressed: _modeSheet),
          ),
        ],
      ),
      body: Column(children: [
        if (ctl.error != null) MaterialBanner(content: Text(ctl.error!), actions: [TextButton(onPressed: () => ctl.sid.isEmpty ? null : ctl.open(ctl.sid), child: Text(Texts.t('conv.retry')))]),
        Expanded(
          child: ctl.items.isEmpty
              ? Center(child: Padding(padding: const EdgeInsets.all(24), child: Text(Texts.t('chat.empty'), textAlign: TextAlign.center)))
              : Stack(children: [Positioned.fill(child: ListView.builder(
                  controller: scroll,
                  padding: const EdgeInsets.fromLTRB(12, 8, 12, 8),
                  itemCount: ctl.items.length + (ctl.busy ? 1 : 0),
                  itemBuilder: (c, i) {
                    if (i >= ctl.items.length) return Padding(padding: const EdgeInsets.all(12), child: Row(children: [const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2)), const SizedBox(width: 10), Text(Texts.t('chat.working'))]));
                    return i == _lastAnswer() ? KeyedSubtree(key: lastAnswerKey, child: _item(ctl.items[i])) : _item(ctl.items[i]);
                  },
                )),
                if (_farFromEnd)
                  Positioned(
                    right: 14,
                    bottom: 14,
                    child: Material(
                      color: Theme.of(context).colorScheme.surfaceContainerHighest,
                      elevation: 3,
                      shape: const CircleBorder(),
                      child: IconButton(
                        key: const ValueKey('chat-down'),
                        tooltip: Texts.t('chat.down'),
                        constraints: const BoxConstraints(minWidth: 48, minHeight: 48),
                        icon: const Icon(Icons.arrow_downward),
                        onPressed: _toEnd,
                      ),
                    ),
                  ),
              ]),
        ),
        _composer(),
      ]),
    );
  }

  int _lastAnswer() => ctl.items.lastIndexWhere((x) => x.kind == 'assistant');

  Widget _item(ChatItem it) {
    final theme = Theme.of(context);
    if (it.kind == 'note') {
      final waiting = it.how == 'queue' && !it.over;
      return Padding(
        padding: const EdgeInsets.symmetric(vertical: 4),
        child: Column(children: [
          Center(child: Text(it.text, style: theme.textTheme.bodySmall, textAlign: TextAlign.center)),
          if (waiting)
            Wrap(alignment: WrapAlignment.center, spacing: 8, children: [
              TextButton(style: TextButton.styleFrom(minimumSize: const Size(48, 48)), onPressed: () => _tell(() => ctl.promote(it)), child: Text(Texts.t('chat.promote'))),
              TextButton(style: TextButton.styleFrom(minimumSize: const Size(48, 48)), onPressed: () => _confirmDrop(it), child: Text(Texts.t('chat.drop'))),
            ]),
        ]),
      );
    }
    if (it.kind == 'user') {
      return Align(
        alignment: Alignment.centerRight,
        child: Padding(
          padding: const EdgeInsets.symmetric(vertical: 6),
          child: Column(crossAxisAlignment: CrossAxisAlignment.end, children: [
            Container(
              constraints: BoxConstraints(maxWidth: MediaQuery.of(context).size.width * 0.86),
              padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
              decoration: BoxDecoration(color: theme.colorScheme.primaryContainer, borderRadius: BorderRadius.circular(16)),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                if (it.files.isNotEmpty) Padding(padding: const EdgeInsets.only(bottom: 4), child: Text(it.files.join(' · '), style: theme.textTheme.bodySmall)),
                SelectableText(it.text),
              ]),
            ),
            Row(mainAxisSize: MainAxisSize.min, children: [
              _stamp(it.ts),
              IconButton(tooltip: Texts.t('chat.copy'), visualDensity: VisualDensity.compact, iconSize: 18, icon: const Icon(Icons.copy_outlined), onPressed: () => _copy(it.text)),
            ]),
          ]),
        ),
      );
    }
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 6),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        for (final b in it.blocks) _block(b),
        if (it.done && it.answerText.isNotEmpty)
          Row(children: [
            _stamp(it.ts),
            IconButton(tooltip: Texts.t('chat.copy'), visualDensity: VisualDensity.compact, iconSize: 18, icon: const Icon(Icons.copy_outlined), onPressed: () => _copy(it.answerText)),
            IconButton(tooltip: Texts.t('chat.speak'), visualDensity: VisualDensity.compact, iconSize: 18, icon: const Icon(Icons.volume_up_outlined), onPressed: () => widget.voice.speak(it.answerText)),
            TextButton.icon(onPressed: ctl.busy ? null : () => _branch(it), icon: const Icon(Icons.call_split, size: 18), label: Text(Texts.t('chat.branch'))),
          ]),
        if (it.meta.isNotEmpty) Text(it.meta, style: theme.textTheme.bodySmall),
      ]),
    );
  }

  Widget _stamp(double ts) {
    if (ts <= 0) return const SizedBox.shrink();
    final d = DateTime.fromMillisecondsSinceEpoch((ts * 1000).round());
    final hh = d.hour.toString().padLeft(2, '0'), mm = d.minute.toString().padLeft(2, '0');
    return Padding(padding: const EdgeInsets.symmetric(horizontal: 6), child: Text('$hh:$mm', style: Theme.of(context).textTheme.bodySmall));
  }

  Widget _block(Block b) {
    final theme = Theme.of(context);
    switch (b.t) {
      case 'text':
        return AnswerView(text: b.s, api: widget.api, sid: ctl.sid, onFile: _saveFile);
      case 'reasoning':
        if (b.s.trim().isEmpty) return const SizedBox.shrink();
        return Card(
          margin: const EdgeInsets.symmetric(vertical: 4),
          child: ExpansionTile(
            dense: true,
            onExpansionChanged: (open) { if (open) stickToEnd = false; },        // a box the person opened is read where it is, not left above the end the chat follows
            leading: const Icon(Icons.psychology_outlined, size: 20),
            title: Text(Texts.t('chat.reasoning'), style: theme.textTheme.bodyMedium),
            children: [
              Padding(padding: const EdgeInsets.fromLTRB(14, 0, 14, 4), child: SelectableText(b.s, style: theme.textTheme.bodySmall)),
              Align(alignment: Alignment.centerRight, child: IconButton(iconSize: 18, tooltip: Texts.t('chat.copy'), icon: const Icon(Icons.copy_outlined), onPressed: () => _copy(b.s))),
            ],
          ),
        );
      case 'tool':
        return _tool(b);
      case 'job':
        return JobBlock(block: b);
      case 'ask':
        return _ask(b);
      case 'blocked':
        return Card(
          color: theme.colorScheme.errorContainer,
          child: Padding(
            padding: const EdgeInsets.all(12),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(b.detail.isEmpty ? b.reason : b.detail),
              Row(children: [TextButton(onPressed: () => ctl.control('resume'), child: Text(Texts.t('chat.resume'))), TextButton(onPressed: () => ctl.control('close'), child: Text(Texts.t('chat.close')))]),
            ]),
          ),
        );
      default:
        return Padding(padding: const EdgeInsets.symmetric(vertical: 2), child: Text(b.s, style: theme.textTheme.bodySmall));
    }
  }

  Widget _tool(Block b) {
    final theme = Theme.of(context);
    final made = RegExp(r'^\[file:([a-f0-9]{12}):([^\]]{1,120})\]').firstMatch(b.output);
    final wrote = (b.name == 'write_file' || b.name == 'edit_file') && b.status == 'ok' && b.args['path'] is String ? b.args['path'] as String : '';
    return Card(
      margin: const EdgeInsets.symmetric(vertical: 3),
      child: ExpansionTile(
        dense: true,
        onExpansionChanged: (open) { if (open) stickToEnd = false; },
        leading: Icon(b.status == 'failed' ? Icons.error_outline : b.status == 'ok' ? Icons.check_circle_outline : Icons.hourglass_empty, size: 18),
        title: Text('${b.name} · ${Texts.t('chat.tool.${b.status}')}', style: theme.textTheme.bodySmall),
        children: [
          if (made != null) Align(alignment: Alignment.centerLeft, child: TextButton.icon(onPressed: () => _saveFile('file', made.group(1)!, made.group(2)!), icon: const Icon(Icons.download), label: Text(Texts.t('chat.save', [made.group(2)])))),
          if (wrote.isNotEmpty) Align(alignment: Alignment.centerLeft, child: TextButton.icon(onPressed: () => _saveFile('path', wrote, wrote.split(RegExp(r'[\\/]')).last), icon: const Icon(Icons.download), label: Text(Texts.t('chat.save', [wrote.split(RegExp(r'[\\/]')).last])))),
          if (b.args.isNotEmpty) Padding(padding: const EdgeInsets.fromLTRB(14, 0, 14, 6), child: SelectableText(b.args.toString(), style: const TextStyle(fontFamily: 'monospace', fontSize: 12))),
          if (b.output.isNotEmpty) Padding(padding: const EdgeInsets.fromLTRB(14, 0, 14, 10), child: SelectableText(b.output, style: const TextStyle(fontFamily: 'monospace', fontSize: 12))),
        ],
      ),
    );
  }

  Widget _ask(Block b) {
    final theme = Theme.of(context);
    final done = b.answered != null;
    if (b.mode == 'confirm' && (b.instructions.isNotEmpty || b.hook.isNotEmpty)) {
      return OutsideAskCard(key: ValueKey('outside-${b.id}'), block: b, onAnswer: (value) async {
        try {
          await ctl.answer(b, value);
        } on ApiError catch (e) {
          _say(e.message);
        }
      });
    }
    if (b.kind == 'code') return _CodeCard(key: ValueKey('code-${b.id}'), question: b.question, done: done, onSend: (code) => ctl.answer(b, code));
    if (b.kind == 'questions') {
      return QuestionsCard(
        key: ValueKey('ask-${b.id}'),
        questions: b.questions,
        intro: b.intro,
        answered: b.answered,
        onSend: (value, how) async {
          try {
            await ctl.answerCard(b, value, how);
            if (how == 'chat') inputFocus.requestFocus();
          } on ApiError catch (e) {
            _say(e.message);
          }
        },
      );
    }
    String label(Map<String, dynamic> o) {
      final v = '${o['value']}';
      if (b.kind == 'llm_handover') {
        var name = '${o['name'] ?? ''}';
        if (name.isEmpty) {
          final routes = b.facts['routes'];
          for (final r in routes is List ? routes : const []) {
            if (r is Map && '${r['value']}' == v) name = '${r['name'] ?? ''}';
          }
        }
        if (v.startsWith('use:')) return Texts.t('chat.handover.use', [name.isEmpty ? Texts.t('chat.route.local') : name]);
        return Texts.t(v == 'retry' ? 'chat.handover.retry' : v == 'later' ? 'chat.handover.later' : v == 'stop' ? 'chat.handover.stop' : 'chat.handover.manual');
      }
      if (b.kind == 'self_limit') return Texts.t(v == 'develop' ? 'chat.limit.develop' : v == 'other' ? 'chat.limit.other' : v == 'confirm' ? 'chat.limit.yes' : 'chat.limit.wait');
      if (b.mode == 'confirm' && b.kind != 'parked_question') {
        if (v == 'always') return Texts.t('chat.always', ['${o['rule'] ?? ''}']);
        if (v == 'chat') return Texts.t('chat.chat', ['${o['rule'] ?? ''}']);
        return Texts.t(v == 'confirm' ? (b.kind == 'permission' ? 'chat.once' : 'chat.yes') : 'chat.no');
      }
      return '${o['label'] ?? v}';
    }

    String question = b.question;
    if (b.ownCode.isNotEmpty) {
      question = Texts.t(b.ownCode == 'install' ? 'ask.own.install' : 'ask.own.change', ['${b.name} ${b.args.toString().length > 200 ? b.args.toString().substring(0, 200) : b.args}']);
    } else if (b.kind == 'permission') {
      question = '${b.question}\n${b.name} ${b.args.toString().length > 200 ? b.args.toString().substring(0, 200) : b.args}';
    }
    if (b.kind == 'llm_handover') {
      final from = '${b.facts['from'] ?? ''}';
      final said = Texts.t('chat.q.llm_handover', [from.isEmpty ? Texts.t('chat.route.local') : from, routeWhy(b.facts)]);
      question = said.isEmpty ? said : said[0].toUpperCase() + said.substring(1);
    }
    if (b.kind == 'self_limit') {
      String bare(Object? s) => '${s ?? ''}'.replaceAll(RegExp(r'[.]+$'), '');
      final tool = '${b.facts['tool'] ?? ''}', other = bare(b.facts['alternative']);
      final what = '${bare(b.facts['what'])}${tool.isEmpty ? '' : ' ($tool)'}';
      question = b.facts['step'] == 'meanwhile'
          ? Texts.t('chat.limit.meanwhile', [what, other])
          : [
              Texts.t('chat.limit.q.${b.facts['limit']}', [what]),
              if (other.isNotEmpty) Texts.t('chat.limit.alt', [other]),
              Texts.t('chat.limit.ask'),
            ].join(' ');
    }
    return Card(
      color: theme.colorScheme.secondaryContainer,
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(question),
          const SizedBox(height: 8),
          Wrap(spacing: 8, runSpacing: 4, children: [
            for (final o in b.options)
              (b.mode == 'confirm' && o['value'] == 'confirm'
                  ? FilledButton(onPressed: done ? null : () => ctl.answer(b, '${o['value']}'), child: Text(label(o)))
                  : OutlinedButton(onPressed: done ? null : () => ctl.answer(b, '${o['value']}'), child: Text(label(o)))),
          ]),
          if (done && (b.answered ?? '').isNotEmpty) Padding(padding: const EdgeInsets.only(top: 6), child: Text(Texts.t('chat.answered', [b.answered]), style: theme.textTheme.bodySmall)),
        ]),
      ),
    );
  }

  Widget _composer() {
    final voice = widget.voice;
    return SafeArea(
      top: false,
      child: Container(
        decoration: BoxDecoration(border: Border(top: BorderSide(color: Theme.of(context).dividerColor))),
        padding: const EdgeInsets.fromLTRB(6, 6, 6, 6),
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          if (attached.isNotEmpty || uploading.isNotEmpty)
            SizedBox(
              height: 40,
              child: ListView(scrollDirection: Axis.horizontal, children: [
                for (final a in attached) Padding(padding: const EdgeInsets.only(right: 6), child: InputChip(label: Text(a.name, overflow: TextOverflow.ellipsis), onDeleted: () => setState(() => attached.remove(a)))),
                if (uploading.isNotEmpty) Padding(padding: const EdgeInsets.only(right: 6), child: Chip(label: Text(Texts.t('plus.uploading', [uploading])))),
              ]),
            ),
          if (_longActive)
            Align(
              alignment: Alignment.centerLeft,
              child: InputChip(
                key: const ValueKey('long-chip'),
                avatar: const Icon(Icons.article_outlined, size: 18),
                label: Text(Texts.t('la.open.on')),
                onPressed: _longAnswer,
                onDeleted: () async {
                  _longArmed = '';
                  await widget.settings.setLongOn(ctl.sid, false);
                  if (mounted) setState(() {});
                },
              ),
            ),
          for (final slot in ctl.modTrees.keys)
            Padding(
              padding: const EdgeInsets.fromLTRB(12, 0, 12, 6),
              child: Card(
                margin: EdgeInsets.zero,
                child: Padding(
                  padding: const EdgeInsets.all(8),
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    if (slot != 'band' && '${ctl.modTrees[slot]!['title']}'.isNotEmpty) Text('${ctl.modTrees[slot]!['title']}', style: Theme.of(context).textTheme.labelMedium),
                    ModTreeView(tree: ctl.modTrees[slot]!['tree'] as Map<String, dynamic>, onPress: (k, v) => ctl.modPress(k, v)),
                  ]),
                ),
              ),
            ),
          if (ctl.modStatus.isNotEmpty) Padding(padding: const EdgeInsets.fromLTRB(12, 0, 12, 4), child: Text(ctl.modStatus, style: Theme.of(context).textTheme.bodySmall)),
          SuggestionChips(
            items: ctl.suggestions,
            onPick: (p) {
              input.text = p;
              input.selection = TextSelection.collapsed(offset: p.length);
              inputFocus.requestFocus();
            },
          ),
          Row(crossAxisAlignment: CrossAxisAlignment.end, children: [
            IconButton(style: _bar, tooltip: '+', icon: const Icon(Icons.add_circle_outline), onPressed: _plus),
            Expanded(
              child: TextField(
                controller: input,
                focusNode: inputFocus,
                scrollController: _inputScroll,
                minLines: 1,
                maxLines: 6,
                textCapitalization: TextCapitalization.sentences,
                decoration: InputDecoration(hintText: voice.listening ? Texts.t('chat.hint.listen') : Texts.t(ctl.busy ? 'chat.hint.busy' : 'chat.hint'), border: const OutlineInputBorder(), isDense: true),
              ),
            ),
            Listener(
              onPointerDown: (_) => _micDown(),
              onPointerUp: (_) => _micUp(),
              onPointerCancel: (_) => _micUp(),
              child: IconButton(
                style: _bar,
                tooltip: 'mic',
                icon: Stack(clipBehavior: Clip.none, children: [
                  Icon(voice.listening ? Icons.mic : Icons.mic_none, color: voice.listening ? Colors.redAccent : null),
                  if (voice.listening && _dictKeep) const Positioned(right: -6, bottom: -4, child: Icon(Icons.all_inclusive, size: 12, color: Colors.redAccent)),
                ]),
                onPressed: _micTap,
              ),
            ),
            // While the agent works the person can both stop it and write to it: the harness decides whether the
            // message steers the task, waits or is urgent (tadamoo/router.py).
            if (ctl.busy) IconButton(style: _bar, tooltip: Texts.t('chat.stop'), icon: const Icon(Icons.stop_circle_outlined), onPressed: ctl.stop),
            IconButton(style: _bar, tooltip: Texts.t('chat.send'), icon: const Icon(Icons.send), onPressed: _send),
          ]),
        ]),
      ),
    );
  }
}


/// A second-factor code: typed here, it goes to the tool and nowhere else. A card of its own so what is typed stays while the page redraws.
class _CodeCard extends StatefulWidget {
  const _CodeCard({super.key, required this.question, required this.done, required this.onSend});
  final String question;
  final bool done;
  final void Function(String code) onSend;
  @override
  State<_CodeCard> createState() => _CodeCardState();
}

class _CodeCardState extends State<_CodeCard> {
  final code = TextEditingController();
  @override
  void dispose() {
    code.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(widget.question),
          const SizedBox(height: 8),
          Row(children: [
            Expanded(child: TextField(controller: code, obscureText: true, enabled: !widget.done, keyboardType: TextInputType.number, decoration: const InputDecoration(isDense: true, border: OutlineInputBorder()))),
            const SizedBox(width: 8),
            FilledButton(onPressed: widget.done ? null : () => widget.onSend(code.text.trim()), child: Text(Texts.t('chat.send'))),
          ]),
        ]),
      ),
    );
  }
}
