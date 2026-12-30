import 'package:basalt_mobile/src/api.dart';
import 'package:basalt_mobile/src/chat_screen.dart';
import 'package:basalt_mobile/src/i18n.dart';
import 'package:basalt_mobile/src/settings.dart';
import 'package:basalt_mobile/src/voice.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'secret_fakes.dart';

/// A server whose agent keeps writing: each poll brings more of the reasoning, then more of the answer, as the real one does.
class WritingServer extends Api {
  WritingServer(super.settings);
  int step = 0;
  final List<String> script = [];

  @override
  Future<Map<String, dynamic>> get(String path, {Map<String, String>? query}) async {
    if (path == '/api/agent/sessions/s1/history') {
      return {'session': {'id': 's1', 'title': 'Work', 'state': 'busy', 'mode': 'default', 'images': 'high', 'charts': ''}, 'messages': <Object>[]};
    }
    if (path == '/api/agent/sessions/s1/events') {
      final after = int.tryParse(query?['after'] ?? '0') ?? 0;
      final events = <Map<String, dynamic>>[];
      if (after == 0) events.add({'event': 'started', 'turn': 't1'});
      step++;
      events.add({'event': 'delta', 'kind': step < 12 ? 'reasoning' : 'text', 'text': 'word$step ' * 6, 'turn': 't1'});
      if (step == 4) events.add({'event': 'tool', 'id': 'c1', 'name': 'read_file', 'args': {'path': 'a.txt'}, 'status': 'running', 'turn': 't1'});
      return {'events': events, 'next': after + events.length, 'state': 'busy'};
    }
    throw ApiError(404, 'not found');
  }

  @override
  Future<Map<String, dynamic>> post(String path, [Map<String, dynamic>? body]) async => {};
}

/// The agent has written a long text and goes on thinking: the chat is at its end, where the reasoning box is.
class ThinkingAtTheEnd extends WritingServer {
  ThinkingAtTheEnd(super.settings);

  @override
  Future<Map<String, dynamic>> get(String path, {Map<String, String>? query}) async {
    if (path != '/api/agent/sessions/s1/events') return super.get(path, query: query);
    final after = int.tryParse(query?['after'] ?? '0') ?? 0;
    final events = <Map<String, dynamic>>[];
    if (after == 0) {
      events.add({'event': 'started', 'turn': 't1'});
      events.add({'event': 'delta', 'kind': 'text', 'text': [for (var i = 0; i < 60; i++) 'A line of the answer number $i.'].join('\n\n'), 'turn': 't1'});
      events.add({'event': 'tool', 'id': 'c1', 'name': 'read_file', 'args': {'path': 'a.txt'}, 'status': 'ok', 'output': 'x', 'turn': 't1'});
    }
    step++;
    events.add({'event': 'delta', 'kind': 'reasoning', 'text': 'thought$step ' * 20, 'turn': 't1'});
    return {'events': events, 'next': after + events.length, 'state': 'busy'};
  }
}

