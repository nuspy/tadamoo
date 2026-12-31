import 'dart:async';
import 'dart:math';

import 'package:flutter/foundation.dart';

import 'api.dart';
import 'i18n.dart';
import 'settings.dart';

const shownOutput = 1500;

/// Why the chosen model did not take a call: in the app's language when the harness names the reason, else the provider's own words.
String routeWhy(Map<String, dynamic> f) {
  final code = '${f['why_code'] ?? ''}';
  if (code == 'unreachable' || code == 'no_model') return Texts.t('chat.route.why.$code');
  return '${f['why'] ?? ''}'.replaceAll(RegExp(r'[.]+$'), '');
}

/// One conversation as the server lists it.
class SessionInfo {
  SessionInfo(this.raw);
  final Map<String, dynamic> raw;
  String get id => '${raw['id']}';
  String get title => '${raw['title'] ?? ''}';
  String get workspace => '${raw['workspace'] ?? ''}';
  String get state => '${raw['state'] ?? ''}';
  String get mode => '${raw['mode'] ?? 'default'}';
  bool get favorite => raw['favorite'] == true;
  double get updated => (raw['updated'] as num?)?.toDouble() ?? 0;
  bool get busy => state == 'busy' || state == 'starting' || state == 'asking';

  /// What the agent is for in this conversation (general when the server says nothing).
  String get role => '${raw['role'] ?? 'general'}';

  /// The personality or colleague the conversation speaks as ('' for none).
  String get persona => '${raw['persona'] ?? ''}';

  /// Whether every real question of the conversation goes to the council first (kept on the PC with the conversation).
  bool get council => raw['council'] == true;

  /// How present pictures and charts are in the conversation ('' = not at all).
  String get images => '${raw['images'] ?? ''}';
  String get charts => '${raw['charts'] ?? ''}';
}

/// A piece of a background command's output: what it wrote to its error stream is told apart from the rest.
class JobSeg {
  JobSeg(this.err, this.text);
  final bool err;
  final String text;
}

/// The most pieces of a background command's output kept; older ones go first.
const maxJobSegs = 400;

/// A part of an answer, in the order things happened: text, reasoning, a tool step, a question, a note.
class Block {
  Block(this.t, {this.s = '', this.id = '', this.name = ''});
  String t; // text, reasoning, tool, job, ask, blocked, note
  String s; // the text; for a job, its command
  String id;
  String name;
  Map<String, dynamic> args = {};
  String status = 'running';
  String output = '';
  String mode = '';
  String kind = '';
  String question = '';
  String intro = '';
  List<Map<String, dynamic>> options = [];
  List<Map<String, dynamic>> questions = []; // a card of questions: single, multi, free and confirm
  Map<String, dynamic> facts = {};
  String? answered;
  String reason = '';
  String detail = '';
  bool over = false;

  /// Set on a question when text from outside gave orders to the AI (where it came from) or a hook of the person's asks (its name).
  String instructions = '';
  String hook = '';

  /// Set when the call would change TaDaMoo's own code ("change") or put such a change in use ("install").
  String ownCode = '';

  /// A background command (t == 'job'): status is running, finished or killed; the exit code once it ended; its output as it was written.
  int? code;
  int n = 0;
  final List<JobSeg> segs = [];
}

class ChatItem {
  ChatItem(this.kind, {this.text = '', this.ts = 0, this.turn = ''});
  final String kind; // user, assistant, note
  String text;
  double ts;
  String turn;
  final List<Block> blocks = [];
  List<String> files = [];
  bool done = false;
  String meta = '';
  String how = '';
  bool over = false;

  /// The answer's own text, for copying and for reading aloud.
  String get answerText => blocks.where((b) => b.t == 'text').map((b) => b.s).join('\n\n').trim();
}

/// The conversation that is open: its messages, kept up to date by asking the server for what happened since the last time.
class ChatController extends ChangeNotifier {
  ChatController(this.api, this.settings);
  final Api api;
  final AppSettings settings;

  String sid = '';
  SessionInfo? info;
  final List<ChatItem> items = [];
  Map<String, Map<String, dynamic>> modTrees = {}; // what the mods of the conversation draw now, by slot: `band` above the prompt, `pane:<id>` for a pane
  String modStatus = '';
  List<Map<String, String>> suggestions = []; // the next-message chips under the last answer; a tap fills the message box
  String state = 'dormant';
  int _after = 0;
  Timer? _timer;
  bool _disposed = false;
  bool polling = false;
  String? error;
  final Map<String, ChatItem> _byTurn = {};
  ChatItem? _current;
  double? _stamp;
  void Function(ChatItem answer)? onAnswerDone;

