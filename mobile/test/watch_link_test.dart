import 'package:basalt_mobile/src/i18n.dart';
import 'package:basalt_mobile/src/settings.dart';
import 'package:basalt_mobile/src/watch_link.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'secret_fakes.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const channel = MethodChannel('app.basalt/watch');
  late AppSettings settings;
  late List<MethodCall> calls;
  Map<String, Object?> status = {'running': false};

  setUp(() async {
    Texts.use('en');
    calls = [];
    status = {'running': false, 'watch': false, 'link': 'offline', 'phase': 'idle', 'problem': '', 'configured': true};
    SharedPreferences.setMockInitialValues({'address': '100.64.1.2:7232'});
    settings = await AppSettings.load(secrets: FakeSecretStore());
    await settings.setServer(address: '100.64.1.2:7232', key: 'phone-key');
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger.setMockMethodCallHandler(channel, (call) async {
      calls.add(call);
      return call.method == 'status' ? status : null;
    });
    addTearDown(() => TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger.setMockMethodCallHandler(channel, null));
  });

  test('the service gets the PC address as a WebSocket, the key and the choices of the Avatar tab when the link is on', () async {
    await settings.setWatchLink(true);
    await settings.setSpeechLocale('fr-FR');
    await settings.setAvatarBrain('harness');
    await settings.setAvatarPersona('shan');
    final link = WatchLink(settings, android: true);
    await link.apply();
    final args = Map<String, Object?>.from(calls.single.arguments as Map);
    expect(calls.single.method, 'apply');
    expect(args['enabled'], true);
    expect(args['url'], 'ws://100.64.1.2:7232/api/voice/gateway/ws');
    expect(args['key'], 'phone-key');
    expect(args['lang'], 'fr');
    expect(args['brain'], 'harness');
    expect(args['persona'], 'shan');
    link.dispose();
  });

  test('with the switch off, or no key, the service is told to stop', () async {
    final link = WatchLink(settings, android: true);
    await link.apply();
    expect((calls.last.arguments as Map)['enabled'], false);
    await settings.setWatchLink(true);
    await settings.setServer(address: '100.64.1.2:7232', key: '');
    await link.apply();
    expect((calls.last.arguments as Map)['enabled'], false);
    link.dispose();
  });

  test('a change of what the service uses is sent once, and a change of something else is not', () async {
    final link = WatchLink(settings, android: true);
    await settings.setWatchLink(true);
    await Future<void>.delayed(Duration.zero);
    expect(calls.where((c) => c.method == 'apply').length, 1);
    await settings.setAutoSpeak(true);
    await Future<void>.delayed(Duration.zero);
    expect(calls.where((c) => c.method == 'apply').length, 1);
    await settings.setAvatarPersona('otto');
    await Future<void>.delayed(Duration.zero);
    expect(calls.where((c) => c.method == 'apply').length, 2);
    expect((calls.last.arguments as Map)['persona'], 'otto');
    link.dispose();
  });

  test('off the phone nothing is called', () async {
    final link = WatchLink(settings, android: false);
    await settings.setWatchLink(true);
    await link.apply();
    expect(calls, isEmpty);
    link.dispose();
  });

  Future<void> show(WidgetTester tester) async {
    final link = WatchLink(settings, android: true);
    addTearDown(link.dispose);
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: WatchLinkTile(settings: settings, link: link, every: const Duration(milliseconds: 50)))));
    await tester.pump(const Duration(milliseconds: 10));
  }

  String line(WidgetTester tester) => tester.widget<Text>(find.byKey(const ValueKey('watch-state'))).data!;

  testWidgets('the line under the switch follows what the service reports', (tester) async {
    await show(tester);
    expect(line(tester), Texts.t('watch.off'));

    await tester.tap(find.byKey(const ValueKey('watch-switch')));
    await tester.pump(const Duration(milliseconds: 10));
    expect(settings.watchLink, true);
    expect(calls.any((c) => c.method == 'apply' && (c.arguments as Map)['enabled'] == true), true);

    status = {...status, 'running': true};
    await tester.pump(const Duration(milliseconds: 100));
    expect(line(tester), Texts.t('watch.nowatch'));

    status = {...status, 'watch': true, 'link': 'connecting'};
    await tester.pump(const Duration(milliseconds: 100));
    expect(line(tester), Texts.t('watch.pc'));

    status = {...status, 'link': 'ready'};
    await tester.pump(const Duration(milliseconds: 100));
    expect(line(tester), Texts.t('watch.ready'));

    status = {...status, 'problem': 'voice_not_loaded'};
    await tester.pump(const Duration(milliseconds: 100));
    expect(line(tester), Texts.t('watch.problem.voice_not_loaded'));

    status = {...status, 'problem': 'something_new'};
    await tester.pump(const Duration(milliseconds: 100));
    expect(line(tester), contains('something_new'));
  });

  testWidgets('without a server the line says to link the phone first', (tester) async {
    await settings.setWatchLink(true);
    await settings.setServer(address: '100.64.1.2:7232', key: '');
    await show(tester);
    expect(line(tester), Texts.t('watch.noserver'));
  });
}
