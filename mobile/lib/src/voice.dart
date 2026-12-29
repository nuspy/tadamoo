import 'dart:async';
import 'dart:io';

import 'package:crypto/crypto.dart' as crypto;
import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:flutter_tts/flutter_tts.dart';
import 'package:http/http.dart' as http;
import 'package:speech_to_text/speech_to_text.dart';

import 'api.dart';
import 'i18n.dart';
import 'settings.dart';
import 'tts_voices.dart';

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

  /// The share of the speech model that has come down to the phone (0 to 1), else null.
  double? modelProgress;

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
      await _applyVoice();
      speaking = true;
      notifyListeners();
      await _tts.speak(text);
    } catch (e) {
      speaking = false;
      speechProblem = '$e';
      notifyListeners();
    }
  }

  Future<void> _applyVoice() async {
    final own = settings.ttsVoiceFor(_locale.split(RegExp('[-_]')).first.toLowerCase());
    final at = own.indexOf('|');
    if (at <= 0) return;
    try {
      await _tts.setVoice({'name': own.substring(0, at), 'locale': own.substring(at + 1)});
    } catch (_) {
      // the voice is gone (uninstalled): the phone's default one reads
    }
  }

  /// The voice says a sentence in its language, so that the person can hear it before choosing it. It stops what was being read.
  Future<void> preview(PhoneVoice voice) async {
    try {
      if (speaking) await _tts.stop();
      await _tts.setLanguage(voice.locale);
      await _tts.setVoice({'name': voice.name, 'locale': voice.locale});
      speaking = true;
      notifyListeners();
      await _tts.speak(previewText(voice.language));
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
  String _consumed = '';                                // the words of the stretch being said that were already taken (sent): the recognizer still tells them again
  int _quick = 0;                                      // sessions in a row that ended at once with nothing said
  DateTime _since = DateTime.now();
  Timer? _again;
  void Function(String text, bool done)? _onText;

  // The engine of this phone: its own choice in Settings > Voice (cohere is Cohere Transcribe 2 Nano on this phone, system is Android's own recognizer).
  // A phone with no choice of its own follows the PC's setting for phones ("stt-clients"), asked at each start; when the PC cannot be reached, the last one stands.
  String _engine = 'cohere';

  Future<String> _engineChoice() async {
    final own = settings.sttEngine;
    if (own == 'cohere' || own == 'system') return _engine = own;                // this phone's choice: the PC is not asked
    try {
      final r = await Api(settings).get('/api/voice/stt-clients');
      final v = '${r['android'] ?? ''}';
      if (v == 'cohere' || v == 'system') _engine = v;
    } catch (_) {}
    return _engine;
  }

  // The speech model of this phone: Cohere Transcribe 2 Nano as a GGUF (Q4_K_M), fetched only when the person asks for it (Settings > Voice, Install) from its
  // public source and checked against the size and the SHA-256 of that revision. It lives in the app's own folder; the PC is not involved.
  static const _nanoUrl = 'https://huggingface.co/handy-computer/cohere-transcribe-2.0-nano-gguf/resolve/e964315c3683c5c767418452ccce0819f455ac11/cohere-transcribe-2.0-nano-Q4_K_M.gguf';
  static const _nanoSha256 = '96685bb54510d43e6cd7c729d02931a232466721cc4de3cec5d5d4f3438bcf81';
  static const nanoSize = 334728224;

  bool _nanoCancelled = false;

  /// Whether the speech model is on this phone.
  Future<bool> nanoInstalled() async {
    final info = await _channel.invokeMapMethod<String, Object?>('nano');
    return info != null && info['have'] == true;
  }

  /// Fetches the speech model: null when it is there, else what went wrong, said to the person. `modelProgress` follows the download (0 to 1);
  /// `cancelNano` stops it and leaves nothing behind.
  Future<String?> installNano() async {
    final info = await _channel.invokeMapMethod<String, Object?>('nano');
    if (info == null) return Texts.t('stt.err.model', ['?']);
    if (info['have'] == true) return null;
    final dir = '${info['dir']}', file = '${info['file']}';
    final client = http.Client();
    final part = File('$dir/$file.part');
    _nanoCancelled = false;
    modelProgress = 0;
    notifyListeners();
    try {
      final res = await client.send(http.Request('GET', Uri.parse(_nanoUrl)));
      if (res.statusCode != 200) return Texts.t('stt.err.model', ['HTTP ${res.statusCode}']);
      final sink = part.openWrite();
      final hash = crypto.sha256.startChunkedConversion(_Digest());
      var got = 0;
      try {
        await for (final chunk in res.stream) {
          if (_nanoCancelled) break;
          sink.add(chunk);
          hash.add(chunk);
          got += chunk.length;
          modelProgress = got / nanoSize;
          notifyListeners();
        }
      } finally {
        await sink.close();
      }
      hash.close();
      if (_nanoCancelled) {
        if (await part.exists()) await part.delete();
        return Texts.t('stt.err.cancelled');
      }
      if (got != nanoSize || _Digest.last != _nanoSha256) {
        await part.delete();
        return Texts.t('stt.err.model', [Texts.t('stt.err.damaged')]);
      }
      await part.rename('$dir/$file');
      return null;
    } catch (e) {
      if (await part.exists()) await part.delete();
      return Texts.t('stt.err.model', ['$e']);
    } finally {
      client.close();
      modelProgress = null;
      notifyListeners();
    }
  }

  void cancelNano() => _nanoCancelled = true;

  /// Takes the speech model off the phone (its 335 MB come back).
  Future<void> removeNano() async {
    final info = await _channel.invokeMapMethod<String, Object?>('nano');
    if (info == null) return;
    final f = File('${info['dir']}/${info['file']}');
    if (await f.exists()) await f.delete();
    notifyListeners();
  }

  static const _recoverable = {'error_no_match', 'error_speech_timeout', 'error_busy'};
  static const _quickLimit = 5;

  String get _heard => _carry.isEmpty ? _said : (_said.isEmpty ? _carry : '$_carry $_said');

  /// The words of a stretch the recognizer tells from its start, without the first ones that were already taken.
  String _fresh(String text) {
    if (_consumed.isEmpty) return text;
    final gone = _consumed.split(RegExp(r'\s+')).length;
    final words = text.split(RegExp(r'\s+'));
    return words.length <= gone ? '' : words.sublist(gone).join(' ');
  }

  /// The text so far was taken (sent): the microphone stays on, and what is said from now on starts a new text. The words of the stretch
  /// that is still being said are remembered, because the recognizer tells that stretch again from its start.
  void startOver() {
    _consumed = _said.isEmpty ? '' : (_consumed.isEmpty ? _said : '$_consumed $_said').trim();
    _carry = '';
    _said = '';
  }

  /// Starts writing what is said, until `stopListening`; `onText` gets all the words so far and whether the phone considers the last ones final.
  Future<bool> listen(void Function(String text, bool done) onText) async {
    _onText = onText;
    _carry = '';
    _said = '';
    _consumed = '';
    _quick = 0;
    problem = null;
    try {
      _engine = await _engineChoice();
      if (_engine == 'cohere') {
        _sttReady = await _stt.initialize();                          // asks for the microphone; the recognition itself is not the phone's
        if (!_sttReady) return false;
        if (!await nanoInstalled()) {                                  // it is installed on request, never by itself
          problem = Texts.t('stt.err.notinstalled');
          return false;
        }
      } else if (!_sttReady) {
        _sttReady = await _stt.initialize();                          // asks for the microphone
      }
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
    _consumed = '';
    _since = DateTime.now();
    _open = true;
    final started = await _channel.invokeMapMethod<String, Object?>('start', {'locale': _locale.replaceAll('_', '-'), 'engine': _engine == 'cohere' ? 'nano' : 'system'});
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
        _quick = 0;
        final fresh = _fresh(text);
        if (fresh.isEmpty) return;
        _said = fresh;
        _onText?.call(_heard, false);
      case 'segment':
        if (text.isEmpty) return;
        _quick = 0;
        final fresh = _fresh(text);
        _consumed = '';                                   // the stretch is closed: the next one starts from its own beginning
        _said = '';
        if (fresh.isEmpty) return;
        _carry = _carry.isEmpty ? fresh : '$_carry $fresh';
        _onText?.call(_heard, true);
      case 'final':
        final fresh = _fresh(text);
        if (fresh.isNotEmpty) {
          _said = fresh;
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

  /// Stops the microphone. The last words still come and go to the same text, unless `discard` says the text was taken (sent): then
  /// nothing more is told and what was heard is forgotten.
  Future<void> stopListening({bool discard = false}) async {
    _wanted = false;
    _again?.cancel();
    if (discard) {
      _onText = null;
      _carry = '';
      _said = '';
      _consumed = '';
    }
    try {
      await _channel.invokeMethod('stop');              // the last words still come, and go to the same text
    } catch (_) {}
    listening = false;
    notifyListeners();
  }
}

/// Keeps the hex of the last digest it was given (the sink of a chunked SHA-256).
class _Digest implements Sink<crypto.Digest> {
  static String last = '';

  @override
  void add(crypto.Digest data) => last = data.toString();

  @override
  void close() {}
}