  bool get busy => state == 'busy' || state == 'starting' || state == 'asking';
  bool get ready => sid.isNotEmpty;

  // ---- opening ----
  Future<void> open(String id) async {
    _timer?.cancel();
    sid = id;
    items.clear();
    _byTurn.clear();
    _current = null;
    _after = 0;
    error = null;
    try {
      final h = await api.get('/api/agent/sessions/$id/history');
      info = SessionInfo(Map<String, dynamic>.from(h['session'] as Map));
      state = info!.state;
      if (state == 'busy' || state == 'starting' || state == 'asking') {
        items.clear();
        _byTurn.clear();
        _current = null;
        final e = await api.get('/api/agent/sessions/$id/events', query: {'after': '0'});
        _applyAll(e);
      } else {
        _fromHistory((h['messages'] as List?) ?? const []);
        final e = await api.get('/api/agent/sessions/$id/events', query: {'after': '0'});
        _after = (e['next'] as num?)?.toInt() ?? 0;
        _showWaiting(info!.raw);
      }
    } on ApiError catch (e) {
      error = e.message;
    }
    notifyListeners();
    _schedule();
  }

  /// A new conversation, made in a folder (empty: the Chat's own), with the options the person chose.
  Future<void> create({String workspace = '', required NewChat options}) async {
    _endVolatile();                                       // the conversation this one replaces, when it was volatile, goes now
    final r = await api.post('/api/agent/sessions', {
      if (workspace.isNotEmpty) 'workspace': workspace,
      ...options.body(),
    });
    final rec = Map<String, dynamic>.from(r['session'] as Map);
    sid = '${rec['id']}';
    info = SessionInfo(rec);
    state = info!.state;
    if (options.volatile) {                               // volatile: it lives while this window is open; a beat says so, leaving it ends it
      _volatile = true;
      _beat?.cancel();
      _beat = Timer.periodic(const Duration(seconds: 20), (_) => api.post('/api/agent/sessions/volatile/ping', {'window': NewChat.window}).catchError((_) => <String, dynamic>{}));
    }
    items.clear();
    _byTurn.clear();
    _current = null;
    _after = 0;
    notifyListeners();
    _schedule();
  }

  bool _volatile = false;
  Timer? _beat;

  /// Takes a volatile conversation away at once (the server also does it, after a while, when the beat stops).
  void _endVolatile() {
    _beat?.cancel();
    if (_volatile) {
      _volatile = false;
      api.post('/api/agent/sessions/volatile/end', {'window': NewChat.window}).catchError((_) => <String, dynamic>{});
    }
  }

  @override
  void dispose() {
    _disposed = true;
    _timer?.cancel();
    _endVolatile();
    super.dispose();
  }

  void pause() => _timer?.cancel();
  void resume() => _schedule();

  // ---- following ----
  void _schedule([bool fast = false]) {
    _timer?.cancel();
    if (_disposed || sid.isEmpty) return;
    _timer = Timer(Duration(milliseconds: fast || busy ? 350 : 3000), _poll);
  }

  Future<void> _poll() async {
    if (_disposed || sid.isEmpty || polling) return;
    polling = true;
    try {
      final e = await api.get('/api/agent/sessions/$sid/events', query: {'after': '$_after'});
      error = null;
      final before = state;
      final had = (e['events'] as List?)?.length ?? 0;
      _applyAll(e);
      if (had > 0 || before != state) notifyListeners();
    } on ApiError catch (e) {
      error = e.message;
      if (e.status == 404) {
        sid = '';
      }
      notifyListeners();
    } finally {
      polling = false;
    }
    _schedule();
  }

  /// Applies events as the server sent them (for the tests, which have no server).
  @visibleForTesting
  void applyEvents(List<Map<String, dynamic>> events) => _applyAll({'events': events});

  void _applyAll(Map<String, dynamic> e) {
    for (final ev in (e['events'] as List? ?? const [])) {
      if (ev is Map) _apply(Map<String, dynamic>.from(ev));
    }
    _after = (e['next'] as num?)?.toInt() ?? _after;
    state = '${e['state'] ?? state}';
  }

