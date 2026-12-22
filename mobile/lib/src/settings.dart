import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'avatar_engines.dart';
import 'long_answer.dart';
import 'secret_store.dart';

/// What the app knows about the server and about the person's preferences. Kept on the phone only.
class AppSettings extends ChangeNotifier {
  AppSettings._(this._prefs, this._secrets, this._log);
  final SharedPreferences _prefs;
  final SecretStore _secrets;
  final void Function(String) _log;

  static const _keyName = 'key';
  String _key = '';
  bool _keyIsSecure = true;

  /// Reads the settings. The phone's key lives in [secrets] (the Android Keystore); a key an older version left in the preferences is moved
  /// there once. When the secure store cannot be used the key stays in the preferences and [keyIsSecure] says so.
  static Future<AppSettings> load({SecretStore? secrets, void Function(String)? log}) async {
    final settings = AppSettings._(await SharedPreferences.getInstance(), secrets ?? KeystoreSecretStore(), log ?? debugPrint);
    await settings._loadKey();
    return settings;
  }

  Future<void> _loadKey() async {
    final old = _prefs.getString(_keyName) ?? '';
    try {
      if (old.isNotEmpty) {
        await _secrets.write(_keyName, old);
        if (await _secrets.read(_keyName) != old) throw StateError('the key did not read back');
        _key = old;
        await _prefs.remove(_keyName);
        _log('settings: the phone key moved from the preferences to the secure store');
      } else {
        _key = await _secrets.read(_keyName) ?? '';
      }
      _keyIsSecure = true;
    } catch (e) {
      _key = old;
      _keyIsSecure = false;
      _log('settings: secure store unavailable ($e); the phone key stays in the plain preferences');
    }
  }

  /// False when the key is in the plain preferences because the secure store failed; the Settings page tells the person.
  bool get keyIsSecure => _keyIsSecure;

  /// "100.64.1.2:7232" or a full address; the key made for this phone on the PC (Settings > Network and access).
  String get address => _prefs.getString('address') ?? '';
  String get key => _key;
  String get deviceName => _prefs.getString('name') ?? '';
  bool get autoSpeak => _prefs.getBool('autoSpeak') ?? false;
  bool get sendPlace => _prefs.getBool('sendPlace') ?? false;

  /// This phone's own choice of the speech recognizer: 'cohere' (Cohere Transcribe 2 Nano on the phone), 'system' (Android's own), or '' to follow what the PC
  /// says for phones. The choice is the phone's: each phone keeps its own.
  String get sttEngine => _prefs.getString('sttEngine') ?? '';

  /// The languages whose reading voices this phone shows and keeps in Settings > Voice (language codes, such as 'it').
  List<String> get ttsLanguages => (_prefs.getStringList('ttsLanguages') ?? const <String>[]);

  /// The reading voice this phone chose for a language, as 'name|locale' ('' = the phone's default voice for that language).
  String ttsVoiceFor(String language) {
    try {
      final m = jsonDecode(_prefs.getString('ttsVoices') ?? '{}');
      return m is Map ? '${m[language] ?? ''}' : '';
    } catch (_) {
      return '';
    }
  }

  /// The Galaxy Watch link (watch_link.dart): the phone carries the watch's voice to the PC while this is on.
  bool get watchLink => _prefs.getBool('watchLink') ?? false;

  /// The Raspberry that switches the PC on and off ('' = its two default addresses on the Tailscale network).
  String get pcPowerAddress => _prefs.getString('pcPowerAddress') ?? '';
  String get speechLocale => _prefs.getString('speechLocale') ?? '';
  String get language => _prefs.getString('language') ?? '';
  String get mode => _prefs.getString('mode') ?? 'default';

  /// The Avatar tab: how the avatar is drawn ('video' from the PC, 'wav2lip' or 'visemes' on the phone), who answers ('direct' or 'harness')
  /// and the personality ('' until the person chooses one; the PC's own default then stands).
  String get avatarMode => _prefs.getString('avatarMode') ?? 'visemes';
  String get avatarBrain => _prefs.getString('avatarBrain') ?? '';
  String get avatarPersona => _prefs.getString('avatarPersona') ?? '';

