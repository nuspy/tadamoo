import 'dart:convert';

import 'package:basalt_mobile/src/i18n.dart';
import 'package:basalt_mobile/src/settings.dart';
import 'package:basalt_mobile/src/voice.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'secret_fakes.dart';

const _channel = MethodChannel('plugin.csdcorp.com/speech_to_text');

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final messenger = TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
  final started = <Map<dynamic, dynamic>>[];
  var stops = 0;

  setUp(() {
    Texts.use('en');
    started.clear();
    stops = 0;
    messenger.setMockMethodCallHandler(_channel, (call) async {
      switch (call.method) {
        case 'initialize':
        case 'has_permission':
          return true;
        case 'listen':
          started.add(Map<dynamic, dynamic>.from(call.arguments as Map));
          return true;
        case 'stop':
          stops++;
          return null;
        case 'locales':
          return <String>[];
        default:
          return null;
      }
    });
  });

  // what the phone's recognizer tells the app
  Future<void> platform(String method, Object arguments) async {
    await messenger.handlePlatformMessage(_channel.name, const StandardMethodCodec().encodeMethodCall(MethodCall(method, arguments)), (_) {});
  }

  Future<void> said(String words, {bool last = false}) => platform('textRecognition', jsonEncode({'alternates': [{'recognizedWords': words, 'confidence': 0.9}], 'resultType': last ? 2 : 0}));

  // the plugin keeps one listener for the whole app: one Voice for all the tests, as in the app
  late Voice shared;
  setUpAll(() async {
    SharedPreferences.setMockInitialValues({});
    shared = Voice(await AppSettings.load(secrets: FakeSecretStore()));
  });
  Future<Voice> open() async => shared;

  testWidgets('a session the recognizer ends on silence starts again, and the words are kept, until the person stops it', (t) async {
    final voice = await open();
    final texts = <String>[];
    expect(await voice.listen((words, done) => texts.add(words)), isTrue);
    expect(started.length, 1);
    expect(voice.listening, isTrue);

    await platform('notifyStatus', 'listening');
    await said('ciao');
    await said('ciao a tutti', last: true);
    await platform('notifyStatus', 'done');                  // the recognizer gave up on the silence
    await platform('notifyStatus', 'notListening');          // and says so twice
    await t.pump(const Duration(milliseconds: 400));
    expect(started.length, 2, reason: 'one new session, not two');
    expect(voice.listening, isTrue);

    await platform('notifyStatus', 'listening');
    await said('come va');
    expect(texts.last, 'ciao a tutti come va');

    await platform('notifyError', jsonEncode({'errorMsg': 'error_speech_timeout', 'permanent': true}));
    await t.pump(const Duration(milliseconds: 400));
    expect(started.length, 3, reason: 'a silence is not an error');

    await platform('notifyStatus', 'listening');
    await said('bene');
    expect(texts.last, 'ciao a tutti come va bene');

    await voice.stopListening();
    expect(stops, greaterThan(0));
    await platform('notifyStatus', 'done');
    await t.pump(const Duration(seconds: 3));
    expect(started.length, 3, reason: 'no new session once the person stopped it');
    expect(voice.listening, isFalse);
    await t.pump(const Duration(seconds: 40));            // the plugin's own pause timer runs out
    expect(started.length, 3);
  });

  testWidgets('the pause the recognizer is told to wait is long', (t) async {
    final voice = await open();
    await voice.listen((words, done) {});
    final options = started.single;
    expect(options['pauseFor'], greaterThanOrEqualTo(30000));
    await voice.stopListening();
    await t.pump(const Duration(seconds: 3));
  });

  testWidgets('a recognizer that refuses at once again and again is given up on with its message', (t) async {
    final voice = await open();
    await voice.listen((words, done) {});
    for (var i = 0; i < 6; i++) {
      await platform('notifyError', jsonEncode({'errorMsg': 'error_no_match', 'permanent': true}));
      await t.pump(const Duration(milliseconds: 400));
    }
    expect(voice.listening, isFalse);
    expect(voice.problem, isNotNull);
    expect(started.length, lessThan(7));
  });

  testWidgets('a real error (no permission) stops it and is reported', (t) async {
    final voice = await open();
    await voice.listen((words, done) {});
    await platform('notifyError', jsonEncode({'errorMsg': 'error_permission', 'permanent': true}));
    await t.pump(const Duration(milliseconds: 400));
    expect(started.length, 1);
    expect(voice.listening, isFalse);
    expect(voice.problem, 'error_permission');
  });
}