  // ---- the view model ----
  double _now() => _stamp ?? DateTime.now().millisecondsSinceEpoch / 1000;

  ChatItem _assistant(String turn) {
    if (turn.isNotEmpty && _byTurn.containsKey(turn)) return _current = _byTurn[turn]!;
    if (turn.isEmpty && _current != null && !_current!.done) return _current!;
    final a = ChatItem('assistant', ts: _now(), turn: turn);
    _current = a;
    if (turn.isNotEmpty) _byTurn[turn] = a;
    items.add(a);
    return a;
  }

  void _note(String text, {String turn = '', String how = ''}) => items.add(ChatItem('note', text: text, ts: _now(), turn: turn)..how = how);

  void _textBlock(String kind, String text, String turn) {
    final a = _assistant(turn);
    final last = a.blocks.isEmpty ? null : a.blocks.last;
    if (last != null && last.t == kind) {
      last.s += text;
      return;
    }
    if (last != null && last.t == 'reasoning') last.over = true;
    a.blocks.add(Block(kind, s: text));
  }

  Block _addBlock(Block b, String turn) {
    final a = _assistant(turn);
    if (a.blocks.isNotEmpty && a.blocks.last.t == 'reasoning') a.blocks.last.over = true;
    a.blocks.add(b);
    return b;
  }

  Block? _toolBlock(String id) {
    for (final it in items) {
      for (final b in it.blocks) {
        if (b.t == 'tool' && b.id == id) return b;
      }
    }
    return null;
  }

  /// A field the server may leave out, send as text or as a list of texts, as plain text ('' when empty).
  static String _textOf(Object? v) {
    if (v == null || v == false) return '';
    if (v is List) return v.map((x) => '$x').where((x) => x.isNotEmpty).join(', ');
    return '$v'.trim();
  }

  /// The block of a background command, made when its first event arrives.
  Block _jobBlock(Map<String, dynamic> e, String turn) {
    final id = '${e['job']}';
    for (final it in items) {
      for (final b in it.blocks) {
        if (b.t == 'job' && b.id == id) return b;
      }
    }
    final b = Block('job', id: id, s: '${e['command'] ?? ''}');
    b.n = int.tryParse(id.replaceAll(RegExp(r'\D+'), '')) ?? 0;
    return _addBlock(b, turn);
  }

  void _apply(Map<String, dynamic> e) {
    _stamp = (e['t'] as num?)?.toDouble();
    try {
      _applyEvent(e);
    } finally {
      _stamp = null;
    }
  }

  /// What waited for the person when the conversation was opened: a card of questions and the chips of the last answer.
  void _showWaiting(Map<String, dynamic> raw) {
    final q = raw['question'];
    if (q is Map && q['kind'] == 'questions' && q['questions'] is List && (q['questions'] as List).isNotEmpty) {
      _applyEvent({'event': 'ask', 'id': q['id'], 'mode': 'question', 'kind': 'questions', 'question': q['question'], 'intro': q['intro'], 'questions': q['questions']});
      _current?.done = true;
    }
    final s = raw['suggestions'];
    if (s is List) _applyEvent({'event': 'suggestions', 'items': s});
  }

