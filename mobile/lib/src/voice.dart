import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:flutter_tts/flutter_tts.dart';
import 'package:speech_to_text/speech_to_text.dart';

import 'i18n.dart';
import 'settings.dart';

/// Reading answers aloud and writing what is said, with what the phone already has: its own voices and its own speech recognition.
class Voice extends ChangeNotifier {
  Voice(this.settings);
  final AppSettings settings;
  final FlutterTts _tts = FlutterTts();
  final SpeechToText _stt = SpeechToText();
  bool _sttReady = false;
  bool speaking = false;
  bool listening = false;
  String? problem;

  /// What the phone's voice said when it could not read (shown once by the chat, then cleared).
  String? speechProblem;

  String get _locale {
    if (settings.speechLocale.isNotEmpty) return settings.speechLocale;
    return Texts.language == 'it' ? 'it-IT' : 'en-GB';
  }

  Future<void> init() async {
    _tts.setCompletionHandler(() {
      speaking = false;
      notifyListeners();
    });
    _tts.setCancelHandler(() {
      speaking = false;
      notifyListeners();
    });
    _tts.setErrorHandler((message) {
      speaking = false;
      speechProblem = '$message';
      notifyListeners();
    });
  }

  /// The text of an answer without the marks of Markdown and the links to files, for the voice.
  static String plain(String markdown) {
    var t = markdown;
    t = t.replaceAll(RegExp(r'```[\s\S]*?```'), ' ');
    t = t.replaceAllMapped(RegExp(r'!?\[([^\]]*)\]\([^)]*\)'), (m) => m.group(1) ?? '');
    t = t.replaceAll(RegExp(r'[`*_#>|]+'), ' ');
    return t.replaceAll(RegExp(r'\s+'), ' ').trim();
  }

  Future<void> speak(String markdown) async {
    final text = plain(markdown);
    if (text.isEmpty) return;
    try {
      if (speaking) await _tts.stop();               // a new reading replaces the one in progress
      speechProblem = null;
      await _tts.setLanguage(_locale);
      speaking = true;
      notifyListeners();
      await _tts.speak(text);
    } catch (e) {
      speaking = false;
      speechProblem = '$e';
      notifyListeners();
    }
  }

  Future<void> stopSpeaking() async {
    await _tts.stop();
    speaking = false;
    notifyListeners();
  }

  // The phone's recognizer is asked for one session that goes on through the pauses (a segmented session, Android 13 and later). When it
  // ends a session by itself anyway, a new one starts and what was said before is kept in front of the new words. Either way the
  // microphone stays on until the person stops it.
  static const _channel = MethodChannel('app.basalt/dictation');
  bool _wanted = false;
  bool _open = false;                                   // a session is running and its end has not been handled
  String _carry = '';                                   // the words of the segments and sessions that are over
  String _said = '';                                    // the words of the one being said
  int _quick = 0;                                       // sessions in a row that ended at once with nothing said
  DateTime _since = DateTime.now();
  Timer? _again;
  void Function(String text, bool done)? _onText;

  static const _recoverable = {'error_no_match', 'error_speech_timeout', 'error_busy'};
  static const _quickLimit = 5;

  String get _heard => _carry.isEmpty ? _said : (_said.isEmpty ? _carry : '$_carry $_said');

  /// Starts writing what is said, until `stopListening`; `onText` gets all the words so far and whether the phone considers the last ones final.
  Future<bool> listen(void Function(String text, bool done) onText) async {
    _onText = onText;
    _carry = '';
    _said = '';
    _quick = 0;
    problem = null;
    try {
      if (!_sttReady) _sttReady = await _stt.initialize();            // asks for the microphone
      if (!_sttReady) return false;
      _channel.setMethodCallHandler(_event);
      _wanted = true;
      return await _begin();
    } catch (e) {
      _wanted = false;
      _open = false;
      problem = '$e';
      listening = false;
      notifyListeners();
      return false;
    }
  }

  Future<bool> _begin() async {
    _said = '';
    _since = DateTime.now();
    _open = true;
    final started = await _channel.invokeMapMethod<String, Object?>('start', {'locale': _locale.replaceAll('_', '-')});
    if (started?['ok'] != true) {
      _wanted = false;
      _open = false;
      listening = false;
      problem = '${started?['problem'] ?? 'speech'}';
      notifyListeners();
      return false;
    }
    listening = true;
    notifyListeners();
    return true;
  }

  /// What the recognizer says: words so far (`partial`), a closed stretch of words (`segment`), the words of a session that is over (`final`),
  /// the end of a session, or an error. Words that arrive empty never take away what was already said.
  Future<void> _event(MethodCall call) async {
    if (call.method != 'event') return;
    final m = Map<dynamic, dynamic>.from(call.arguments as Map);
    final text = '${m['text'] ?? ''}'.trim();
    switch (m['kind']) {
      case 'partial':
        if (text.isEmpty) return;
        _said = text;
        _quick = 0;
        _onText?.call(_heard, false);
      case 'segment':
        if (text.isEmpty) return;
        _carry = _carry.isEmpty ? text : '$_carry $text';
        _said = '';
        _quick = 0;
        _onText?.call(_heard, true);
      case 'final':
        if (text.isNotEmpty) {
          _said = text;
          _quick = 0;
          _onText?.call(_heard, true);
        }
        _ended();
      case 'ended':
        _ended();
      case 'error':
        final e = '${m['error']}';
        if (!_wanted || _recoverable.contains(e)) {
          _ended();
        } else {
          _wanted = false;
          _open = false;
          listening = false;
          problem = e;
          notifyListeners();
        }
    }
  }

  /// A session ended: with the microphone still wanted, a new one follows.
  void _ended() {
    if (!_open) return;                                 // the end can be told more than once
    _open = false;
    if (!_wanted) {
      listening = false;
      notifyListeners();
      return;
    }
    if (_said.isEmpty && DateTime.now().difference(_since) < const Duration(milliseconds: 800)) _quick++;
    if (_quick >= _quickLimit) {                        // the recognizer refuses at once, again and again: stop instead of looping
      _wanted = false;
      listening = false;
      problem ??= 'speech';
      notifyListeners();
      return;
    }
    _again?.cancel();
    _again = Timer(Duration(milliseconds: 100 + 150 * _quick), () async {
      _carry = _heard;
      _said = '';
      if (!_wanted) return;
      try {
        await _begin();
      } catch (e) {
        _wanted = false;
        _open = false;
        listening = false;
        problem = '$e';
        notifyListeners();
      }
    });
  }

  Future<void> stopListening() async {
    _wanted = false;
    _again?.cancel();
    try {
      await _channel.invokeMethod('stop');              // the last words still come, and go to the same text
    } catch (_) {}
    listening = false;
    notifyListeners();
  }
}
