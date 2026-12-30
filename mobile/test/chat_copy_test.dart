import 'package:basalt_mobile/src/api.dart';
import 'package:basalt_mobile/src/chat_screen.dart';
import 'package:basalt_mobile/src/i18n.dart';
import 'package:basalt_mobile/src/settings.dart';
import 'package:basalt_mobile/src/voice.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'secret_fakes.dart';

/// A conversation that already has a question and its answer.
class AnsweredServer extends Api {
  AnsweredServer(super.settings, this.answer);
  final String answer;

  @override
  Future<Map<String, dynamic>> get(String path, {Map<String, String>? query}) async {
    if (path == '/api/agent/sessions/s1/history') {
      return {
        'session': {'id': 's1', 'title': 'Work', 'state': 'idle', 'mode': 'default', 'images': 'high', 'charts': ''},
        'messages': [
          {'role': 'user', 'content': 'the question', 'ts': 1000.0},
          {'role': 'assistant', 'content': answer, 'ts': 1001.0},
        ],
      };
    }
    if (path == '/api/agent/sessions/s1/events') return {'events': <Object>[], 'next': 0, 'state': 'idle'};
    throw ApiError(404, 'not found');
  }

  @override
  Future<Map<String, dynamic>> post(String path, [Map<String, dynamic>? body]) async => {};
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final copied = <String>[];
  String? refusal;

  setUp(() {
    Texts.use('en');
    copied.clear();
    refusal = null;
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger.setMockMethodCallHandler(SystemChannels.platform, (call) async {
      if (call.method == 'Clipboard.setData') {
        if (refusal != null) throw PlatformException(code: 'error', message: refusal);
        copied.add((call.arguments as Map)['text'] as String);
      }
      return null;
    });
  });
  tearDown(() => TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger.setMockMethodCallHandler(SystemChannels.platform, null));

  Future<void> open(WidgetTester t, String answer) async {
    final reporter = FlutterError.onError;
    FlutterError.onError = (d) { if (!'${d.exception}'.contains('overflowed')) reporter!(d); };        // the test font is wider than the phone's: the width of the buttons' row is not what this test looks at
    addTearDown(() => FlutterError.onError = reporter);
    t.view.physicalSize = const Size(360 * 3, 800 * 3);
    t.view.devicePixelRatio = 3;
    addTearDown(t.view.reset);
    SharedPreferences.setMockInitialValues({});
    final settings = await AppSettings.load(secrets: FakeSecretStore());
    await t.pumpWidget(MaterialApp(home: ChatScreen(api: AnsweredServer(settings, answer), settings: settings, voice: Voice(settings), sessionId: 's1')));
    await t.pump(const Duration(milliseconds: 50));
    await t.pump(const Duration(milliseconds: 400));
  }

  Finder copyButtons() => find.byTooltip('Copy');

  testWidgets('the copy icon under an answer puts the answer on the clipboard and says so', (t) async {
    await open(t, 'The whole answer.');
    expect(copyButtons(), findsNWidgets(2));            // under the question and under the answer
    await t.tap(copyButtons().last);
    await t.pump();
    expect(copied, ['The whole answer.']);
    expect(find.text('Copied.'), findsOneWidget);
  });

  testWidgets('the copy icon under a question copies the question', (t) async {
    await open(t, 'The whole answer.');
    await t.tap(copyButtons().first);
    await t.pump();
    expect(copied, ['the question']);
  });

  testWidgets('a clipboard the phone refuses is said, with the size of the text, and not shown as copied', (t) async {
    refusal = 'Binder transaction failed';
    await open(t, 'A long answer. ' * 100);
    await t.tap(copyButtons().last);
    await t.pump();
    expect(copied, isEmpty);
    expect(find.text('Copied.'), findsNothing);
    expect(find.textContaining('Could not copy (1499 characters)'), findsOneWidget);
    expect(find.textContaining('Binder transaction failed'), findsOneWidget);
  });
}