  /// The one line that follows a long answer being written in parts; the corrected text, when it comes, replaces the text shown so far.
  void _longNote(String turn, Map<String, dynamic> d) {
    final a = _assistant(turn);
    final what = '${d['event']}';
    if (what == 'revised') {
      for (var i = a.blocks.length - 1; i >= 0; i--) {
        if (a.blocks[i].t == 'text') {
          a.blocks[i].s = '${d['text'] ?? ''}';
          break;
        }
      }
      return;
    }
    int n(String k) => d[k] is num ? (d[k] as num).toInt() : 0;
    String why(Object? r) {
      final s = '$r';
      const known = ['not_found', 'ambiguous', 'too_short', 'spans_blocks', 'protected', 'heading', 'table', 'limit'];
      return Texts.t(known.contains(s) ? 'la.r.$s' : s == 'rejected_length' ? 'la.r.length' : s.startsWith('rejected') ? 'la.r.rejected' : 'la.r.invalid');
    }

    String text = '';
    switch (what) {
      case 'estimate':
        text = Texts.t(d['long'] == true ? 'la.p.estimate' : 'la.p.short', [n('words')]);
        break;
      case 'plan':
        text = Texts.t('la.p.plan', [(d['segments'] as List?)?.length ?? 0]);
        break;
      case 'segment_start':
        text = Texts.t('la.p.part', [n('index'), n('of')]);
        break;
      case 'segment_progress':
        text = Texts.t('la.p.words', [n('index'), n('words')]);
        break;
      case 'segment_done':
        text = Texts.t('la.p.done', [n('index'), n('of'), n('words')]);
        break;
      case 'review':
        text = Texts.t('la.p.review', [n('round'), n('of')]);
        break;
      case 'fix':
        text = d['status'] == 'applied' ? Texts.t('la.p.fix.ok', [n('n'), n('of'), n('chunk')]) : Texts.t('la.p.fix.no', [n('n'), n('of'), n('chunk'), why(d['reason'])]);
        break;
      case 'done':
        final unapplied = (d['unapplied'] as List?)?.length ?? 0;
        final warnings = ((d['warnings'] as List?) ?? const []).whereType<Map>().toList();
        text = Texts.t('la.summary', [n('words'), n('target_words'), n('segments'), n('of')]);
        if (n('applied') > 0 || unapplied > 0) text += ' ${Texts.t('la.fixes', [n('applied'), unapplied])}';
        if (warnings.isNotEmpty) text += ' ${Texts.t('la.warn', [warnings.length, warnings.take(6).map((w) => '${w['segment']}: ${w['code']}').join('; ')])}';
        break;
    }
    if (text.isEmpty) return;
    for (final b in a.blocks) {
      if (b.t == 'note' && b.kind == 'long') {
        b.s = text;
        return;
      }
    }
    a.blocks.add(Block('note', s: text)..kind = 'long');
  }

  /// A waiting request has begun (or was taken out): its note loses the buttons.
  void _started(String turn) {
    if (turn.isEmpty) return;
    for (final it in items) {
      if (it.kind == 'note' && it.turn == turn && !it.over) it.over = true;
    }
  }

  void _closeQuestions() {
    for (final it in items) {
      for (final b in it.blocks) {
        if (b.t == 'ask' && b.mode == 'question' && b.answered == null) b.answered = '';
      }
    }
  }