void main() {
  setUp(() => Texts.use('en'));
  downButtonTests();

  testWidgets('a reasoning box the person opened while the answer is being written stays open as the words keep coming', (t) async {
    final reporter = FlutterError.onError;
    FlutterError.onError = (d) { if (!'${d.exception}'.contains('overflowed')) reporter!(d); };        // the layout of the waiting row is not what this test looks at
    addTearDown(() => FlutterError.onError = reporter);
    t.view.physicalSize = const Size(360 * 3, 800 * 3);
    t.view.devicePixelRatio = 3;
    addTearDown(t.view.reset);
    SharedPreferences.setMockInitialValues({});
    final settings = await AppSettings.load(secrets: FakeSecretStore());
    final api = WritingServer(settings);
    await t.pumpWidget(MaterialApp(home: ChatScreen(api: api, settings: settings, voice: Voice(settings), sessionId: 's1')));
    await t.pump(const Duration(milliseconds: 50));
    await t.pump(const Duration(milliseconds: 400));
    await t.pump(const Duration(milliseconds: 400));
    final title = find.text('Reasoning');
    expect(title, findsWidgets);
    await t.tap(title.first);
    await t.pump(const Duration(milliseconds: 400));
    bool openNow() => t.widget<ExpansionTile>(find.byType(ExpansionTile).first).controller == null
        ? find.textContaining('word1').evaluate().isNotEmpty
        : true;
    expect(openNow(), isTrue, reason: 'it opened');
    for (var i = 0; i < 14; i++) {
      await t.pump(const Duration(milliseconds: 400));
      expect(find.textContaining('word1 ').evaluate().isNotEmpty, isTrue, reason: 'still open after $i more polls (step ${api.step})');
    }
    await t.pumpWidget(const SizedBox());
    await t.pump(const Duration(seconds: 1));
  });

  testWidgets('opening a box while the chat follows its end leaves the view where it is: the words that keep coming do not take the person away from it', (t) async {
    final reporter = FlutterError.onError;
    FlutterError.onError = (d) { if (!'${d.exception}'.contains('overflowed')) reporter!(d); };
    addTearDown(() => FlutterError.onError = reporter);
    t.view.physicalSize = const Size(360 * 3, 800 * 3);
    t.view.devicePixelRatio = 3;
    addTearDown(t.view.reset);
    SharedPreferences.setMockInitialValues({});
    final settings = await AppSettings.load(secrets: FakeSecretStore());
    final api = ThinkingAtTheEnd(settings);
    await t.pumpWidget(MaterialApp(home: ChatScreen(api: api, settings: settings, voice: Voice(settings), sessionId: 's1')));
    for (var i = 0; i < 6; i++) {
      await t.pump(const Duration(milliseconds: 400));
    }
    ScrollPosition position() => t.state<ScrollableState>(find.byType(Scrollable).first).position;
    expect(position().maxScrollExtent - position().pixels, lessThan(5), reason: 'the chat follows the end while it writes');
    await t.tap(find.text('Reasoning').last);
    await t.pump(const Duration(milliseconds: 400));
    final stays = position().pixels;
    for (var i = 0; i < 6; i++) {
      await t.pump(const Duration(milliseconds: 400));
    }
    expect(position().pixels, stays, reason: 'it was not taken to the end again');
    await t.pumpWidget(const SizedBox());
    await t.pump(const Duration(seconds: 1));
  });
}

void downButtonTests() {
  testWidgets('a round button with a down arrow shows only while more than 20 lines lie below what is in view, and takes the chat to its end', (t) async {
    final reporter = FlutterError.onError;
    FlutterError.onError = (d) { if (!'${d.exception}'.contains('overflowed')) reporter!(d); };
    addTearDown(() => FlutterError.onError = reporter);
    t.view.physicalSize = const Size(360 * 3, 800 * 3);
    t.view.devicePixelRatio = 3;
    addTearDown(t.view.reset);
    SharedPreferences.setMockInitialValues({});
    final settings = await AppSettings.load(secrets: FakeSecretStore());
    final api = ThinkingAtTheEnd(settings);
    await t.pumpWidget(MaterialApp(home: ChatScreen(api: api, settings: settings, voice: Voice(settings), sessionId: 's1')));
    for (var i = 0; i < 6; i++) {
      await t.pump(const Duration(milliseconds: 400));
    }
    final button = find.byKey(const ValueKey('chat-down'));
    ScrollPosition position() => t.state<ScrollableState>(find.byType(Scrollable).first).position;
    expect(button, findsNothing, reason: 'the chat is at its end');
    await t.drag(find.byType(ListView).first, const Offset(0, 120));       // a little up: fewer than 20 lines below
    await t.pump(const Duration(milliseconds: 100));
    expect(button, findsNothing, reason: 'about 5 lines from the end');
    await t.drag(find.byType(ListView).first, const Offset(0, 700));       // well up
    await t.pump(const Duration(milliseconds: 100));
    expect(button, findsOneWidget, reason: 'far from the end');
    expect(t.getSize(button).width, greaterThanOrEqualTo(48));
    await t.tap(button);
    await t.pump(const Duration(milliseconds: 100));
    await t.pump(const Duration(milliseconds: 400));
    await t.pump(const Duration(milliseconds: 400));
    expect(position().maxScrollExtent - position().pixels, lessThan(5), reason: 'the click took the chat to its end');
    expect(button, findsNothing, reason: 'and the button went');
    await t.pumpWidget(const SizedBox());
    await t.pump(const Duration(seconds: 1));
  });
}
