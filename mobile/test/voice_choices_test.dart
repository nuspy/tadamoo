import 'dart:io';

import 'package:basalt_mobile/src/i18n.dart';
import 'package:basalt_mobile/src/settings.dart';
import 'package:basalt_mobile/src/tts_voices.dart';
import 'package:basalt_mobile/src/voice.dart';
import 'package:basalt_mobile/src/voice_choices.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'secret_fakes.dart';

const _dictation = MethodChannel('app.basalt/dictation');
const _plugin = MethodChannel('plugin.csdcorp.com/speech_to_text');
const _tts = MethodChannel('flutter_tts');
const _voices = MethodChannel('app.basalt/tts');

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final messenger = TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
  late AppSettings settings;
  late Voice voice;
  final started = <Map<dynamic, dynamic>>[];
  final ttsCalls = <MethodCall>[];
  late Directory models;
  final screens = <String>[];

  void voicesMock() {
    messenger.setMockMethodCallHandler(_voices, (call) async {
      if (call.method == 'voices') {
        return {
          'engine': 'com.google.android.tts',
          'voices': [
            {'name': 'it-it-x-kda-local', 'locale': 'it-IT', 'installed': true, 'network': false},
            {'name': 'it-it-x-itb-network', 'locale': 'it-IT', 'installed': false, 'network': true},
            {'name': 'it-it-x-ita-local', 'locale': 'it-IT', 'installed': false, 'network': false},
            {'name': 'en-gb-x-rjs-local', 'locale': 'en-GB', 'installed': true, 'network': false},
            {'name': 'fr-fr-x-frb-local', 'locale': 'fr-FR', 'installed': true, 'network': false},
          ],
        };
      }
      screens.add(call.method);
      return true;
    });
  }

  setUp(() async {
    Texts.use('en');
    started.clear();
    ttsCalls.clear();
    screens.clear();
    models = Directory.systemTemp.createTempSync('nano_test');
    addTearDown(() => models.deleteSync(recursive: true));
    SharedPreferences.setMockInitialValues({'speechLocale': 'it-IT'});
    settings = await AppSettings.load(secrets: FakeSecretStore());
    voice = Voice(settings);
    voicesMock();
    messenger.setMockMethodCallHandler(_plugin, (call) async => call.method == 'initialize' || call.method == 'has_permission' ? true : null);
    messenger.setMockMethodCallHandler(_dictation, (call) async {
      if (call.method == 'nano') return {'dir': models.path, 'file': 'nano.gguf', 'have': File('${models.path}/nano.gguf').existsSync()};
      if (call.method == 'start') {
        started.add(Map<dynamic, dynamic>.from(call.arguments as Map));
        return {'ok': true, 'segmented': true};
      }
      return null;
    });
    messenger.setMockMethodCallHandler(_tts, (call) async {
      ttsCalls.add(call);
      return 1;
    });
  });

  tearDown(() {
    messenger.setMockMethodCallHandler(_voices, null);
    messenger.setMockMethodCallHandler(_plugin, null);
    messenger.setMockMethodCallHandler(_dictation, null);
    messenger.setMockMethodCallHandler(_tts, null);
  });

  test('the choices are kept on the phone and a word that is not a choice means follow the PC', () async {
    expect((settings.sttEngine, settings.ttsVoiceFor('it')), ('', ''));
    await settings.setSttEngine('system');
    await settings.setTtsVoiceFor('it', 'it-it-x-kda-local|it-IT');
    await settings.setTtsVoiceFor('en', 'en-gb-x-rjs-local|en-GB');
    expect((settings.sttEngine, settings.ttsVoiceFor('it'), settings.ttsVoiceFor('en')), ('system', 'it-it-x-kda-local|it-IT', 'en-gb-x-rjs-local|en-GB'));
    await settings.setTtsVoiceFor('it', '');
    expect((settings.ttsVoiceFor('it'), settings.ttsVoiceFor('en')), ('', 'en-gb-x-rjs-local|en-GB'));
    await settings.setSttEngine('whisper-on-the-moon');
    expect(settings.sttEngine, '');
  });

  test('with its own recognizer chosen the phone starts it without asking the PC, whatever the PC says for phones', () async {
    await settings.setSttEngine('system');
    expect(await voice.listen((_, _) {}), isTrue);
    expect(started.single['engine'], 'system');
  });

  test('reading uses the voice chosen for the language of the speech, and none when the phone has no choice', () async {
    await voice.speak('ciao');
    expect(ttsCalls.any((c) => c.method == 'setVoice'), isFalse);
    await settings.setTtsVoiceFor('en', 'en-gb-x-rjs-local|en-GB');
    await voice.speak('ciao');
    expect(ttsCalls.any((c) => c.method == 'setVoice'), isFalse, reason: 'the voice chosen is for English, the speech is Italian');
    await settings.setTtsVoiceFor('it', 'it-it-x-kda-local|it-IT');
    await voice.speak('ciao');
    final set = ttsCalls.firstWhere((c) => c.method == 'setVoice');
    expect(Map<String, dynamic>.from(set.arguments as Map), {'name': 'it-it-x-kda-local', 'locale': 'it-IT'});
  });

  testWidgets('a voice is heard in its own language before it is chosen', (tester) async {
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: SingleChildScrollView(child: VoiceChoices(settings: settings, voice: voice)))));
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.byKey(const ValueKey('preview-it-it-x-kda-local|it-IT')));
    await tester.tap(find.byKey(const ValueKey('preview-it-it-x-kda-local|it-IT')));
    await tester.pumpAndSettle();
    expect(ttsCalls.where((c) => c.method == 'setLanguage').last.arguments, 'it-IT');
    expect(Map<String, dynamic>.from(ttsCalls.firstWhere((c) => c.method == 'setVoice').arguments as Map)['name'], 'it-it-x-kda-local');
    expect(ttsCalls.lastWhere((c) => c.method == 'speak').arguments, previewText('it'));
  });

  testWidgets('the languages are chosen, each voice has a radio button, and a voice that is not on the phone cannot be chosen', (tester) async {
    settings = await AppSettings.load(secrets: FakeSecretStore());
    await settings.setTtsLanguages(['it']);
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: SingleChildScrollView(child: VoiceChoices(settings: settings, voice: voice)))));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('voices-it')), findsOneWidget);
    expect(find.byKey(const ValueKey('voices-fr')), findsNothing);
    expect(find.text('French (1/1)'), findsOneWidget);
    await tester.ensureVisible(find.byKey(const ValueKey('voice-it-it-x-kda-local|it-IT')));
    await tester.tap(find.byKey(const ValueKey('voice-it-it-x-kda-local|it-IT')));
    await tester.pumpAndSettle();
    expect(settings.ttsVoiceFor('it'), 'it-it-x-kda-local|it-IT');
    await tester.ensureVisible(find.byKey(const ValueKey('voice-it-it-x-ita-local|it-IT')));
    await tester.tap(find.byKey(const ValueKey('voice-it-it-x-ita-local|it-IT')));
    await tester.pumpAndSettle();
    expect(settings.ttsVoiceFor('it'), 'it-it-x-kda-local|it-IT', reason: 'a voice with no data on the phone and no network is not chosen');
    await tester.ensureVisible(find.byKey(const ValueKey('lang-fr')));
    await tester.tap(find.byKey(const ValueKey('lang-fr')));
    await tester.pumpAndSettle();
    expect(settings.ttsLanguages, ['fr', 'it']);
    expect(find.byKey(const ValueKey('voices-fr')), findsOneWidget);
  });

  testWidgets('download and remove open the engine screens, and a voice with no data and no network offers the same screen from its preview', (tester) async {
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: SingleChildScrollView(child: VoiceChoices(settings: settings, voice: voice)))));
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.byKey(const ValueKey('voices-install')));
    await tester.tap(find.byKey(const ValueKey('voices-install')));
    await tester.tap(find.byKey(const ValueKey('voices-settings')));
    await tester.ensureVisible(find.byKey(const ValueKey('preview-it-it-x-ita-local|it-IT')));
    await tester.tap(find.byKey(const ValueKey('preview-it-it-x-ita-local|it-IT')));
    await tester.pumpAndSettle();
    expect(screens, ['install', 'settings', 'install']);
  });

  test('Cohere chosen and not installed: dictation does not start and does not download by itself, and says where to install', () async {
    await settings.setSttEngine('cohere');
    expect(await voice.nanoInstalled(), isFalse);
    expect(await voice.listen((_, _) {}), isFalse);
    expect(voice.problem, Texts.t('stt.err.notinstalled'));
    expect(started, isEmpty);
    expect(models.listSync(), isEmpty, reason: 'nothing was fetched');
  });

  test('Cohere chosen and installed: dictation starts with it', () async {
    File('${models.path}/nano.gguf').writeAsBytesSync([1, 2, 3]);
    await settings.setSttEngine('cohere');
    expect(await voice.listen((_, _) {}), isTrue);
    expect(started.single['engine'], 'nano');
  });

  testWidgets('the model shows as missing with an Install button, then as installed with Remove, and Remove takes the file off', (tester) async {
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: SingleChildScrollView(child: VoiceChoices(settings: settings, voice: voice)))));
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('nano-install')), findsOneWidget);
    expect(find.text(Texts.t('set.nano.missing', [335])), findsOneWidget);
    File('${models.path}/nano.gguf').writeAsBytesSync([1, 2, 3]);
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: SingleChildScrollView(child: VoiceChoices(key: UniqueKey(), settings: settings, voice: voice)))));
    await tester.pumpAndSettle();
    expect(find.text(Texts.t('set.nano.ready', [335])), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('nano-remove')));
    await tester.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 300)));          // the file is deleted by the real file system
    await tester.pumpAndSettle();
    await tester.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 100)));
    await tester.pumpAndSettle();
    expect(File('${models.path}/nano.gguf').existsSync(), isFalse);
    expect(find.byKey(const ValueKey('nano-install')), findsOneWidget);
  });

  testWidgets('the recognizer list is in Settings and a choice is kept', (tester) async {
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: SingleChildScrollView(child: VoiceChoices(settings: settings, voice: voice)))));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('stt-choice')));
    await tester.pumpAndSettle();
    await tester.tap(find.text(Texts.t('set.stt.system')).last);
    await tester.pumpAndSettle();
    expect(settings.sttEngine, 'system');
  });
}