  void _applyEvent(Map<String, dynamic> e) {
    final turn = '${e['turn'] ?? ''}';
    switch ('${e['event']}') {
      case 'user':
        _closeQuestions();
        suggestions = [];
        items.add(ChatItem('user', text: '${e['text'] ?? ''}', ts: _now())..files = ((e['attachments'] as List?) ?? const []).map((x) => x is Map ? '${x['name']}' : '$x').toList());
        break;
      case 'accepted':
      case 'started':
        if (e['event'] == 'accepted') suggestions = [];
        _started(turn);
        _assistant(turn);
        break;
      case 'queued': // the person's own bubble is already there
        break;
      case 'routed': // what the harness did with a message that came while it was working: added to the task, waiting, urgent, or run beside it
        final how = '${e['how'] ?? ''}';
        final position = e['position'] is num ? (e['position'] as num).toInt() : 0;
        _note(Texts.t('chat.routed.$how', [position]), turn: turn, how: how);
        break;
      case 'mod_dropped': // a mod refused the person's message: nothing entered, the reason is a note
        _note('${e['reason'] ?? ''}', turn: turn);
        break;
      case 'dropped': // a waiting request was taken out of the queue
        _started(turn);
        _note(Texts.t('chat.dropped'), turn: turn);
        break;
      case 'woke':
        _note('${e['text'] ?? ''}'.replaceFirst(RegExp(r'^\[planner\]\s*'), ''), turn: turn);
        _assistant(turn);
        break;
      case 'delta':
        _textBlock(e['kind'] == 'reasoning' ? 'reasoning' : 'text', '${e['text'] ?? ''}', turn);
        break;
      case 'mode':
        final m = '${e['mode']}';
        if (info != null) info!.raw['mode'] = m;
        _note('${Texts.t('chat.mode')}: ${Texts.t('mode.$m')}');
        break;
      case 'persona':
        if (info != null) info!.raw['persona'] = '${e['slug'] ?? ''}';
        break;
      case 'council':
        if (e['state'] != null) {
          _note(Texts.t('council.state.${e['state']}'));
        } else {
          if (info != null) info!.raw['council'] = e['on'] == true;
          _note(Texts.t(e['on'] == true ? 'council.now.on' : 'council.now.off'));
        }
        break;
      case 'role':
        final r = '${e['role']}';
        if (info != null) info!.raw['role'] = r;
        _note(Texts.t('chat.role.now', [Texts.t('role.$r')]));
        break;
      case 'job': // a background command: its own block, with its state and exit code
        final j = _jobBlock(e, turn);
        j.status = '${e['state'] ?? j.status}';
        if (e['exit_code'] is num) j.code = (e['exit_code'] as num).toInt();
        break;
      case 'job_output':
        final j = _jobBlock(e, turn);
        j.segs.add(JobSeg(e['stream'] == 'err', '${e['text'] ?? ''}'));
        if (j.segs.length > maxJobSegs) j.segs.removeRange(0, j.segs.length - maxJobSegs);
        break;
      case 'route': // another model than the chosen one answered, or the chosen one is back
        String or(Object? s) => '${s ?? ''}'.isEmpty ? Texts.t('chat.route.local') : '$s';
        final said = e['back'] == true
            ? Texts.t('chat.route.back', [or(e['label'])])
            : Texts.t('chat.route.other', [or(e['label']), or(e['chosen']), routeWhy(e)]);
        _addBlock(Block('note', s: said.isEmpty ? said : said[0].toUpperCase() + said.substring(1)), turn);
        break;
      case 'auto_approved': // the technical session let this call through in the person's place
        final args = '${e['arguments'] ?? ''}';
        _addBlock(Block('note', s: Texts.t('chat.autoapproved', ['${e['tool'] ?? ''}', args.length > 160 ? args.substring(0, 160) : args])), turn);
        break;
      case 'agent':
        final d = e['data'] is Map ? Map<String, dynamic>.from(e['data'] as Map) : <String, dynamic>{};
        final type = '${d['type']}';
        if (type == 'assistant') {
          final a = _assistant(turn);
          if (!a.blocks.any((b) => b.t == 'text' || b.t == 'reasoning')) {
            if ('${d['reasoning'] ?? ''}'.isNotEmpty) _textBlock('reasoning', '${d['reasoning']}', turn);
            if ('${d['content'] ?? ''}'.isNotEmpty) _textBlock('text', '${d['content']}', turn);
          }
        } else if (type == 'tool_start') {
          if (d['name'] == 'ask_user') break;
          final b = Block('tool', id: '${d['call_id'] ?? ''}', name: '${d['name'] ?? ''}');
          b.args = d['arguments'] is Map ? Map<String, dynamic>.from(d['arguments'] as Map) : {};
          _addBlock(b, turn);
        } else if (type == 'tool_end') {
          if (d['name'] == 'ask_user') break;
          final b = _toolBlock('${d['call_id'] ?? ''}') ?? _addBlock(Block('tool', id: '${d['call_id'] ?? ''}', name: '${d['name'] ?? ''}'), turn);
          b.status = d['status'] == 'completed' ? 'ok' : 'failed';
          final out = '${d['output'] ?? ''}';
          b.output = out.length > shownOutput ? out.substring(0, shownOutput) : out;
        } else if (type == 'course_check') { // the watch on the course: a note to the agent, or a card for the person
          final key = d['stage'] == 'card' ? 'card' : d['kind'] == 'fold' ? 'fold' : 'note';
          _addBlock(Block('note', s: Texts.t('chat.course.$key', ['${d['problem'] ?? ''}'])), turn);
        } else if (type == 'completion_open') { // the final check still finds something after the agent answered its note: said to the person
          final found = '${d['found'] ?? ''}';
          _addBlock(Block('note', s: Texts.t('chat.completion.open', [found.length > 300 ? found.substring(0, 300) : found])), turn);
        } else if (type == 'completion_skipped') { // the final check could not be made: said to the person
          _addBlock(Block('note', s: Texts.t('chat.completion.skipped', [Texts.t('chat.completion.skipped.${d['reason'] ?? 'failed'}')])), turn);
        } else if (type == 'completion_check') { // the final check found something: the agent was told, once
          final note = '${d['note'] ?? ''}'.replaceFirst(RegExp(r'^\[harness\]\s*'), '');
          _addBlock(Block('note', s: Texts.t('chat.completion', ['${d['round'] ?? ''}', '${d['of'] ?? ''}', note.length > 200 ? note.substring(0, 200) : note])), turn);
        } else if (type == 'long_answer') { // the long answer the harness writes in parts: one line that follows it
          _longNote(turn, d);
        } else if (type == 'batch_interrupted') { // the person wrote something that changes the work: the rest of the calls was not run
          _addBlock(Block('note', s: Texts.t('chat.batch.interrupted', [d['skipped'] is num ? (d['skipped'] as num).toInt() : 0])), turn);
        }
        break;
      case 'ask':
      case 'pending':                                           // a question left for the person: answered like any other, whenever
        final b = Block('ask', id: '${e['id'] ?? ''}');
        b.mode = '${e['mode'] ?? ''}';
        final facts = e['facts'] is Map ? Map<String, dynamic>.from(e['facts'] as Map) : <String, dynamic>{};
        b.kind = '${e['kind'] ?? facts['kind'] ?? ''}';
        b.question = '${e['question'] ?? ''}';
        b.facts = facts;
        b.options = ((e['options'] as List?) ?? const []).whereType<Map>().map((o) => Map<String, dynamic>.from(o)).toList();
        b.intro = '${e['intro'] ?? ''}';
        b.questions = ((e['questions'] as List?) ?? const []).whereType<Map>().map((o) => Map<String, dynamic>.from(o)).toList();
        b.name = '${e['tool'] ?? ''}';
        b.instructions = _textOf(e['instructions']);
        b.hook = _textOf(e['hook']);
        b.ownCode = _textOf(e['own_code']);
        if (e['arguments'] is Map) b.args = Map<String, dynamic>.from(e['arguments'] as Map);
        _addBlock(b, turn);
        break;
      case 'intake': // what the harness assumed or left for the person before the agent began
        final assumed = ((e['assumptions'] as List?) ?? const []).map((x) => '$x').toList();
        final parked = ((e['parked'] as List?) ?? const []).map((x) => '$x').toList();
        final lines = [
          if (assumed.isNotEmpty) Texts.t('chat.intake.assumed', [assumed.join('; ')]),
          if (parked.isNotEmpty) Texts.t('chat.intake.parked', [parked.join('; ')]),
        ];
        if (lines.isNotEmpty) _addBlock(Block('note', s: lines.join(' ')), turn);
        break;
      case 'mod_ui':
        final text = e['text'] == null ? '' : '${e['text']}';
        if (e['kind'] == 'status') {
          modStatus = text;
        } else if (text.isNotEmpty) {                    // a toast or a line for the person: a note in the conversation
          _addBlock(Block('note', s: text), '${e['turn'] ?? ''}');
        }
        break;
      case 'mod_line':
        _addBlock(Block('note', s: '${e['plugin'] ?? ''}: ${e['line'] ?? ''}'), '${e['turn'] ?? ''}');
        break;
      case 'mod_tree':
        if (e['tree'] is Map) {
          modTrees[e['slot'] == null ? 'band' : '${e['slot']}'] = {'title': '${e['title'] ?? ''}', 'tree': Map<String, dynamic>.from(e['tree'] as Map)};
        } else {
          modTrees.remove('${e['slot']}');
        }
        break;
      case 'suggestions':
        suggestions = ((e['items'] as List?) ?? const [])
            .whereType<Map>()
            .map((o) => {'label': '${o['label'] ?? ''}', 'prompt': '${o['prompt'] ?? ''}', 'kind': '${o['kind'] ?? ''}'})
            .where((o) => o['prompt']!.isNotEmpty)
            .toList();
        break;
      case 'answered':
        for (final it in items) {
          for (final b in it.blocks) {
            if (b.t == 'ask' && b.id == '${e['ask']}') b.answered = '${e['value']}';
          }
        }
        break;
      case 'blocked':
        final b = Block('blocked');
        b.reason = '${e['reason'] ?? ''}';
        b.detail = '${e['detail'] ?? ''}';
        b.options = ((e['options'] as List?) ?? const []).whereType<Map>().map((o) => Map<String, dynamic>.from(o)).toList();
        _addBlock(b, turn);
        break;
      case 'retrying':
        _addBlock(Block('note', s: '${e['attempt']} · ${e['wait_s']} s'), turn);
        break;
      case 'done':
        final a = _assistant(turn);
        a.done = true;
        a.meta = e['stop_reason'] == 'cancelled' ? Texts.t('chat.cancelled') : ('${e['error'] ?? ''}');
        for (final b in a.blocks) {
          if (b.t == 'reasoning') b.over = true;
        }
        if (e['stop_reason'] == 'final' || e['stop_reason'] == null) onAnswerDone?.call(a);
        break;
      default:
        break;
    }
  }