  /// Avatar on (false: voice only), the picture size in pixels, its quality, where the sound goes ('speaker', 'bluetooth' or 'earpiece'),
  /// whether the speakerphone may be full duplex, and what the last audio test found (null: it was never run).
  bool get avatarEnabled => _prefs.getBool('avatarEnabled') ?? true;
  int get avatarResolution => avatarResolutions.contains(_prefs.getInt('avatarResolution')) ? _prefs.getInt('avatarResolution')! : defaultAvatarResolution;
  AvatarQuality get avatarQuality => AvatarQuality.fromName(_prefs.getString('avatarQuality') ?? '');
  String get audioRoute => const ['speaker', 'bluetooth', 'earpiece'].contains(_prefs.getString('audioRoute')) ? _prefs.getString('audioRoute')! : 'speaker';
  bool get fullDuplexSpeaker => _prefs.getBool('fullDuplexSpeaker') ?? false;
  bool? get audioEchoCancel => _prefs.getBool('audioEchoCancel');

  /// The folder of the avatar the PC last named, and the Wav2Lip self-test: the SHA-256 of the model that passed it on this phone ('' when
  /// none did) with its speed.
  String get avatarName => _prefs.getString('avatarName') ?? '';
  String get wav2lipPassed => _prefs.getString('wav2lipPassed') ?? '';
  double get wav2lipFps => _prefs.getDouble('wav2lipFps') ?? 0;
  double get wav2lipMs => _prefs.getDouble('wav2lipMs') ?? 0;

  /// The role the person last chose for conversations in a folder ('' until they choose one).
  String get agentRole => _prefs.getString('agentRole') ?? '';

  /// How present pictures and charts are in new conversations ('' = not at all, else one of `visualLevels`): the phone's own choice,
  /// kept here because the server keeps it only with each conversation.
  String get images => _prefs.getString('visImages') ?? '';
  String get charts => _prefs.getString('visCharts') ?? '';

  bool get configured => address.trim().isNotEmpty && key.trim().isNotEmpty;

  /// The server's base address: `http://name[:port]` or `https://name[:port]`, or just `name[:port]` (taken as http; a name or an IP address with no port is the scheme's own port, 80 or 443).
  /// Null when none was written or it is not an address.
  Uri? get base => parseServerAddress(address);

  /// The address as a base `Uri`, or null: no host, a scheme that is not http or https, or anything after the name and the port (a path, a query, a user).
  static Uri? parseServerAddress(String value) {
    var text = value.trim();
    if (text.isEmpty) return null;
    if (!text.contains('://')) text = 'http://$text';
    final uri = Uri.tryParse(text);
    if (uri == null || uri.host.isEmpty || (uri.scheme != 'http' && uri.scheme != 'https')) return null;
    if ((uri.path.isNotEmpty && uri.path != '/') || uri.hasQuery || uri.hasFragment || uri.userInfo.isNotEmpty) return null;
    return Uri(scheme: uri.scheme, host: uri.host, port: uri.hasPort ? uri.port : null);
  }

  Future<void> setServer({required String address, required String key, String name = ''}) async {
    await _prefs.setString('address', address.trim());
    await _storeKey(key.trim());
    if (name.trim().isNotEmpty) await _prefs.setString('name', name.trim());
    notifyListeners();
  }

  Future<void> _storeKey(String value) async {
    try {
      if (value.isEmpty) {
        await _secrets.delete(_keyName);
      } else {
        await _secrets.write(_keyName, value);
      }
      await _prefs.remove(_keyName);
      _keyIsSecure = true;
    } catch (e) {
      _keyIsSecure = false;
      _log('settings: secure store unavailable ($e); the phone key is kept in the plain preferences');
      await _prefs.setString(_keyName, value);
    }
    _key = value;
  }

  Future<void> setAutoSpeak(bool value) async {
    await _prefs.setBool('autoSpeak', value);
    notifyListeners();
  }

  Future<void> setPcPowerAddress(String value) async {
    await _prefs.setString('pcPowerAddress', value.trim());
    notifyListeners();
  }

  Future<void> setWatchLink(bool value) async {
    await _prefs.setBool('watchLink', value);
    notifyListeners();
  }

  Future<void> setSttEngine(String value) async {
    await _prefs.setString('sttEngine', const {'cohere', 'system'}.contains(value) ? value : '');
    notifyListeners();
  }

  Future<void> setTtsLanguages(List<String> value) async {
    await _prefs.setStringList('ttsLanguages', value);
    notifyListeners();
  }

  Future<void> setTtsVoiceFor(String language, String id) async {
    Map<String, dynamic> m;
    try {
      final d = jsonDecode(_prefs.getString('ttsVoices') ?? '{}');
      m = d is Map ? Map<String, dynamic>.from(d) : {};
    } catch (_) {
      m = {};
    }
    if (id.isEmpty) {
      m.remove(language);
    } else {
      m[language] = id;
    }
    await _prefs.setString('ttsVoices', jsonEncode(m));
    notifyListeners();
  }

