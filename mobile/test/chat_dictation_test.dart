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

const _dictation = MethodChannel('app.basalt/dictation');
const _plugin = MethodChannel('plugin.csdcorp.com/speech_to_text');

class Server extends Api {
  Server(super.settings);
  final List<String> sent = [];

  @override
  Future<Map<String, dynamic>> get(String path, {Map<String, String>? query}) async {
    if (path == '/api/agent/sessions/s1/history') {
      return {'session': {'id': 's1', 'title': 'Work', 'state': 'idle', 'mode': 'default', 'images': 'high', 'charts': ''}, 'messages': <Object>[]};
    }
    if (path == '/api/agent/sessions/s1/events') return {'events': <Object>[], 'next': 0, 'state': 'idle'};
    throw ApiError(404, 'not found');
  }

  @override
  Future<Map<String, dynamic>> post(String path, [Map<String, dynamic>? body]) async {
    if (path.endsWith('/send')) sent.add('${body!['text']}');
    return {};
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final messenger = TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
  var stops = 0;

  setUp(() {
    Texts.use('en');
    stops = 0;
    messenger.setMockMethodCallHandler(_plugin, (call) async => call.method == 'initialize' || call.method == 'has_permission' ? true : null);
    messenger.setMockMethodCallHandler(_dictation, (call) async {
      if (call.method == 'start') return {'ok': true, 'segmented': true};
      if (call.method == 'stop') stops++;
      return null;
    });
  });

  // what the phone's recognizer tells the app
  Future<void> event(String kind, [String text = '']) async {
    await messenger.handlePlatformMessage(_dictation.name, const StandardMethodCodec().encodeMethodCall(MethodCall('event', {'kind': kind, 'text': text, 'error': ''})), (_) {});
  }

  Future<(Server, Voice)> open(WidgetTester t) async {
    t.view.physicalSize = const Size(360 * 3, 800 * 3);
    t.view.devicePixelRatio = 3;
    addTearDown(t.view.reset);
    SharedPreferences.setMockInitialValues({'sttEngine': 'system'});
    final settings = await AppSettings.load(secrets: FakeSecretStore());
    final api = Server(settings);
    final voice = Voice(settings);
    await t.pumpWidget(MaterialApp(home: ChatScreen(api: api, settings: settings, voice: voice, sessionId: 's1')));
    await t.pump(const Duration(milliseconds: 50));
    return (api, voice);
  }

  Future<void> close(WidgetTester t) async {
    await t.pumpWidget(const SizedBox());
    await t.pump(const Duration(seconds: 1));
  }

  String shown(WidgetTester t) => t.widget<TextField>(find.byType(TextField).last).controller!.text;

  testWidgets('a tap on the microphone listens until the message is sent: the box is emptied, the microphone goes off and the sent words do not come back', (t) async {
    final (api, voice) = await open(t);
    await t.tap(find.byTooltip('mic'));
    await t.pump(const Duration(milliseconds: 50));
    expect(voice.listening, isTrue);
    await event('partial', 'hello there');
    await t.pump();
    expect(shown(t), 'hello there');

    await t.tap(find.byTooltip('Send'));
    await t.pump(const Duration(milliseconds: 50));
    expect(api.sent, ['hello there']);
    expect(shown(t), '');
    expect(voice.listening, isFalse, reason: 'sending ends a dictation that was started with a tap');
    expect(stops, 1);

    await event('segment', 'hello there');                 // the recognizer's last words come after the stop
    await event('ended');
    await t.pump();
    expect(shown(t), '', reason: 'what was sent is not written again');
    await close(t);
  });

  testWidgets('a hold of a second and a half keeps the microphone on: each message sent starts an empty text and the words already sent are not told again', (t) async {
    final (api, voice) = await open(t);
    final g = await t.startGesture(t.getCenter(find.byTooltip('mic')));
    await t.pump(const Duration(milliseconds: 1000));
    expect(voice.listening, isFalse, reason: 'a second is not enough');
    await t.pump(const Duration(milliseconds: 700));
    await g.up();
    await t.pump(const Duration(milliseconds: 50));
    expect(voice.listening, isTrue);
    expect(find.byIcon(Icons.all_inclusive), findsOneWidget, reason: 'a mark says it stays on');

    await event('partial', 'first message');
    await t.pump();
    expect(shown(t), 'first message');
    await t.tap(find.byTooltip('Send'));
    await t.pump(const Duration(milliseconds: 50));
    expect(api.sent, ['first message']);
    expect(shown(t), '');
    expect(voice.listening, isTrue);
    expect(stops, 0);

    await event('partial', 'first message and the second');     // the recognizer tells the stretch again from its start
    await t.pump();
    expect(shown(t), 'and the second');
    await event('segment', 'first message and the second');
    await t.pump();
    expect(shown(t), 'and the second');
    await event('partial', 'then a third');
    await t.pump();
    expect(shown(t), 'and the second then a third');
    await t.tap(find.byTooltip('Send'));
    await t.pump(const Duration(milliseconds: 50));
    expect(api.sent.last, 'and the second then a third');
    expect(shown(t), '');

    await t.tap(find.byTooltip('mic'));                          // a tap stops it
    await t.pump(const Duration(milliseconds: 50));
    expect(voice.listening, isFalse);
    await close(t);
  });

  testWidgets('while the words come in, the box scrolls to show their end', (t) async {
    await open(t);
    await t.tap(find.byTooltip('mic'));
    await t.pump(const Duration(milliseconds: 50));
    final words = [for (var i = 1; i <= 60; i++) 'word$i'].join(' ');
    var said = '';
    for (final w in words.split(' ')) {
      said = said.isEmpty ? w : '$said $w';
      await event('partial', said);
      await t.pump();
    }
    await t.pump();
    final field = t.widget<EditableText>(find.byType(EditableText).last);
    final position = field.scrollController!.position;
    expect(position.maxScrollExtent, greaterThan(0), reason: 'the text is longer than the six lines of the box');
    expect(position.pixels, position.maxScrollExtent, reason: 'the last words are in view');
    await t.tap(find.byTooltip('mic'));
    await t.pump(const Duration(milliseconds: 50));
    await close(t);
  });
}