  void _fromHistory(List messages) {
    for (final raw in messages) {
      if (raw is! Map) continue;
      final m = Map<String, dynamic>.from(raw);
      _stamp = (m['ts'] as num?)?.toDouble();
      final role = '${m['role']}';
      if (role == 'user') {
        final text = m['content'] is String ? m['content'] as String : '';
        if (text.startsWith('[harness]')) {
          _assistant('');
          _addBlock(Block('note', s: text.replaceFirst(RegExp(r'^\[harness\]\s*'), '')), '');
        } else {
          items.add(ChatItem('user', text: m['raw'] is String ? m['raw'] as String : text, ts: _now())..files = ((m['attachments'] as List?) ?? const []).map((x) => '$x').toList());
        }
      } else if (role == 'assistant') {
        final content = '${m['content'] ?? ''}';
        if (content.isNotEmpty) _textBlock('text', content, '');
        for (final tc in (m['tool_calls'] as List? ?? const [])) {
          if (tc is! Map) continue;
          final fn = tc['function'] is Map ? Map<String, dynamic>.from(tc['function'] as Map) : <String, dynamic>{};
          if (fn['name'] == 'ask_user') continue;
          final b = Block('tool', id: '${tc['id'] ?? ''}', name: '${fn['name'] ?? ''}')..status = 'ok';
          _addBlock(b, '');
        }
        if (_current != null) _current!.done = true;
      } else if (role == 'tool') {
        final b = _toolBlock('${m['tool_call_id'] ?? ''}');
        if (b != null) {
          final out = '${m['content'] ?? ''}';
          b.output = out.length > shownOutput ? out.substring(0, shownOutput) : out;
        }
      }
      _stamp = null;
    }
    _current = null;
  }