  Future<void> setSendPlace(bool value) async {
    await _prefs.setBool('sendPlace', value);
    notifyListeners();
  }

  Future<void> setSpeechLocale(String value) async {
    await _prefs.setString('speechLocale', value);
    notifyListeners();
  }

  Future<void> setLanguage(String value) async {
    await _prefs.setString('language', value);
    notifyListeners();
  }

  Future<void> setAgentRole(String value) async {
    await _prefs.setString('agentRole', value);
    notifyListeners();
  }

  /// What the person last chose to save of a Markdown file (`md`, `converted` or `both`) and the format of the converted one.
  String get mdMode => _prefs.getString('mdMode') ?? '';
  String get mdFormat => _prefs.getString('mdFormat') ?? '';

  Future<void> setMdSave(String mode, String format) async {
    await _prefs.setString('mdMode', mode);
    await _prefs.setString('mdFormat', format);
  }

  /// What the person last chose for the Long answer button.
  LongAnswerOptions get longAnswer => LongAnswerOptions.decode(_prefs.getString('longAnswer') ?? '');

  Future<void> setLongAnswer(LongAnswerOptions value) async {
    await _prefs.setString('longAnswer', jsonEncode(value.toJson()));
    notifyListeners();
  }

  /// The conversations where the Long answer stays on until the person turns it off (the other way it is armed, once, is not kept).
  Map<String, dynamic> _longOn() {
    try {
      final v = jsonDecode(_prefs.getString('longAnswerOn') ?? '{}');
      return v is Map<String, dynamic> ? v : <String, dynamic>{};
    } catch (_) {
      return <String, dynamic>{};
    }
  }

  bool longOn(String sid) => sid.isNotEmpty && _longOn()[sid] == true;

  Future<void> setLongOn(String sid, bool on) async {
    if (sid.isEmpty) return;
    final map = _longOn()..remove(sid);
    if (on) map[sid] = true;
    final ids = map.keys.toList();
    for (final id in ids.take((ids.length - maxLongOnKept).clamp(0, ids.length))) {
      map.remove(id);
    }
    await _prefs.setString('longAnswerOn', jsonEncode(map));
  }

  Future<void> setVisuals(String images, String charts) async {
    await _prefs.setString('visImages', images);
    await _prefs.setString('visCharts', charts);
    notifyListeners();
  }

  Future<void> setMode(String value) async {
    await _prefs.setString('mode', value);
    notifyListeners();
  }

  Future<void> setAvatarMode(String value) async {
    await _prefs.setString('avatarMode', value);
    notifyListeners();
  }

  Future<void> setAvatarBrain(String value) async {
    await _prefs.setString('avatarBrain', value);
    notifyListeners();
  }

  Future<void> setAvatarPersona(String value) async {
    await _prefs.setString('avatarPersona', value);
    notifyListeners();
  }

  Future<void> setAvatarEnabled(bool value) async {
    await _prefs.setBool('avatarEnabled', value);
    notifyListeners();
  }

  Future<void> setAvatarResolution(int value) async {
    await _prefs.setInt('avatarResolution', value);
    notifyListeners();
  }

  Future<void> setAvatarQuality(AvatarQuality value) async {
    await _prefs.setString('avatarQuality', value.name);
    notifyListeners();
  }

  Future<void> setAudioRoute(String value) async {
    await _prefs.setString('audioRoute', value);
    notifyListeners();
  }

  Future<void> setFullDuplexSpeaker(bool value) async {
    await _prefs.setBool('fullDuplexSpeaker', value);
    notifyListeners();
  }

  Future<void> setAudioEchoCancel(bool value) async {
    await _prefs.setBool('audioEchoCancel', value);
    notifyListeners();
  }

  Future<void> setAvatarName(String value) async {
    await _prefs.setString('avatarName', value);
    notifyListeners();
  }

  /// Keeps the outcome of the Wav2Lip self-test: `sha` is the model that passed, '' when it failed.
  Future<void> setWav2lipTest({required String sha, required double fps, required double ms}) async {
    await _prefs.setString('wav2lipPassed', sha);
    await _prefs.setDouble('wav2lipFps', fps);
    await _prefs.setDouble('wav2lipMs', ms);
    notifyListeners();
  }
}
