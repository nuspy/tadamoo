import 'package:basalt_mobile/src/i18n.dart';
import 'package:basalt_mobile/src/settings.dart';
import 'package:basalt_mobile/src/voice.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'secret_fakes.dart';

const _dictation = MethodChannel('app.basalt/dictation');
const _plugin = MethodChannel('plugin.csdcorp.com/speech_to_text');

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final messenger = TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
  final started = <Map<dynamic, dynamic>>[];
  var stops = 0;
  Map<String, Object?> answer = {'ok': true, 'segmented': true};

  setUp(() {
    Texts.use('en');
    started.clear();
    stops = 0;
    answer = {'ok': true, 'segmented': true};
    messenger.setMockMethodCallHandler(_plugin, (call) async => call.method == 'initialize' || call.method == 'has_permission' ? true : null);
    messenger.setMockMethodCallHandler(_dictation, (call) async {
      switch (call.method) {
        case 'start':
          started.add(Map<dynamic, dynamic>.from(call.arguments as Map));
          return answer;
        case 'stop':
          stops++;
          return null;
        default:
          return null;
      }
    });
  });

  // what the phone's recognizer tells the app, through the app's own channel
  Future<void> event(String kind, {String text = '', String error = ''}) async {
    await messenger.handlePlatformMessage(_dictation.name, const StandardMethodCodec().encodeMethodCall(MethodCall('event', {'kind': kind, 'text': text, 'error': error})), (_) {});
  }

  late Voice voice;
  setUpAll(() async {
    SharedPreferences.setMockInitialValues({'sttEngine': 'system'});          // these tests are about Android's own recognizer: the phone's own choice
    voice = Voice(await AppSettings.load(secrets: FakeSecretStore()));
  });

  testWidgets('one session goes through the pauses: the words of each stretch are added, and nothing is lost when the person stops', (t) async {
    final texts = <String>[];
    expect(await voice.listen((words, done) => texts.add(words)), isTrue);
    expect(started.single['locale'], 'en-GB');
    expect(voice.listening, isTrue);

    await event('partial', text: 'ciao');
    await event('partial', text: 'ciao a tutti');
    await event('segment', text: 'ciao a tutti');
    expect(texts.last, 'ciao a tutti');
    await event('partial', text: 'come va');
    expect(texts.last, 'ciao a tutti come va');
    await event('segment', text: 'come va');
    await event('partial', text: '');
    expect(texts.last, 'ciao a tutti come va', reason: 'an empty result takes nothing away');
    expect(texts.where((x) => x.isEmpty), isEmpty);

    await voice.stopListening();
    expect(stops, 1);
    expect(voice.listening, isFalse);
    await event('segment', text: 'bene');                // the last words come after the stop
    await event('ended');
    expect(texts.last, 'ciao a tutti come va bene');
    await t.pump(const Duration(seconds: 3));
    expect(started.length, 1, reason: 'no new session once the person stopped it');
  });

  testWidgets('taking the text starts a new one: the words already taken are not told again, in the same stretch or after it closes', (t) async {
    final texts = <String>[];
    await voice.listen((words, done) => texts.add(words));
    await event('partial', text: 'ciao a tutti');
    voice.startOver();
    await event('partial', text: 'ciao a tutti come va');
    expect(texts.last, 'come va');
    await event('partial', text: 'ciao a tutti');                 // nothing new yet: nothing is told
    expect(texts.last, 'come va');
    await event('segment', text: 'ciao a tutti come va');
    expect(texts.last, 'come va');
    voice.startOver();
    await event('partial', text: 'bene');                         // a new stretch starts from its own beginning
    expect(texts.last, 'bene');
    await voice.stopListening();
  });

  testWidgets('stopping with the text taken tells nothing more and forgets what was heard', (t) async {
    final texts = <String>[];
    await voice.listen((words, done) => texts.add(words));
    await event('partial', text: 'ciao');
    await voice.stopListening(discard: true);
    final told = texts.length;
    await event('segment', text: 'ciao');
    await event('ended');
    expect(texts.length, told);
    await voice.listen((words, done) => texts.add(words));
    await event('partial', text: 'nuovo');
    expect(texts.last, 'nuovo', reason: 'the next dictation does not start with the old words');
    await voice.stopListening();
  });

  testWidgets('a session the recognizer ends by itself starts again and the words are kept', (t) async {
    final texts = <String>[];
    await voice.listen((words, done) => texts.add(words));
    await event('partial', text: 'ciao');
    await event('final', text: 'ciao a tutti');
    await event('ended');                                // told twice: one new session
    await t.pump(const Duration(milliseconds: 400));
    expect(started.length, 2);
    expect(voice.listening, isTrue);

    await event('partial', text: 'come va');
    expect(texts.last, 'ciao a tutti come va');

    await event('error', error: 'error_speech_timeout');
    await t.pump(const Duration(milliseconds: 400));
    expect(started.length, 3, reason: 'a silence is not an error');
    await event('partial', text: 'bene');
    expect(texts.last, 'ciao a tutti come va bene');
    await voice.stopListening();
  });

  testWidgets('a recognizer that refuses at once again and again is given up on with its message', (t) async {
    await voice.listen((words, done) {});
    for (var i = 0; i < 6; i++) {
      await event('error', error: 'error_no_match');
      await t.pump(const Duration(seconds: 1));
    }
    expect(voice.listening, isFalse);
    expect(voice.problem, isNotNull);
    expect(started.length, lessThan(7));
  });

  testWidgets('a real error (the network) stops it and is reported', (t) async {
    await voice.listen((words, done) {});
    await event('error', error: 'error_network');
    await t.pump(const Duration(milliseconds: 400));
    expect(started.length, 1);
    expect(voice.listening, isFalse);
    expect(voice.problem, 'error_network');
  });

  testWidgets('a start the phone refuses is reported and the microphone is not left on', (t) async {
    answer = {'ok': false, 'problem': 'error_permission'};
    expect(await voice.listen((words, done) {}), isFalse);
    expect(voice.listening, isFalse);
    expect(voice.problem, 'error_permission');
  });
}