  // ---- talking ----
  /// An element a mod drew was pressed or changed: its handler runs in the mod, on the PC.
  Future<void> modPress(String key, Object? value) async {
    if (sid.isEmpty) return;
    await api.post('/api/agent/sessions/$sid/mod-press', {'key': key, 'value': value});
  }

  Future<void> send(String text, {List<String> attachments = const [], Map<String, dynamic>? place}) async {
    if (sid.isEmpty || text.trim().isEmpty && attachments.isEmpty) return;
    await api.post('/api/agent/sessions/$sid/send', {'text': text, if (attachments.isNotEmpty) 'attachments': attachments, 'place': ?place});
    suggestions = [];
    state = 'busy';
    notifyListeners();
    _schedule(true);
  }

  /// The answer to a card of questions: ids and typed text, which the server checks and puts in words for the agent. `how` is
  /// submitted, skipped or chat (the person writes the answer in the message box instead).
  Future<void> answerCard(Block b, String value, String how) async {
    await api.post('/api/agent/sessions/$sid/answer', {'ask': b.id, 'value': value});
    b.answered = how;
    if (how != 'chat') state = 'busy';
    notifyListeners();
    if (how != 'chat') _schedule(true);
  }

  Future<void> answer(Block b, String value) async {
    await api.post('/api/agent/sessions/$sid/answer', {'ask': b.id, 'value': value});
    b.answered = b.kind == 'code' ? '-' : value;
    state = 'busy';
    notifyListeners();
    _schedule(true);
  }

  Future<void> stop() async {
    if (sid.isEmpty) return;
    await api.post('/api/agent/sessions/$sid/cancel');
  }

  /// A request that waits behind the task in hand: do it now (the task is put aside at its next safe point).
  Future<void> promote(ChatItem note) async {
    if (sid.isEmpty || note.turn.isEmpty) return;
    await api.post('/api/agent/sessions/$sid/promote', {'turn': note.turn});
    _schedule(true);
  }

  /// A request that waits: take it out of the queue. It never reaches the model.
  Future<void> drop(ChatItem note) async {
    if (sid.isEmpty || note.turn.isEmpty) return;
    await api.post('/api/agent/sessions/$sid/drop', {'turn': note.turn});
    _schedule(true);
  }

