import 'dart:async';

import 'package:flutter/foundation.dart';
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

  // The phone's recognizer ends a session on its own after a few seconds of silence. The microphone stays on until the person stops it:
  // a session that ends while it is wanted starts again, and what was said before is kept in front of the new words.
  bool _wanted = false;
  bool _open = false;                                   // a session is running and its end has not been handled
  String _carry = '';                                   // the words of the sessions that ended
  String _said = '';                                    // the words of the running one
  int _quick = 0;                                       // sessions in a row that ended at once with nothing said
  DateTime _since = DateTime.now();
  Timer? _again;
  void Function(String text, bool done)? _onText;

  static const _silence = {'error_no_match', 'error_speech_timeout'};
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
      if (!_sttReady) {
        _sttReady = await _stt.initialize(onStatus: (s) {
          if (s == 'done' || s == 'notListening') _ended();
        }, onError: (e) {
          if (_wanted && _silence.contains(e.errorMsg)) {
            _ended();
          } else {
            _wanted = false;
            _open = false;
            listening = false;
            problem = e.errorMsg;
            notifyListeners();
          }
        });
      }
      if (!_sttReady) return false;
      _wanted = true;
      await _begin();
      return true;
    } catch (e) {
      _wanted = false;
      problem = '$e';
      listening = false;
      notifyListeners();
      return false;
    }
  }

  Future<void> _begin() async {
    _said = '';
    _since = DateTime.now();
    _open = true;
    await _stt.listen(
        onResult: (r) {
          _said = r.recognizedWords;
          if (_said.isNotEmpty) _quick = 0;
          _onText?.call(_heard, r.finalResult);
        },
        listenOptions: SpeechListenOptions(
            partialResults: true,
            cancelOnError: true,
            listenFor: const Duration(hours: 1),
            pauseFor: const Duration(seconds: 30),      // also what Android's recognizer is told to wait in silence
            localeId: _locale.replaceAll('-', '_')));
    listening = true;
    notifyListeners();
  }

  /// A session ended (the status says so, or the recognizer gave up on silence): with the microphone still wanted, a new one follows.
  void _ended() {
    if (!_open) return;                                 // `done` and `notListening` both come for one session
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
    _again = Timer(const Duration(milliseconds: 250), () async {      // a late final result of the ended session is still taken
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
    await _stt.stop();
    listening = false;
    notifyListeners();
  }
}