  Future<void> setMode(String mode) async {
    final r = await api.post('/api/agent/sessions/$sid/mode', {'mode': mode});
    info = SessionInfo(Map<String, dynamic>.from(r['session'] as Map));
    notifyListeners();
  }

  /// Changes what the agent is for; the conversation goes on.
  Future<void> setRole(String role) async {
    final r = await api.post('/api/agent/sessions/$sid/role', {'role': role});
    info = SessionInfo(Map<String, dynamic>.from(r['session'] as Map));
    notifyListeners();
  }

  /// Changes the personality or colleague the conversation speaks as ('' for none); the conversation goes on.
  Future<void> setPersona(String slug) async {
    final r = await api.post('/api/agent/sessions/$sid/persona', {'persona': slug});
    info = SessionInfo(Map<String, dynamic>.from(r['session'] as Map));
    notifyListeners();
  }

  /// Changes how present pictures and charts are in this conversation ('' = not at all); the conversation goes on.
  Future<void> setVisuals(String images, String charts) async {
    final r = await api.post('/api/agent/sessions/$sid/visuals', {'images': images, 'charts': charts});
    info = SessionInfo(Map<String, dynamic>.from(r['session'] as Map));
    notifyListeners();
  }

  /// Turns the council box of the conversation on or off; it stays so until it is turned off.
  Future<void> setCouncil(bool on) async {
    final r = await api.post('/api/agent/sessions/$sid/council', {'on': on});
    info = SessionInfo(Map<String, dynamic>.from(r['session'] as Map));
    notifyListeners();
  }

  Future<void> control(String what) async {
    await api.post('/api/agent/sessions/$sid/$what');
    state = what == 'close' ? 'closed' : 'busy';
    notifyListeners();
    _schedule(true);
  }

  /// A new conversation that starts from this answer: how many of the person's requests come before it.
  Future<String> branchFrom(ChatItem answer) async {
    final turn = items.sublist(0, items.indexOf(answer)).where((x) => x.kind == 'user').length;
    final r = await api.post('/api/agent/sessions/$sid/branch', {'turn': turn});
    return '${(r['session'] as Map)['id']}';
  }
}

/// What a new conversation starts with: the same fields the PC's page sends when it makes one.
class NewChat {
  NewChat({this.mode = 'default', this.effort = '', this.allow = const [], this.worktree = 'auto', this.askOnly = false, this.role = '', this.persona = '', this.council = false, this.images = '', this.charts = '', this.volatile = false});

  /// The id of this app's window for the server: its volatile conversations are the ones it keeps alive with a beat and deletes when it leaves.
  static final String window = 'app-${DateTime.now().microsecondsSinceEpoch}-${Random().nextInt(1 << 30)}';

  /// Whether the conversation exists only while it is open (it is deleted when the person leaves it).
  final bool volatile;
  final String mode;

  /// How present pictures and charts are in the conversation ('' = not at all, else one of `visualLevels`).
  final String images;
  final String charts;

  /// Whether the conversation starts with the council box on.
  final bool council;

  /// The personality or colleague the conversation starts with; '' for none.
  final String persona;

  /// What the agent is for (build, plan, ask, debug, orchestrate, general); '' leaves it to the server (general).
  final String role;

  /// '' (high, the default), 'medium', 'low' or 'none' (no reasoning).
  final String effort;
  final List<String> allow;

  /// 'off', 'auto' or 'always'.
  final String worktree;
  final bool askOnly;

  NewChat copy({String? mode, String? effort, List<String>? allow, String? worktree, bool? askOnly, String? role, String? persona, bool? council, String? images, String? charts, bool? volatile}) =>
      NewChat(mode: mode ?? this.mode, effort: effort ?? this.effort, allow: allow ?? this.allow, worktree: worktree ?? this.worktree, askOnly: askOnly ?? this.askOnly, role: role ?? this.role, persona: persona ?? this.persona, council: council ?? this.council, images: images ?? this.images, charts: charts ?? this.charts, volatile: volatile ?? this.volatile);

  Map<String, dynamic> body() => {'mode': mode, 'allow': allow, 'ask_only': askOnly, 'effort': effort, 'worktree': worktree, if (role.isNotEmpty) 'role': role, if (persona.isNotEmpty) 'persona': persona, if (council) 'council': true, if (images.isNotEmpty) 'images': images, if (charts.isNotEmpty) 'charts': charts, if (volatile) 'volatile': true, if (volatile) 'window': window};
}
